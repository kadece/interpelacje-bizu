"""Pobieranie listy interpelacji/zapytań/wniosków Rady Dzielnicy Ursus z wyszukiwarki BIP (Liferay)."""
import re

from . import config, http

_PORTLET_RE = re.compile(r"(_web_content_search_portlet_INSTANCE_[0-9A-Za-z]+)")
_TOTAL_RE = re.compile(r"Poka&#379; wyniki \((\d+)\)|Poka&#380; wyniki \((\d+)\)|Pokaż wyniki \((\d+)\)")
_ROW_RE = re.compile(
    r'href="(?P<sciezka>/web/ursus/-/'
    r"(?P<slug>[a-z0-9-]+?)-(?P<typ>interpelacja|zapytanie|wniosek)-nr-(?P<numer>\d+))"
    r'"'
)


def discover_portlet() -> str:
    html = http.get_text(config.SEARCH_URL)
    match = _PORTLET_RE.search(html)
    if not match:
        raise RuntimeError("Nie znaleziono portletu wyszukiwarki na stronie BIP - zmiana layoutu? HTML: " + html[:300])
    return match.group(1)


def list_page_url(portlet: str, page: int, *, order: str = "desc", club_id=None) -> str:
    """club_id=None -> wszystkie kluby (tylko filtr kadencji i dzielnicy)."""
    # p_p_id bez wiodącego podkreślnika (tak jak w linkach BIP). Z podkreślnikiem
    # Liferay nie kieruje parametrów do portletu i zawsze zwraca 1. stronę bez filtrów.
    params = "&".join([
        "p_p_id=" + portlet.lstrip("_"),
        "p_p_lifecycle=0",
        "p_p_state=normal",
        "p_p_mode=view",
        portlet + "_mvcPath=/view.jsp",
        portlet + "_cur=" + str(page),
        portlet + "_sortType=date",
        portlet + "_orderByType=" + order,
        portlet + "_categoryIds=,,,,%d,%s" % (config.KADENCJA_ID, "" if club_id is None else int(club_id)),
        portlet + "_district-configuration=%d" % config.DISTRICT_URSUS_ID,
    ])
    return config.SEARCH_URL + "?" + params


def parse_list_page(html: str):
    total = None
    match = _TOTAL_RE.search(html)
    if match:
        total = int(next(group for group in match.groups() if group))
    documents = []
    seen_on_page = set()
    for row in _ROW_RE.finditer(html):
        path = row.group("sciezka")
        document = {
            "id": "%s-%s" % (row.group("typ"), row.group("numer")),
            "typ": row.group("typ"),
            "numer": int(row.group("numer")),
            "slug": path[len(config.DETAIL_PREFIX):],
            "url_bip": config.BIP_BASE + path,
        }
        if document["id"] in seen_on_page:
            continue
        seen_on_page.add(document["id"])
        documents.append(document)
    return total, documents


def fetch_all(*, order: str = "desc", max_pages: int = 400, club_ids=None) -> list:
    """Zwraca dokumenty kadencji 2024-2029 (posortowane wg daty).

    club_ids=None -> jedno przejscie bez filtra klubu (wszystkie kluby i niezrzeszeni).
    club_ids=[...] -> osobne przejscie dla kazdego ID kategorii klubu (wyniki sumowane).
    """
    portlet = discover_portlet()
    if club_ids:
        merged, seen_ids = [], set()
        for club_id in club_ids:
            for document in _fetch_pass(portlet, order, max_pages, club_id):
                if document["id"] not in seen_ids:
                    seen_ids.add(document["id"])
                    merged.append(document)
        return merged
    documents = _fetch_pass(portlet, order, max_pages, None)
    if not documents:
        raise RuntimeError(
            "Wyszukiwarka BIP bez filtra klubu nie zwrocila wynikow. Uruchom "
            "'python -m pipeline.run --probe-kluby' i wpisz bip_id klubow w config/kluby.yml.")
    return documents


def _fetch_pass(portlet: str, order: str, max_pages: int, club_id) -> list:
    collected = []
    seen = set()
    page = 1
    while page <= max_pages:
        total, documents = parse_list_page(http.get_text(list_page_url(portlet, page, order=order, club_id=club_id)))
        if page == 1:
            print("BIP: wyszukiwarka (%s) podaje %s wynikow" % (
                "wszystkie kluby" if club_id is None else "klub %s" % club_id, "?" if total is None else total))
        fresh = [document for document in documents if document["id"] not in seen]
        if not fresh:
            break
        for document in fresh:
            seen.add(document["id"])
            collected.append(document)
        if total is not None and len(seen) >= total:
            break
        page = page + 1
    return collected


def probe_club_categories() -> list:
    """Szuka w formularzu wyszukiwarki kategorii wygladajacych na kluby: [(id, etykieta)]."""
    html = http.get_text(config.SEARCH_URL)
    candidates = []
    for match in re.finditer(r'value="(\d{5,9})"[^>]*>\s*([^<]{3,160})<', html):
        label = " ".join(match.group(2).split())
        candidates.append((int(match.group(1)), label))
    for match in re.finditer(r'(?:categoryId|data-category-id|id)["\'=:\s]+(\d{5,9})[^<>]{0,200}?>\s*([^<]{3,160})<', html):
        label = " ".join(match.group(2).split())
        candidates.append((int(match.group(1)), label))
    keywords = ("klub", "ursus", "koalic", "prawo", "stowarzysz", "bezpieczny")
    unique = []
    for category_id, label in candidates:
        if any(k in label.lower() for k in keywords) and (category_id, label) not in unique:
            unique.append((category_id, label))
    return unique


def compare_filters() -> dict:
    """Liczba wyników bez filtra klubu i z filtrem BiZU (kontrola, czy filtr 'wszystkie' działa)."""
    portlet = discover_portlet()
    result = {}
    for label, club_id in (("wszystkie", None), ("BiZU", config.CLUB_BIZU_ID)):
        total, documents = parse_list_page(http.get_text(list_page_url(portlet, 1, club_id=club_id)))
        result[label] = {"razem": total, "na_stronie": len(documents),
                         "pierwsze": [d["id"] for d in documents[:8]]}
    return result
