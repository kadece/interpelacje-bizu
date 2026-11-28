"""Lokalizacja pism na mapie: wzmianki o miejscach -> punkty w Ursusie.

Dwa etapy:
1. ``extract_mentions`` - co pismo wymienia (model językowy, a bez niego słownik ulic),
   zapisywane w dokumencie jako ``lok_wzmianki`` (model wołamy raz na dokument);
2. ``resolve`` - deterministyczne zamienienie wzmianek na współrzędne z gazetteera
   (powtarzane przy każdym przebiegu, więc poprawki słowników działają od razu).

Reguły:
- punkt musi leżeć w Ursusie; wyjątek: ulice z config.STREETS_OUTSIDE_OK
  (Połczyńska, Gierdziejewskiego) do config.BORDER_TOLERANCE_M od granicy,
- adres -> punkt adresowy (brak numeru w OSM -> najbliższy numer tej samej parzystości),
- sama ulica -> punkt w połowie długości jej odcinka w Ursusie (dla wyjątków:
  odcinka przy granicy), leżący na osi ulicy,
- skrzyżowanie -> przecięcie osi dwóch ulic,
- brak adresu i miejsca -> brak punktu (dokument nie trafia na mapę).
"""
import difflib
import hashlib
import math
import re
import unicodedata

import yaml

from . import config, llm

_LAT0 = 52.195
_KX = 111320.0 * math.cos(math.radians(_LAT0))
_KY = 110540.0

STREET_MARKERS = {
    "ul", "ulica", "ulicy", "ulice", "ulic", "ulicach",
    "al", "aleja", "alei", "aleje", "alejach", "alej",
    "pl", "plac", "placu", "placem", "rondo", "ronda", "rondzie",
    "skrzyzowanie", "skrzyzowaniu", "skrzyzowania", "skwer", "skweru",
}
_PREFIXES = {"ul", "ulica", "al", "aleja", "aleje", "alei"}


# --------------------------------------------------------------- tekst ------

def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower().replace("ł", "l"))
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def street_key(name: str) -> str:
    """Klucz nazwy ulicy: bez 'ul.'/'al.', 'pl.' -> 'plac', bez 'r'/'roku' na końcu."""
    tokens = normalize(name).split()
    while tokens and tokens[0] in _PREFIXES:
        tokens = tokens[1:]
    tokens = ["plac" if t == "pl" else t for t in tokens]
    while tokens and tokens[-1] in ("r", "roku"):
        tokens = tokens[:-1]
    return " ".join(tokens)


def token_match(text_token: str, name_token: str) -> bool:
    """Słowo z pisma pasuje do słowa nazwy mimo odmiany ("Regulskiej" ~ "Regulska")."""
    if text_token == name_token:
        return True
    if text_token.isdigit() or name_token.isdigit() or len(name_token) <= 4:
        return False
    prefix = 0
    for a, b in zip(text_token, name_token):
        if a != b:
            break
        prefix += 1
    return prefix >= max(4, len(name_token) - 3) and abs(len(text_token) - len(name_token)) <= 4


def number_key(raw: str) -> str:
    return re.sub(r"\s+", "", (raw or "").lower()).split("/")[0]


def _number_int(raw: str):
    match = re.match(r"\d+", number_key(raw))
    return int(match.group(0)) if match else None


# ------------------------------------------------------------ geometria ------

def to_xy(lon: float, lat: float):
    return ((lon - 20.89) * _KX, (lat - _LAT0) * _KY)


def to_lonlat(x: float, y: float):
    return (x / _KX + 20.89, y / _KY + _LAT0)


def _point_in_rings(x: float, y: float, rings_xy: list) -> bool:
    inside = False
    for ring in rings_xy:
        for index in range(len(ring) - 1):
            (x1, y1), (x2, y2) = ring[index], ring[index + 1]
            if (y1 > y) != (y2 > y):
                cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
                if cross > x:
                    inside = not inside
    return inside


def _dist_point_segment(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def _segment_intersection(a, b, c, d):
    (x1, y1), (x2, y2), (x3, y3), (x4, y4) = a, b, c, d
    denominator = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denominator) < 1e-9:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denominator
    u = -((x1 - x2) * (y1 - y3) - (y1 - y2) * (x1 - x3)) / denominator
    if -1e-6 <= t <= 1 + 1e-6 and -1e-6 <= u <= 1 + 1e-6:
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))
    return None


