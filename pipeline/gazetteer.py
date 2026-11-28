"""Słownik geograficzny Ursusa z OpenStreetMap (Overpass): granica, obszary MSI, ulice, adresy, obiekty, osiedla.

Wynik trafia do data/geo/gazetteer.json (commitowany - mapa i lokalizacja działają
bez sieci). Odświeżanie: ``python -m pipeline.run --refresh-geo`` albo automatycznie,
gdy pliku nie ma lub jest starszy niż GAZETTEER_MAX_AGE_DAYS.
"""
import datetime as dt
import json
import time

import requests

from . import config

GAZETTEER_PATH = config.GEO_DIR / "gazetteer.json"
GAZETTEER_MAX_AGE_DAYS = 180

# Dzielnica Ursus jako relacja administracyjna (admin_level=9) wewnątrz Warszawy.
_QUERY = """
[out:json][timeout:240];
area["name"="Warszawa"]["boundary"="administrative"]->.waw;
rel(area.waw)["boundary"="administrative"]["admin_level"="9"]["name"="Ursus"]->.rel;
.rel out geom;
.rel map_to_area->.u;
rel(area.u)["boundary"="administrative"]["admin_level"="10"];
out geom;
way(area.u)["highway"]["name"];
out geom tags;
way["highway"]["name"~"{wyjatki}"]({bbox});
out geom tags;
nwr(area.u)["addr:housenumber"]["addr:street"];
out center tags;
nwr(area.u)["name"]["amenity"];
out center tags;
nwr(area.u)["name"]["leisure"];
out center tags;
nwr(area.u)["name"]["landuse"~"cemetery|recreation_ground"];
out center tags;
nwr(area.u)["name"]["railway"~"station|halt"];
out center tags;
node(area.u)["highway"="bus_stop"]["name"];
out tags;
node(area.u)["place"~"suburb|quarter|neighbourhood|locality"];
out tags;
nwr["place"~"suburb|quarter|neighbourhood"]["name"~"Gołąbki|Skorosze|Czechowice|Szamoty|Niedźwiadek|Gawra|Ursus"]({bbox});
out center tags;
"""

# z zapasem wokół Ursusa (S, W, N, E) - do ulic-wyjątków i osiedli
_BBOX = "52.165,20.83,52.225,20.93"


def _overpass(query: str) -> dict:
    last = None
    for attempt in range(4):
        try:
            response = requests.post(config.OVERPASS_URL, data={"data": query}, timeout=300,
                                     headers={"User-Agent": "interpelacje-ursus/1.0 (github.com/kadece)"})
            if response.status_code == 200:
                return response.json()
            last = "HTTP %d: %s" % (response.status_code, response.text[:200])
        except requests.RequestException as error:
            last = str(error)[:200]
        time.sleep(20 * (attempt + 1))
    raise RuntimeError("Overpass nie odpowiada: %s" % last)


def _stitch_rings(ways: list) -> list:
    """Skleja odcinki (listy [lon, lat]) w zamknięte pierścienie."""
    pending = [list(way) for way in ways if len(way) >= 2]
    rings = []
    while pending:
        ring = pending.pop(0)
        changed = True
        while changed and ring[0] != ring[-1]:
            changed = False
            for index, way in enumerate(pending):
                if way[0] == ring[-1]:
                    ring += way[1:]
                elif way[-1] == ring[-1]:
                    ring += list(reversed(way))[1:]
                elif way[-1] == ring[0]:
                    ring = way[:-1] + ring
                elif way[0] == ring[0]:
                    ring = list(reversed(way))[:-1] + ring
                else:
                    continue
                pending.pop(index)
                changed = True
                break
        if len(ring) >= 4:
            if ring[0] != ring[-1]:
                ring.append(ring[0])
            rings.append(ring)
    return rings


def _outer_ways(element: dict) -> list:
    return [[[round(p["lon"], 6), round(p["lat"], 6)] for p in member["geometry"]]
            for member in element.get("members", [])
            if member.get("type") == "way" and member.get("role") in ("outer", "") and member.get("geometry")]


def msi_from_ways(msi_ways: dict) -> dict:
    """{nazwa: [odcinki]} -> {nazwa: [pierścienie]} (pomija obszary, których nie da się zamknąć)."""
    result = {}
    for name, ways in sorted(msi_ways.items()):
        rings = _stitch_rings(ways)
        if rings:
            result[name] = rings
    return result


def _center(element: dict):
    if "lat" in element and "lon" in element:
        return element["lat"], element["lon"]
    center = element.get("center")
    if center:
        return center["lat"], center["lon"]
    return None


def _object_kind(tags: dict) -> str:
    for key in ("amenity", "leisure", "landuse", "railway", "highway"):
        if tags.get(key):
            return "%s=%s" % (key, tags[key])
    return "inne"


