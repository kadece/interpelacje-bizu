from pipeline import classify, geo


def locate(gaz, temat, tresc="", **extra):
    document = dict({"id": "x", "temat": temat, "tresc": tresc}, **extra)
    geo.locate(document, gaz, use_llm=False)
    return document


def test_address_gets_msi_of_its_point(gaz):
    doc = locate(gaz, "progu na ulicy Henryka Brodatego, w pobliżu numeru 55")  # lon 20.893
    assert doc["msi"] == ["Skorosze"]
    assert doc["obszary"] == ["Skorosze"]


def test_street_without_number_gets_every_msi_it_runs_through(gaz):
    # Brodatego: 20.87-20.90 -> 2/3 w zachodnim, 1/3 we wschodnim obszarze
    doc = locate(gaz, "remontu chodnika na ul. Brodatego")
    assert doc["msi"] == ["Gołąbki", "Skorosze"]


def test_street_mostly_in_one_msi(gaz):
    doc = locate(gaz, "ruchu na ul. Posag 7 Panien")  # cała we wschodnim
    assert doc["msi"] == ["Skorosze"]


def test_exception_street_outside_border_gets_nearest_msi(gaz):
    doc = locate(gaz, "nawierzchni ul. Gierdziejewskiego")
    assert doc["msi"] == ["Skorosze"]


def test_no_place_falls_back_to_area_named_in_text(gaz):
    document = {"id": "x", "temat": "budżetu dzielnicy", "tresc": "dotyczy mieszkańców Skoroszy"}
    taxonomy = {"ulice": {"Skorosze": ["Skorosz"]}, "tematy": {"inne": []}}
    classify.classify(document, taxonomy, use_llm=False)
    geo.locate(document, gaz, use_llm=False)
    assert document["lokalizacje"] == []
    assert document["obszary"] == ["Skorosze"]
    assert document["msi"] == []


def test_categories_from_dictionary_without_llm():
    document = {"id": "x", "temat": "wycinki drzew w parku", "tresc": ""}
    taxonomy = {"tematy": {"zieleń i drzewa": ["drzew", "park"], "rowery": ["rower"], "inne": []}}
    classify.classify(document, taxonomy, use_llm=False)
    assert document["tematy"] == ["zieleń i drzewa"]
    assert document["tematy_zrodlo"] == "slownik"


def test_categories_prefer_llm_on_ocr_text(monkeypatch):
    from pipeline import llm
    monkeypatch.setattr(llm, "available", lambda: True)
    seen = {}

    def fake_chat(prompt, timeout=0):
        seen["prompt"] = prompt
        return {"kategorie": ["bezpieczeństwo", "spoza listy", "drogi i chodniki"]}
    monkeypatch.setattr(llm, "chat_json", fake_chat)
    document = {"id": "x", "temat": "oznakowania", "tresc": "Proszę o ustawienie znaku przy przejściu dla pieszych."}
    taxonomy = {"tematy": {"drogi i chodniki": ["chodnik"], "bezpieczeństwo": [], "inne": []}}
    classify.classify(document, taxonomy, use_llm=True)
    assert "ustawienie znaku" in seen["prompt"]
    assert document["tematy"] == ["bezpieczeństwo", "drogi i chodniki"]
    assert document["tematy_zrodlo"] == "llm"
