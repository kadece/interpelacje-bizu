from pipeline import gazetteer, kluby, parse


def test_club_patterns_do_not_match_inside_words():
    cfg = kluby.load_clubs()
    assert kluby.clubs_in_text("Klub Radnych Prawo i Sprawiedliwość", cfg) == ["PiS"]
    assert kluby.clubs_in_text("Klub Radnych KO", cfg) == ["KO"]
    assert kluby.clubs_in_text('Klub Radnych "Bezpieczny i Zielony Ursus"', cfg) == ["BiZU"]
    assert kluby.clubs_in_text("Stowarzyszenie Obywatelskie w Ursusie", cfg) == ["SOwU"]
    assert kluby.clubs_in_text("opis i zapis kolejki", cfg) == []


def test_fallback_to_radni_and_multiple_authors():
    document = {"radny": "Grylak Dariusz, Daukszewicz Krzysztof", "klub": "", "data": "13.06.2024"}
    kluby.assign(document, kluby.load_clubs(), kluby.load_radni())
    assert document["kluby"] == ["PiS", "BiZU"]
    assert document["radni"] == ["Grylak Dariusz", "Daukszewicz Krzysztof"]


def test_group_letter_gets_group_author_and_members_come_from_config():
    document = {"slug": "grupa-radnych-interpelacja-nr-618", "radny": None,
                "klub": 'Klub Radnych "Bezpieczny i Zielony Ursus"', "data": "2026-10-05"}
    kluby.assign(document, kluby.load_clubs(), [])
    assert document["radny"] == kluby.GROUP_AUTHOR
    assert document["kluby"] == ["BiZU"]
    radni_cfg = [{"nazwa": "Krzysztof Daukszewicz", "kluby": [{"klub": "BiZU"}]},
                 {"nazwa": "Adam Chmielewski", "kluby": [{"klub": "SOwU"}]}]
    assert kluby.members("BiZU", radni_cfg) == ["Daukszewicz Krzysztof"]
    assert kluby.is_member("Krzysztof Daukszewicz", ["Daukszewicz Krzysztof"])


def test_unknown_club_is_inne():
    document = {"radny": "Ktoś Nowy", "klub": "", "data": "2025-01-01"}
    kluby.assign(document, kluby.load_clubs(), kluby.load_radni())
    assert document["kluby"] == ["inne"]


def test_iso_date():
    assert kluby.iso_date("13.06.2024") == "2024-06-13"
    assert kluby.iso_date("2024-06-13 10:00") == "2024-06-13"
    assert kluby.iso_date("") is None


DETAIL = """
<article class="bip-article">
 <div class="bip-article-data-tile"><dt>Interpelacja/zapytanie</dt><dd>Interpelacja</dd></div>
 <div class="bip-article-data-tile"><dt>Numer</dt><dd>65</dd></div>
 <div class="bip-article-data-tile"><dt>Radny</dt><dd>Daukszewicz Krzysztof</dd></div>
 <div class="bip-article-data-tile"><dt>Klub</dt><dd>Klub Radnych "Bezpieczny i Zielony Ursus"</dd></div>
 <div class="bip-article-data-tile"><dt>Odpowiedź</dt><dd>Udzielono</dd></div>
 <div class="sublist-container"><h3>Treść interpelacji</h3><a href="/documents/1/pismo.pdf">pismo.pdf</a></div>
 <div class="sublist-container"><h3>Odpowiedź</h3><a href="/documents/1/odp.pdf">odp.pdf</a></div>
</article>
"""


def test_parse_detail_separates_letter_and_answer():
    fields = parse.parse_detail(DETAIL, "https://bip.warszawa.pl/web/ursus/-/x")
    assert fields["pdf_pismo_url"].endswith("pismo.pdf")
    assert fields["pdf_odpowiedz_url"].endswith("odp.pdf")
    assert fields["status"] == "udzielono"
    assert fields["numer"] == 65


def test_stitch_rings():
    rings = gazetteer._stitch_rings([[[0, 0], [1, 0]], [[1, 1], [1, 0]], [[1, 1], [0, 1], [0, 0]]])
    assert len(rings) == 1 and rings[0][0] == rings[0][-1] and len(rings[0]) == 5