def build_from_overpass(payload: dict) -> dict:
    boundary_ways, streets, addresses, objects, areas = [], {}, [], [], []
    msi_ways = {}
    seen_objects = set()
    for element in payload.get("elements", []):
        tags = element.get("tags", {})
        kind = element.get("type")
        if kind == "relation" and tags.get("boundary") == "administrative" and tags.get("admin_level") == "10":
            # obszar Miejskiego Systemu Informacji (Gołąbki, Szamoty, Niedźwiadek, Czechowice, Skorosze)
            msi_ways.setdefault(tags.get("name", "?"), []).extend(_outer_ways(element))
            continue
        if kind == "relation" and tags.get("boundary") == "administrative":
            for member in element.get("members", []):
                if member.get("type") == "way" and member.get("role") in ("outer", "") and member.get("geometry"):
                    boundary_ways.append([[round(p["lon"], 6), round(p["lat"], 6)] for p in member["geometry"]])
            continue
        if kind == "way" and tags.get("highway") and tags.get("name") and element.get("geometry"):
            line = [[round(p["lon"], 6), round(p["lat"], 6)] for p in element["geometry"]]
            streets.setdefault(tags["name"], [])
            if line not in streets[tags["name"]]:
                streets[tags["name"]].append(line)
            continue
        position = _center(element)
        if position is None:
            continue
        lat, lon = round(position[0], 6), round(position[1], 6)
        if tags.get("addr:housenumber") and tags.get("addr:street"):
            addresses.append({"ulica": tags["addr:street"], "numer": tags["addr:housenumber"],
                              "lat": lat, "lon": lon})
        if tags.get("place") and tags.get("name"):
            areas.append({"nazwa": tags["name"], "lat": lat, "lon": lon})
            continue
        if tags.get("name") and (tags.get("amenity") or tags.get("leisure") or tags.get("landuse")
                                 or tags.get("railway") or tags.get("highway") == "bus_stop"):
            key = (tags["name"], round(lat, 4), round(lon, 4))
            if key in seen_objects:
                continue
            seen_objects.add(key)
            objects.append({"nazwa": tags["name"], "rodzaj": _object_kind(tags), "lat": lat, "lon": lon,
                            "ulica": tags.get("addr:street"), "numer": tags.get("addr:housenumber")})
    rings = _stitch_rings(boundary_ways)
    if not rings:
        raise RuntimeError("Nie udało się złożyć granicy Ursusa z danych OSM")
    unique_areas = {}
    for area in areas:
        unique_areas.setdefault(area["nazwa"], area)
    return {
        "wersja": dt.date.today().isoformat(),
        "zrodlo": "© autorzy OpenStreetMap (ODbL)",
        "granica": rings,
        "msi": msi_from_ways(msi_ways),
        "ulice": streets,
        "adresy": addresses,
        "obiekty": objects,
        "osiedla": list(unique_areas.values()),
    }


def refresh() -> dict:
    exceptions = "|".join(config.STREETS_OUTSIDE_OK)
    query = _QUERY.replace("{wyjatki}", exceptions).replace("{bbox}", _BBOX)
    gazetteer = build_from_overpass(_overpass(query))
    save(gazetteer)
    print("Gazetteer: %d ulic, %d adresow, %d obiektow, %d osiedli, obszary MSI: %s" % (
        len(gazetteer["ulice"]), len(gazetteer["adresy"]), len(gazetteer["obiekty"]), len(gazetteer["osiedla"]),
        ", ".join(gazetteer["msi"]) or "brak"))
    return gazetteer


def save(gazetteer: dict) -> None:
    config.GEO_DIR.mkdir(parents=True, exist_ok=True)
    with open(GAZETTEER_PATH, "w", encoding="utf-8") as handle:
        json.dump(gazetteer, handle, ensure_ascii=False, separators=(",", ":"))


def load(*, refresh_if_stale: bool = False):
    if GAZETTEER_PATH.exists():
        with open(GAZETTEER_PATH, encoding="utf-8") as handle:
            gazetteer = json.load(handle)
        if not refresh_if_stale:
            return gazetteer
        try:
            age = (dt.date.today() - dt.date.fromisoformat(gazetteer.get("wersja", "1970-01-01"))).days
        except ValueError:
            age = 10 ** 6
        if age <= GAZETTEER_MAX_AGE_DAYS and gazetteer.get("msi"):
            return gazetteer
        try:
            return refresh()
        except RuntimeError as error:
            print("  ! Odswiezenie gazetteera nie powiodlo sie (%s); uzywam starego" % error)
            return gazetteer
    if refresh_if_stale:
        try:
            return refresh()
        except RuntimeError as error:
            print("  ! Nie udalo sie pobrac gazetteera z OSM (%s); lokalizacja pominieta" % error)
    return None