def _closest_points(a, b, c, d):
    """Najbliższe sobie punkty dwóch odcinków (gdy się nie przecinają)."""
    best = None
    for point, (s1, s2) in ((a, (c, d)), (b, (c, d)), (c, (a, b)), (d, (a, b))):
        px, py = point
        dx, dy = s2[0] - s1[0], s2[1] - s1[1]
        length2 = dx * dx + dy * dy or 1e-9
        t = max(0.0, min(1.0, ((px - s1[0]) * dx + (py - s1[1]) * dy) / length2))
        qx, qy = s1[0] + t * dx, s1[1] + t * dy
        distance = math.hypot(px - qx, py - qy)
        if best is None or distance < best[0]:
            best = (distance, ((px + qx) / 2, (py + qy) / 2))
    return best


# -------------------------------------------------------------- indeks ------

class Gazetteer:
    def __init__(self, data: dict, places_cfg: dict = None):
        self.version = data.get("wersja", "?")
        self.rings = [[to_xy(lon, lat) for lon, lat in ring] for ring in data.get("granica", [])]
        self.boundary_segments = [(ring[i], ring[i + 1]) for ring in self.rings for i in range(len(ring) - 1)]
        self.exceptions = [street_key(name) for name in config.STREETS_OUTSIDE_OK]

        self.streets = {}          # klucz -> {"nazwa", "linie": [[(x, y), ...]]}
        for name, lines in (data.get("ulice") or {}).items():
            key = street_key(name)
            entry = self.streets.setdefault(key, {"nazwa": name, "linie": []})
            entry["linie"].extend([[to_xy(lon, lat) for lon, lat in line] for line in lines])
        self._street_keys = list(self.streets)

        self.addresses = {}        # (klucz ulicy, numer) -> (x, y)
        self.numbers = {}          # klucz ulicy -> [(int, numer, (x, y))]
        for address in data.get("adresy") or []:
            key = street_key(address["ulica"])
            point = to_xy(address["lon"], address["lat"])
            self.addresses[(key, number_key(address["numer"]))] = point
            value = _number_int(address["numer"])
            if value is not None:
                self.numbers.setdefault(key, []).append((value, address["numer"], point))

        self.objects = []
        for item in data.get("obiekty") or []:
            self.objects.append(dict(item, klucz=normalize(item["nazwa"]),
                                     xy=to_xy(item["lon"], item["lat"])))
        self.areas = [dict(item, klucz=normalize(item["nazwa"]), xy=to_xy(item["lon"], item["lat"]))
                      for item in data.get("osiedla") or []]

        places_cfg = places_cfg or {}
        self.manual = []
        for item in places_cfg.get("miejsca") or []:
            names = [item.get("nazwa", "")] + list(item.get("aliasy") or [])
            self.manual.append(dict(item, klucze=[normalize(n) for n in names if n]))
        self.skip = [(street_key(s.get("ulica", "")), number_key(str(s.get("numer", ""))))
                     for s in places_cfg.get("pomijaj") or []]

        self._midpoints = {}

    # ---- granica

    def inside(self, xy) -> bool:
        return bool(self.rings) and _point_in_rings(xy[0], xy[1], self.rings)

    def distance_to_border(self, xy) -> float:
        if not self.boundary_segments:
            return float("inf")
        return min(_dist_point_segment(xy[0], xy[1], a[0], a[1], b[0], b[1])
                   for a, b in self.boundary_segments)

    def is_exception(self, key: str) -> bool:
        """Czy ulica to wyjątek (Połczyńska, Gierdziejewskiego - także z imieniem w nazwie)."""
        tokens = (key or "").split()
        if not tokens:
            return False
        return any(token_match(tokens[-1], exception.split()[-1]) for exception in self.exceptions)

    def allowed(self, xy, streets=()) -> bool:
        if self.inside(xy):
            return True
        if any(self.is_exception(key) for key in streets if key):
            return self.distance_to_border(xy) <= config.BORDER_TOLERANCE_M
        return False

    # ---- ulice

    def match_street(self, name: str, *, strict: bool = False):
        """Nazwa z pisma -> klucz ulicy z gazetteera (albo None).

        strict=True (skanowanie tekstu): tylko dopasowanie całej frazy do końcówki nazwy,
        bez zgadywania po samym nazwisku i bez dopasowania przybliżonego.
        """
        key = street_key(name)
        if not key:
            return None
        if key in self.streets:
            return key
        tokens = key.split()
        found = self._tail_match(tokens)
        if strict:
            return found
        if found is None and len(tokens) > 1:
            found = self._tail_match(tokens[-1:])  # "gen. Sosnkowskiego" -> "Sosnkowskiego"
        if found is not None:
            return found
        close = difflib.get_close_matches(key, self._street_keys, n=2, cutoff=0.84)
        if len(close) == 1 or (len(close) == 2 and difflib.SequenceMatcher(None, key, close[0]).ratio()
                               - difflib.SequenceMatcher(None, key, close[1]).ratio() > 0.05):
            return close[0]
        return None

    def _tail_match(self, tokens: list):
        """Nazwa z pisma = końcówka nazwy z OSM ("Brodatego" ~ "Henryka Brodatego")."""
        scored = []
        for key in self._street_keys:
            name_tokens = key.split()
            if len(name_tokens) < len(tokens):
                continue
            tail = name_tokens[-len(tokens):]
            if all(token_match(a, b) for a, b in zip(tokens, tail)):
                exact = sum(1 for a, b in zip(tokens, tail) if a == b)
                scored.append(((exact, -(len(name_tokens) - len(tokens))), key))
        if not scored:
            return None
        scored.sort(reverse=True)
        if len(scored) == 1 or scored[0][0] > scored[1][0]:
            return scored[0][1]
        return None

    def relevant_segments(self, key: str) -> list:
        """Odcinki ulicy w Ursusie (dla wyjątków: także tuż za granicą)."""
        segments = []
        for line in self.streets.get(key, {}).get("linie", []):
            for index in range(len(line) - 1):
                a, b = line[index], line[index + 1]
                middle = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                if self.allowed(middle, (key,)):
                    segments.append((a, b))
        return segments

    def street_midpoint(self, key: str):
        """Punkt w połowie długości ulicy (na jej osi)."""
        if key in self._midpoints:
            return self._midpoints[key]
        segments = self.relevant_segments(key)
        result = None
        if segments:
            # porządkujemy odcinki wzdłuż głównego kierunku ulicy
            xs = [p[0] for s in segments for p in s]
            ys = [p[1] for s in segments for p in s]
            horizontal = (max(xs) - min(xs)) >= (max(ys) - min(ys))

            def along(segment):
                a, b = segment
                return (a[0] + b[0]) / 2 if horizontal else (a[1] + b[1]) / 2
            ordered = sorted(segments, key=along)
            lengths = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in ordered]
            half = sum(lengths) / 2
            walked = 0.0
            for (a, b), length in zip(ordered, lengths):
                if walked + length >= half and length > 0:
                    t = (half - walked) / length
                    result = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
                    break
                walked += length
            if result is None:
                result = ordered[-1][1]
        self._midpoints[key] = result
        return result

    def intersection(self, key1: str, key2: str):
        first, second = self.relevant_segments(key1), self.relevant_segments(key2)
        best = None
        for a, b in first:
            for c, d in second:
                hit = _segment_intersection(a, b, c, d)
                if hit is not None:
                    return hit
                approach = _closest_points(a, b, c, d)
                if best is None or approach[0] < best[0]:
                    best = approach
        if best is not None and best[0] <= 60:
            return best[1]
        return None

    def address(self, key: str, number: str):
        """(punkt, dokladny?) dla ulicy i numeru."""
        exact = self.addresses.get((key, number_key(number)))
        if exact:
            return exact, True
        value = _number_int(number)
        if value is None:
            return None, False
        same_parity = [n for n in self.numbers.get(key, []) if n[0] % 2 == value % 2]
        if not same_parity:
            return None, False
        nearest = min(same_parity, key=lambda n: abs(n[0] - value))
        if abs(nearest[0] - value) <= 6:
            return nearest[2], False
        return None, False

    def is_skipped(self, key: str, number: str) -> bool:
        return (key, number_key(number)) in self.skip

    # ---- obiekty i osiedla

    def match_object(self, name: str):
        key = normalize(name)
        if not key:
            return None
        for item in self.manual:
            if key in item["klucze"] or any(k and k in key for k in item["klucze"] if len(k) >= 6):
                return item
        number = re.search(r"\b(?:nr|numer)?\s*(\d{1,3})\b", key)
        school_like = re.search(r"\b(sp|szkol\w*|przedszkol\w*|liceum|lo|zlob\w*|technikum|zespol)\b", key)
        if school_like and number:
            kind = school_like.group(1)
            wanted = ("szkola podstawowa" if kind in ("sp",) or kind.startswith("szkol") else
                      "przedszkole" if kind.startswith("przedszkol") else
                      "liceum" if kind in ("lo", "liceum") else kind[:5])
            for item in self.objects:
                if wanted in item["klucz"] and re.search(r"\bnr\s*%s\b" % number.group(1), item["klucz"]):
                    return item
        exact = [item for item in self.objects if item["klucz"] == key]
        if exact:
            return exact[0]
        # "przystanek Regulska 01" zawiera nazwę obiektu "Regulska 01" (całe słowa)
        contained = [item for item in self.objects
                     if len(item["klucz"]) >= 8 and (" %s " % item["klucz"]) in (" %s " % key)]
        if contained:
            return max(contained, key=lambda item: len(item["klucz"]))
        digits = set(re.findall(r"\d+", key))
        names = [item["klucz"] for item in self.objects
                 if set(re.findall(r"\d+", item["klucz"])) == digits]  # "nr 4" nigdy nie trafi w "nr 14"
        close = difflib.get_close_matches(key, names, n=1, cutoff=0.86)
        if close:
            return next(item for item in self.objects if item["klucz"] == close[0])
        return None

    def match_area(self, name: str):
        key = normalize(name)
        for item in self.areas:
            if item["klucz"] == key or (len(key) >= 5 and token_match(key.split()[0], item["klucz"].split()[0])):
                return item
        return None


