"""Stała konfiguracja pipeline'u (adresy BIP, ID kategorii Liferay, modele, ścieżki)."""
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
GEO_DIR = DATA_DIR / "geo"
SITE_DIR = REPO_ROOT / "docs"
MAP_DIR = SITE_DIR / "mapa"
TEMPLATES_DIR = REPO_ROOT / "templates"
STATIC_DIR = REPO_ROOT / "static"
TAXONOMY_PATH = REPO_ROOT / "config" / "taxonomy.yml"
KLUBY_PATH = REPO_ROOT / "config" / "kluby.yml"
RADNI_PATH = REPO_ROOT / "config" / "radni.yml"
MIEJSCA_PATH = REPO_ROOT / "config" / "miejsca.yml"
OVERRIDES_PATH = REPO_ROOT / "overrides.yml"
SECRETS_PATH = REPO_ROOT / "secrets.env"

BIP_BASE = "https://bip.warszawa.pl"
SEARCH_URL = BIP_BASE + "/web/ursus/interpelacje-zapytania-szukaj"
DETAIL_PREFIX = "/web/ursus/-/"

# Kategorie w portalu Liferay (stan na XI 2026)
CLUB_BIZU_ID = 1971629
KADENCJA_ID = 1046979
DISTRICT_URSUS_ID = 46406

HTTP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
           "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
REQUEST_DELAY_S = 1.5
REQUEST_TIMEOUT_S = 30
MAX_RETRIES = 4

MISTRAL_API_BASE = "https://api.mistral.ai/v1"
OCR_MODEL = "mistral-ocr-latest"
SUMMARY_MODEL = "mistral-small-latest"

# Overpass (OpenStreetMap) - źródło granicy dzielnicy, ulic, adresów i obiektów
OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# Ulice, które mogą leżeć tuż za granicą Ursusa, a interpelacje ich dotyczą.
# Punkty na nich przyjmujemy, jeśli są nie dalej niż BORDER_TOLERANCE_M od granicy.
STREETS_OUTSIDE_OK = ["Połczyńska", "Gierdziejewskiego"]
BORDER_TOLERANCE_M = 400


def load_secrets() -> None:
    """Wczytuje secrets.env (KLUCZ=wartość) do zmiennych środowiskowych.

    Nie nadpisuje zmiennych już ustawionych w środowisku (np. przez systemd).
    """
    if not SECRETS_PATH.exists():
        return
    for raw in SECRETS_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
