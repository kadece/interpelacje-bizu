"""Budowa stron statycznych w docs/: wyszukiwarka klubu (index.html) i mapa całej rady (mapa/)."""
import json

from jinja2 import Environment, FileSystemLoader

from . import config, kluby, typografia


_MONTHS = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca",
           "sierpnia", "września", "października", "listopada", "grudnia"]


def _polish_date(iso: str) -> str:
    try:
        year, month, day = (int(part) for part in (iso or "")[:10].split("-"))
        return "%d %s %d" % (day, _MONTHS[month - 1], year)
    except (ValueError, IndexError):
        return iso or "—"


def _place_label(point: dict) -> str:
    """Adres "Giserska 12" liczymy jako ulicę "Giserska"; skrzyżowania i obiekty bez zmian."""
    name = point.get("nazwa") or ""
    if point.get("precyzja") in ("adres", "adres_przyblizony"):
        return name.rsplit(" ", 1)[0] if " " in name else name
    return name


def _stats(documents: list, club_members: list) -> dict:
    """Liczby do nagłówka i kafelków; radni tylko z listy członków klubu (config/radni.yml)."""
    answered = sum(1 for d in documents if d.get("status") == "udzielono")
    by_radny = {name: 0 for name in club_members}
    for d in documents:
        for name in d.get("radni") or []:
            for member in club_members:
                if kluby.is_member(name, [member]):
                    by_radny[member] += 1
    years = sorted({(kluby.iso_date(d.get("data")) or "")[:4] for d in documents} - {""})
    updated = max((d.get("updated") or d.get("created") or "") for d in documents) if documents else ""
    return {"total": len(documents), "answered": answered, "pending": len(documents) - answered,
            "share": round(100 * answered / len(documents)) if documents else 0,
            "by_radny": by_radny, "years": years, "updated": _polish_date(updated)}


def _env() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(config.TEMPLATES_DIR)),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def build_club_site(documents: list, radni: list, env: Environment, club_members: list = None) -> None:
    """Strona z wyszukiwarką - tylko dokumenty jednego klubu."""
    (config.SITE_DIR / "dokument").mkdir(parents=True, exist_ok=True)
    (config.SITE_DIR / "data").mkdir(exist_ok=True)
    club_members = club_members or []

    index = []
    for d in documents:
        authors = [m for m in club_members if any(kluby.is_member(n, [m]) for n in d.get("radni") or [])]
        index.append({
            "id": d["id"],
            "typ": d.get("typ"),
            "numer": d.get("numer"),
            "data": kluby.iso_date(d.get("data")) or d.get("data"),
            # filtr "Radny" zna tylko członków klubu; pismo grupy radnych ma etykietę zamiast nazwiska
            "radni": authors,
            "radny": ", ".join(authors) or d.get("radny") or kluby.GROUP_AUTHOR,
            "temat": d.get("temat"),
            "obszary": d.get("obszary", []),
            "tematy": d.get("tematy", []),
            "status": d.get("status"),
            # ulice/obiekty z mapy (bez samych obszarów) - do statystyki "Najczęstsze miejsca"
            "miejsca": sorted({_place_label(p) for p in d.get("lokalizacje") or []
                               if p.get("precyzja") != "obszar"}),
            "pismo_url": "dokument/" + d["id"] + ".html",
            "podsumowanie": d.get("podsumowanie_pismo"),
        })
    with open(config.SITE_DIR / "data" / "index.json", "w", encoding="utf-8") as handle:
        json.dump(index, handle, ensure_ascii=False)

    stats = _stats(documents, club_members)
    (config.SITE_DIR / "index.html").write_text(
        typografia.html(env.get_template("index.html").render(radni=radni, stats=stats)),
        encoding="utf-8",
    )

    template = env.get_template("document.html")
    for d, entry in zip(documents, index):
        (config.SITE_DIR / "dokument" / (d["id"] + ".html")).write_text(
            typografia.html(template.render(document=d, autor=entry["radny"], data=_polish_date(entry["data"]),
                                            stats=stats, root="../")), encoding="utf-8",
        )

    for name in ("app.js", "style.css", "fonts.css", "logo-bizu.png", "favicon.ico", "favicon.png",
                 "apple-touch-icon.png", "og-interpelacje.jpg", "og-mapa.jpg"):
        source = config.STATIC_DIR / name
        if not source.exists():   # obrazki wyróżniające są opcjonalne
            continue
        (config.SITE_DIR / name).write_bytes(source.read_bytes())


def map_record(d: dict) -> dict:
    points = [[p["lat"], p["lon"], p.get("precyzja", ""), p.get("nazwa", "")]
              for p in d.get("lokalizacje") or [] if p.get("lat") is not None]
    record = {
        "id": d["id"],
        "typ": d.get("typ"),
        "nr": d.get("numer"),
        "data": kluby.iso_date(d.get("data")),
        "radni": d.get("radni") or kluby.split_names(d.get("radny") or ""),
        "kluby": d.get("kluby") or ["inne"],
        "temat": d.get("temat"),
        "pyt": d.get("podsumowanie_pismo"),
        "odp": d.get("podsumowanie_odpowiedz") or None,
        "status": d.get("status"),
        "url": d.get("url_bip"),
        "msi": d.get("obszary") or None,
        "tem": [t for t in d.get("tematy") or [] if t != "inne"] or None,
        "pts": points,
    }
    return {key: value for key, value in record.items() if value not in (None, [], "")} | {"pts": points}