def load_places_cfg() -> dict:
    if not config.MIEJSCA_PATH.exists():
        return {}
    with open(config.MIEJSCA_PATH, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


# ------------------------------------------------------- wzmianki z tekstu ---

_LLM_PROMPT = """Jesteś asystentem, który zaznacza na mapie sprawy z pism radnych Dzielnicy Ursus (Warszawa).
Wypisz miejsca w Ursusie, KTÓRYCH DOTYCZY SPRAWA opisana w piśmie.

Zasady:
- pomiń adresy z nagłówków, stopek i pieczątek (Urząd Dzielnicy Ursus, plac Czerwca 1976 r. 1, adres radnego, adresata, nadawcy),
- nazwę ulicy podaj tak, jak na tabliczce, w mianowniku, bez "ul."/"al." (np. "Henryka Brodatego", "Posag 7 Panien", "Plac Czerwca 1976 r."),
- rodzaje:
  "adres"        - ulica + numer budynku,
  "skrzyzowanie" - dwie ulice (ulica, ulica2),
  "ulica"        - sama ulica bez numeru (także odcinek ulicy),
  "obiekt"       - nazwana placówka lub obiekt (szkoła, przedszkole, park, ośrodek kultury, przystanek, stacja) - podaj nazwę, a jeśli w piśmie jest, także ulicę i numer,
  "obszar"       - osiedle albo część dzielnicy (np. Gołąbki, Skorosze, Czechowice, Szamoty, Niedźwiadek),
- jeśli pismo dotyczy całej dzielnicy, spraw ogólnych (budżet, regulaminy, kadry) albo nie wskazuje żadnego miejsca - zwróć pustą listę,
- najwyżej 5 miejsc, najważniejsze pierwsze; nie zgaduj.

Zwróć TYLKO JSON:
{"miejsca": [{"rodzaj": "adres|skrzyzowanie|ulica|obiekt|obszar", "ulica": "", "numer": "", "ulica2": "", "nazwa": ""}]}

TEMAT: %s

TREŚĆ (OCR):
%s
"""


def _mentions_llm(document: dict) -> list:
    prompt = _LLM_PROMPT % (document.get("temat") or "", (document.get("tresc") or "")[:7000])
    parsed = llm.chat_json(prompt, timeout=150)
    mentions = []
    for item in parsed.get("miejsca") or []:
        if not isinstance(item, dict):
            continue
        clean = {k: str(item.get(k) or "").strip() for k in ("rodzaj", "ulica", "numer", "ulica2", "nazwa")}
        if any(clean[k] for k in ("ulica", "ulica2", "nazwa")):
            mentions.append({k: v for k, v in clean.items() if v})
    return mentions[:5]


def _mentions_dictionary(text: str, gaz: Gazetteer) -> list:
    """Bez modelu: ulice poprzedzone 'ul.', 'ulicy', 'al.', 'placu', 'skrzyżowaniu'... + numery."""
    tokens = normalize(text).split()
    mentions = []
    index = 0
    previous_street = None
    while index < len(tokens):
        token = tokens[index]
        marked = token in STREET_MARKERS
        after_conjunction = previous_street is not None and token in ("i", "z", "oraz", "a")
        if not (marked or after_conjunction):
            index += 1
            if index - (previous_street or (0, -10))[1] > 2:
                previous_street = None
            continue
        start = index + 1
        found = None
        for length in (4, 3, 2, 1):
            chunk = " ".join(tokens[start:start + length])
            if not chunk:
                continue
            key = gaz.match_street(chunk, strict=True)
            if key and len(chunk) >= 4:
                found = (key, start + length)
                break
        if not found:
            index += 1
            continue
        key, end = found
        number = None
        lookahead = tokens[end:end + 4]
        if lookahead and re.fullmatch(r"\d{1,3}[a-z]?", lookahead[0]):
            number = lookahead[0]
        else:
            for position, word in enumerate(lookahead[:-1]):
                if word in ("nr", "numer", "numeru", "numerem") and re.fullmatch(r"\d{1,3}[a-z]?", lookahead[position + 1]):
                    number = lookahead[position + 1]
                    break
        context = " ".join(tokens[max(0, index - 4):index + 1])
        if previous_street and after_conjunction and "skrzyzowan" in context + " " + " ".join(tokens[max(0, index - 10):index]):
            mentions.pop()  # zastępujemy samą ulicę skrzyżowaniem
            mentions.append({"rodzaj": "skrzyzowanie", "ulica": previous_street[0], "ulica2": gaz.streets[key]["nazwa"]})
        elif number:
            mentions.append({"rodzaj": "adres", "ulica": gaz.streets[key]["nazwa"], "numer": number})
        else:
            mentions.append({"rodzaj": "ulica", "ulica": gaz.streets[key]["nazwa"]})
        previous_street = (gaz.streets[key]["nazwa"], end)
        index = end
    unique = []
    for mention in mentions:
        if mention not in unique:
            unique.append(mention)
    return unique[:5]


def extract_mentions(document: dict, gaz: Gazetteer, *, use_llm: bool) -> tuple:
    """(wzmianki, źródło). Najpierw model, bez niego słownik (temat, potem treść)."""
    if use_llm and llm.available():
        try:
            return _mentions_llm(document), "llm"
        except Exception as error:  # noqa: BLE001 - model zawiódł, słownik jako zapas
            print("  ! lokalizacja LLM %s: %s" % (document.get("id"), error))
    mentions = _mentions_dictionary(document.get("temat") or "", gaz)
    if not mentions:
        mentions = _mentions_dictionary(document.get("tresc") or "", gaz)
    return mentions, "slownik"


# ------------------------------------------------------------ rozwiązanie ---

def _point(xy, name, precision, source):
    lon, lat = to_lonlat(*xy)
    return {"nazwa": name, "lat": round(lat, 6), "lon": round(lon, 6), "precyzja": precision, "zrodlo": source}


def resolve_mention(mention: dict, gaz: Gazetteer, source: str):
    """Zwraca (punkt albo None, problem albo None)."""
    kind = mention.get("rodzaj") or ("adres" if mention.get("numer") else "ulica")
    street = gaz.match_street(mention["ulica"]) if mention.get("ulica") else None
    street2 = gaz.match_street(mention["ulica2"]) if mention.get("ulica2") else None
    label_street = gaz.streets[street]["nazwa"] if street else mention.get("ulica")

    if kind == "obszar":
        area = gaz.match_area(mention.get("nazwa") or mention.get("ulica") or "")
        if area is None:
            return None, "nieznany obszar: %s" % (mention.get("nazwa") or mention.get("ulica"))
        if not gaz.allowed(area["xy"]):
            return None, "obszar poza Ursusem: %s" % area["nazwa"]
        return _point(area["xy"], area["nazwa"], "obszar", source), None

    if kind == "obiekt" and mention.get("nazwa"):
        item = gaz.match_object(mention["nazwa"])
        if item is not None:
            if "lat" in item and "lon" in item and "xy" not in item:
                item = dict(item, xy=to_xy(item["lon"], item["lat"]))
            if item.get("xy") and gaz.allowed(item["xy"], (street_key(item.get("ulica") or ""), street)):
                return _point(item["xy"], item["nazwa"], "obiekt", source), None
        if not street:  # nie znamy obiektu i nie mamy ulicy -> nic
            return None, "nieznany obiekt: %s" % mention["nazwa"]
        kind = "adres" if mention.get("numer") else "ulica"

    if mention.get("ulica") and not street:
        return None, "nieznana ulica (spoza Ursusa?): %s" % mention["ulica"]

    if kind == "skrzyzowanie" and street and street2:
        xy = gaz.intersection(street, street2)
        if xy is None:
            return None, "brak skrzyżowania %s / %s" % (label_street, mention.get("ulica2"))
        if not gaz.allowed(xy, (street, street2)):
            return None, "skrzyżowanie poza Ursusem"
        name = "%s / %s" % (label_street, gaz.streets[street2]["nazwa"])
        return _point(xy, name, "skrzyzowanie", source), None

    if street and mention.get("numer"):
        if gaz.is_skipped(street, mention["numer"]):
            return None, "pominięty adres (nagłówek/urząd): %s %s" % (label_street, mention["numer"])
        xy, exact = gaz.address(street, mention["numer"])
        if xy is not None:
            if not gaz.allowed(xy, (street,)):
                return None, "adres poza Ursusem: %s %s" % (label_street, mention["numer"])
            return _point(xy, "%s %s" % (label_street, mention["numer"]),
                          "adres" if exact else "adres_przyblizony", source), None
        kind = "ulica"  # numer nieznany -> połowa ulicy

    if street:
        xy = gaz.street_midpoint(street)
        if xy is None:
            return None, "ulica %s nie leży w Ursusie" % label_street
        return _point(xy, label_street, "ulica", source), None

    return None, "wzmianka bez miejsca"


def text_hash(document: dict) -> str:
    raw = (document.get("temat") or "") + "\n" + (document.get("tresc") or "")
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def locate(document: dict, gaz: Gazetteer, *, use_llm: bool) -> None:
    """Uzupełnia lok_wzmianki (raz) i lokalizacje (za każdym razem)."""
    if document.get("lokalizacja_status") == "reczna":
        return
    current = text_hash(document)
    stale = document.get("lok_hash") != current
    # wzmianki ze słownika odświeżamy, gdy pojawi się model
    upgrade = use_llm and llm.available() and document.get("lok_wzmianki_zrodlo") == "slownik"
    if "lok_wzmianki" not in document or stale or upgrade:
        mentions, source = extract_mentions(document, gaz, use_llm=use_llm)
        document["lok_wzmianki"] = mentions
        document["lok_wzmianki_zrodlo"] = source
        document["lok_hash"] = current
    points, problems = [], []
    for mention in document.get("lok_wzmianki") or []:
        point, problem = resolve_mention(mention, gaz, document.get("lok_wzmianki_zrodlo", "?"))
        if problem:
            problems.append(problem)
        if point is None:
            continue
        duplicate = any(abs(p["lat"] - point["lat"]) < 0.0002 and abs(p["lon"] - point["lon"]) < 0.0003 for p in points)
        if not duplicate:
            points.append(point)
    # obszar (osiedle) tylko wtedy, gdy nie ma nic dokładniejszego
    precise = [p for p in points if p["precyzja"] != "obszar"]
    document["lokalizacje"] = precise or points
    document["lokalizacja_problemy"] = problems
    if document["lokalizacje"]:
        document["lokalizacja_status"] = "ok"
    elif document.get("lok_wzmianki"):
        document["lokalizacja_status"] = "nierozpoznane"
    else:
        document["lokalizacja_status"] = "brak"
    document["lok_gazetteer"] = gaz.version
