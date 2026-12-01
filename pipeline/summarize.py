"""Krotkie, neutralne podsumowania tresci pisma i odpowiedzi (model jezykowy, opcjonalne)."""
from . import llm

PROMPT = (
    "Streszczasz dokumenty Rady Dzielnicy Ursus m.st. Warszawy do publicznej mapy, "
    "na ktorej sa pisma radnych WSZYSTKICH klubow. Pisz rzeczowo i neutralnie, bez ocen, "
    "bez przymiotnikow wartosciujacych, w trzeciej osobie (\"Radny pyta...\", "
    "\"Radna wnioskuje...\", \"Zarzad odpowiada...\"). Kazde pole: 1-2 krotkie zdania. "
    "Nie podawaj imion i nazwisk osob prywatnych ani ich adresow.\n"
    "1) pole \"pismo\" - czego dotyczy pismo i o co radny pyta / wnioskuje,\n"
    "2) pole \"odpowiedz\" - co odpowiada zarzad dzielnicy (konkret: zgoda, odmowa, termin, "
    "przekazanie do innej jednostki); jesli tresc odpowiedzi jest pusta, zostaw puste pole.\n"
    'Zwroc TYLKO JSON: {"pismo": "...", "odpowiedz": "..."}\n\n'
)


def _as_text(value) -> str:
    """Model czasem zwraca w polu obiekt albo listę zamiast zdania - sklejamy tekst."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return " ".join(_as_text(v) for v in value.values()).strip()
    if isinstance(value, (list, tuple)):
        return " ".join(_as_text(v) for v in value).strip()
    return str(value).strip()


def summarize(document: dict) -> None:
    """Uzupelnia document o podsumowanie_pismo / podsumowanie_odpowiedz (auto)."""
    if not llm.available():
        return
    prompt = (
        PROMPT
        + "TEMAT: " + (document.get("temat") or "") + "\n\n"
        + "PISMO (OCR):\n" + (document.get("tresc") or "")[:8000] + "\n\n"
        + "ODPOWIEDZ (OCR):\n" + (document.get("tresc_odpowiedzi") or "")[:8000]
    )
    try:
        parsed = llm.chat_json(prompt, timeout=120)
    except Exception as error:  # noqa: BLE001 - podsumowanie nie moze zepsuc update'u
        print("  ! podsumowanie %s nie powiodlo sie: %s" % (document.get("id"), error))
        if document.get("podsumowanie_odpowiedz") is None:
            document["podsumowanie_odpowiedz"] = ""
        return
    if not document.get("podsumowanie_pismo"):
        document["podsumowanie_pismo"] = _as_text(parsed.get("pismo")) or None
    if not document.get("podsumowanie_odpowiedz"):
        document["podsumowanie_odpowiedz"] = _as_text(parsed.get("odpowiedz"))
    document["podsumowanie_auto"] = True