def boundary_geojson(gaz_data) -> dict:
    if not gaz_data or not gaz_data.get("granica"):
        return {"type": "FeatureCollection", "features": []}
    return {"type": "FeatureCollection", "features": [{
        "type": "Feature",
        "properties": {"nazwa": "Dzielnica Ursus"},
        "geometry": {"type": "Polygon" if len(gaz_data["granica"]) == 1 else "MultiPolygon",
                     "coordinates": gaz_data["granica"] if len(gaz_data["granica"]) == 1
                     else [[ring] for ring in gaz_data["granica"]]},
    }]}


def msi_geojson(gaz_data) -> dict:
    features = []
    for name, rings in ((gaz_data or {}).get("msi") or {}).items():
        features.append({"type": "Feature", "properties": {"nazwa": name},
                         "geometry": {"type": "Polygon", "coordinates": rings}})
    return {"type": "FeatureCollection", "features": features}


def map_filters(documents: list) -> dict:
    """Wartości filtrów obszaru MSI i kategorii (w ustalonej kolejności)."""
    from . import classify  # lokalnie: unikamy importu modelu przy samym budowaniu
    try:
        topics = [t for t in (classify.load_taxonomy().get("tematy") or {}) if t != "inne"]
    except OSError:
        topics = []
    used = {t for d in documents for t in d.get("tematy") or []}
    topics = [t for t in topics if t in used] + sorted(used - set(topics) - {"inne"})
    # "Ogólne" na końcu: pisma bez przypisanego obszaru MSI (cała dzielnica / sprawy ogólne)
    return {"msi": list(config.MSI_ORDER) + ["Ogólne"], "kategorie": topics}


def build_map(documents: list, clubs_cfg: dict, gaz_data, env: Environment) -> None:
    config.MAP_DIR.mkdir(parents=True, exist_ok=True)
    dates = sorted(kluby.iso_date(d.get("data")) for d in documents if kluby.iso_date(d.get("data")))
    payload = {
        "kluby": kluby.club_meta(clubs_cfg),
        # w radzie nie ma niezrzeszonych: "inni" tylko gdy klubu nie udało się rozpoznać
        "kolejnosc": list((clubs_cfg.get("kluby") or {}).keys())
                     + (["inne"] if any("inne" in (d.get("kluby") or ["inne"]) for d in documents) else []),
        "stan": max((d.get("updated") or d.get("created") or "") for d in documents) if documents else None,
        "od": dates[0] if dates else None,
        "dokumenty": [map_record(d) for d in documents],
    }
    filters = map_filters(documents)
    with open(config.MAP_DIR / "dane.json", "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
    with open(config.MAP_DIR / "granica.geojson", "w", encoding="utf-8") as handle:
        json.dump(boundary_geojson(gaz_data), handle, ensure_ascii=False, separators=(",", ":"))
    with open(config.MAP_DIR / "msi.geojson", "w", encoding="utf-8") as handle:
        json.dump(msi_geojson(gaz_data), handle, ensure_ascii=False, separators=(",", ":"))
    (config.MAP_DIR / "index.html").write_text(
        typografia.html(env.get_template("mapa.html").render(
            kluby=payload["kluby"], kolejnosc=payload["kolejnosc"],
            msi=filters["msi"], kategorie=filters["kategorie"])),
        encoding="utf-8",
    )
    for name in ("mapa.js", "mapa.css", "herb-ursus.png", "herb-ursus-pin.png", "herb-ursus-pin@2x.png", "niedzwiadek.png"):
        source = config.STATIC_DIR / name
        if source.exists():   # herb jest opcjonalny
            (config.MAP_DIR / name).write_bytes(source.read_bytes())


def build_site(documents: list, radni: list, clubs_cfg: dict = None, gaz_data=None) -> None:
    clubs_cfg = clubs_cfg if clubs_cfg is not None else kluby.load_clubs()
    env = _env()
    config.SITE_DIR.mkdir(parents=True, exist_ok=True)
    (config.SITE_DIR / ".nojekyll").write_text("", encoding="utf-8")
    (config.SITE_DIR / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")

    site_club = clubs_cfg.get("klub_strony", "BiZU")
    club_docs = [d for d in documents if site_club in (d.get("kluby") or [])]
    club_docs.sort(key=lambda d: (kluby.iso_date(d.get("data")) or "", d.get("numer") or 0), reverse=True)
    build_club_site(club_docs, radni, env, kluby.members(site_club, kluby.load_radni()))
    build_map(documents, clubs_cfg, gaz_data, env)
