# Interpelacje Rady Dzielnicy Ursus

Nieoficjalny, automatycznie aktualizowany serwis z interpelacjami, zapytaniami i wnioskami radnych **Rady Dzielnicy Ursus m.st. Warszawy, kadencja 2024–2029**. Jeden silnik generuje dwie strony:

- **wyszukiwarkę klubu „Bezpieczny i Zielony Ursus”** (BiZU) – `docs/index.html`: filtry po obszarach MSI, kategoriach, radnych i datach, pełna treść pisma (OCR), odpowiedź i streszczenie,
- **mapę całej rady** – `docs/mapa/`: każde pismo, które wskazuje miejsce, jest punktem na mapie. Kolor oznacza klub: pomarańczowy SOwU, zielony BiZU, czerwony KO, niebieski PiS, szary dla niezrzeszonych. Kształt oznacza rodzaj pisma: koło to interpelacja, kwadrat zapytanie, romb wniosek. Okienko punktu pokazuje autora, datę, obszar MSI, kategorie, streszczenie pytania i odpowiedzi oraz link do BIP. Filtry: klub, obszar MSI, kategoria, rodzaj, odpowiedź, radny, daty.

  **Obszar MSI** (Gołąbki, Szamoty, Niedźwiadek, Czechowice, Skorosze) wynika z położenia punktów (granice obszarów z OpenStreetMap): adres, skrzyżowanie lub obiekt należy do obszaru, w którym leży, a sama ulica do obszarów, przez które biegnie (co najmniej 25% jej długości w Ursusie). **Kategorie** wybiera model językowy z pełnej treści pisma po OCR, zawsze z listy w `config/taxonomy.yml`; bez modelu działa słownik słów kluczowych.

Dane pochodzą w całości z [BIP m.st. Warszawy](https://bip.warszawa.pl/web/ursus/interpelacje-zapytania-szukaj). Mapa korzysta z danych © autorów OpenStreetMap (ODbL).

## Jak to działa

```
BIP (wszystkie kluby) → strony szczegółów (metadane + PDF) → klub (pole „Klub” z BIP, zapasowo config/radni.yml)
  → OCR skanów (Mistral OCR albo tesseract) → tagi → miejsca → streszczenia
  → docs/ (wyszukiwarka BiZU + mapa) → git push → GitHub Pages
```

WAF portalu BIP odrzuca żądania z serwerów chmurowych (np. GitHub Actions dostaje HTTP 403). Dlatego dane pobiera komputer albo serwer domowy, a GitHub tylko publikuje gotowe strony.

| moduł | rola |
|---|---|
| `pipeline/fetch.py` | stronicowanie wyszukiwarki BIP: kadencja 2024–2029, wszystkie kluby (`config/kluby.yml` → `pobieranie`) |
| `pipeline/parse.py` | metadane i linki PDF ze stron szczegółów |
| `pipeline/kluby.py` | przypisanie pisma do klubu lub klubów (kilku autorów) |
| `pipeline/ocr.py` | OCR: Mistral OCR albo lokalny tesseract (`OCR_PROVIDER`) |
| `pipeline/llm.py` | wspólny model językowy: Mistral API albo serwer zgodny z OpenAI (Ollama/vLLM na serwerze domowym) |
| `pipeline/classify.py` | kategorie z treści OCR (model, zapasowo słownik `config/taxonomy.yml`) |
| `pipeline/gazetteer.py` | granica Ursusa, ulice, adresy, obiekty i osiedla z OSM → `data/geo/gazetteer.json` |
| `pipeline/geo.py` | miejsca z treści pisma → punkty na mapie |
| `pipeline/summarize.py` | neutralne streszczenia pisma i odpowiedzi (1–2 zdania) |
| `pipeline/build.py` | strony statyczne w `docs/` (Jinja2, vanilla JS, Leaflet) |

### Zasady umieszczania na mapie

- Miejsce wskazuje model językowy. Bez modelu robi to słownik ulic: rozpoznaje ulice poprzedzone „ul.”, „ulicy”, „al.”, „placu”, „skrzyżowaniu”. Adresy z nagłówków i pieczątek (np. Urzędu Dzielnicy) są pomijane, a lista takich adresów jest w `config/miejsca.yml` → `pomijaj`.
- **Adres** trafia w punkt adresowy z OSM. Gdy numeru nie ma w OSM, punkt trafia pod najbliższy numer tej samej parzystości (do ±6).
- **Sama ulica** daje punkt w połowie długości jej odcinka w Ursusie, na osi jezdni.
- **Skrzyżowanie** daje punkt przecięcia osi obu ulic.
- **Obiekt** (szkoła, przedszkole, park…) bierze współrzędne z OSM albo z `config/miejsca.yml`.
- **Osiedle** daje punkt orientacyjny (przerywany obrys), ale tylko wtedy, gdy w piśmie nie ma nic dokładniejszego.
- Punkt **musi leżeć w Ursusie**. Wyjątek to ulice z `STREETS_OUTSIDE_OK` w `pipeline/config.py` (Połczyńska, Gierdziejewskiego), dopuszczone do 400 m za granicą. U nich „połowa ulicy” liczy się dla odcinka przy granicy.
- **Pismo bez adresu i bez miejsca nie trafia na mapę.** Na liście obok mapy jest widoczne po zaznaczeniu „pokaż także pisma bez miejsca”.

Uwaga na koszty: `--relocate` bez `--no-llm` wysyła do modelu każde pismo, którego miejsca pochodzą ze słownika. Pełny przebieg zapisuje stan co 10 pism, więc można go przerwać i wznowić bez utraty opłaconego OCR.

Model wywołuje się raz na pismo, a wynik zapisuje się w `lok_wzmianki`. Zamiana wzmianek na współrzędne liczy się na nowo przy każdym przebiegu, więc poprawki słowników działają od razu (`--relocate`).

## Konfiguracja

- `secrets.env` (ignorowany przez gita), jedna zmienna na linię:
  - `MISTRAL_API_KEY=...` – Mistral OCR, streszczenia, tagi i miejsca,
  - albo model z serwera domowego: `LLM_PROVIDER=openai`, `LLM_BASE_URL=http://localhost:11434/v1`, `LLM_MODEL=mistral-small` (+ ewentualnie `LLM_API_KEY`),
  - `OCR_PROVIDER=tesseract` wymusza darmowy OCR lokalny (`tesseract-ocr-pol` + `poppler-utils`).
- `config/kluby.yml` – kluby, kolory, wzorce nazw z BIP i sposób pobierania.
- `config/radni.yml` – zapasowe przypisanie radny → klub (z datami), gdy BIP nie poda klubu.
- `config/miejsca.yml` – brakujące w OSM miejsca i adresy do pominięcia.
- `overrides.yml` – ręczne korekty pojedynczych pism (tagi, streszczenia, `lokalizacje`).
- **GitHub Pages**: *Settings → Pages → Deploy from a branch* → `main`, folder `/docs`. Mapa będzie pod `…/interpelacje-bizu/mapa/`.

Szacunkowy koszt Mistrala dla całej rady (OCR 4 USD/1000 stron): pierwsze zapełnienie to kilkanaście–kilkadziesiąt USD, zależnie od liczby pism. Kolejne miesiące kosztują grosze.

## Uruchomienie

```bash
python3 -m venv .venv && .venv/bin/pip install -r pipeline/requirements.txt
.venv/bin/python -m pipeline.run --refresh-geo --max-pages 1 --max-docs 5   # próbka (OCR i model tylko dla tych 5 pism)
.venv/bin/python -m pipeline.run --plan             # bez kosztów: ile PDF-ów do OCR i pism do modelu
.venv/bin/python -m pipeline.run --max-process 100  # porcja: płatny OCR/model dla najwyżej 100 pism (najnowsze najpierw)
.venv/bin/python -m pipeline.run                    # pełna aktualizacja (przyrostowa)
.venv/bin/python -m pipeline.run --relocate --no-llm  # bez BIP i bez kosztów: przelicz punkty i przebuduj strony
.venv/bin/python -m pipeline.run --build-only       # tylko przebudowa stron
.venv/bin/python -m pipeline.run --probe-kluby      # ID klubów w wyszukiwarce BIP (gdyby były potrzebne)
.venv/bin/pip install -r requirements-dev.txt      # pytest (tylko do testów)
.venv/bin/python -m pytest tests                    # testy (bez sieci)
python -m tests.demo_build /tmp/demo                # podgląd mapy na danych syntetycznych
```

Po każdym przebiegu plik `data/do_sprawdzenia.md` zawiera listę pism z nierozpoznanym miejscem oraz pism bez żadnego miejsca (z linkami do BIP). Poprawki wpisuje się w `overrides.yml` albo `config/miejsca.yml`.

## Windows: cotygodniowa aktualizacja (Harmonogram zadań)

```powershell
python -m venv .venv; .venv\Scripts\pip install -r pipeline\requirements.txt
# secrets.env jak wyżej; git musi umieć pushować bez pytania o hasło
powershell -ExecutionPolicy Bypass -File deploy\windows\register-task.ps1            # poniedziałek 5:17
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\update-windows.ps1 -NoPush  # próba ręczna bez publikacji
Start-ScheduledTask Interpelacje-BiZU-Update                                         # przebieg od razu
Get-Content $env:LOCALAPPDATA\interpelacje-bizu\update.log -Tail 40                  # log
```

Zadanie `Interpelacje-BiZU-Update` uruchamia `deploy\windows\run-hidden.vbs`, który bez okna odpala `scripts\update-windows.ps1`. Ten robi `git pull`, przebieg pipeline'u z `--max-process 60` (limit płatnego OCR i modelu na przebieg), a potem commit i push `data/` i `docs/`. Blokada `.update.lock` nie pozwala uruchomić dwóch przebiegów naraz. Termin przegapiony przy wyłączonym komputerze nadrabia się po włączeniu. Git działa bez okien logowania (`GCM_INTERACTIVE=never`), więc wygasły token kończy się błędem w logu, a nie zawieszeniem. Przenośnego gita wskazuje parametr `-GitCmd` albo zmienna `INTERPELACJE_GIT_CMD`.

## Serwer domowy: comiesięczna aktualizacja (systemd)

```bash
git clone https://github.com/kadece/interpelacje-bizu ~/interpelacje-bizu && cd ~/interpelacje-bizu
python3 -m venv .venv && .venv/bin/pip install -r pipeline/requirements.txt
# secrets.env jak wyżej; git musi umieć pushować (klucz SSH albo token w credential helperze)
mkdir -p ~/.config/systemd/user && cp deploy/interpelacje-update.* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now interpelacje-update.timer
sudo loginctl enable-linger "$USER"      # timer działa bez zalogowania
systemctl --user start interpelacje-update.service   # pierwszy przebieg od razu
journalctl --user -u interpelacje-update -f
```

`scripts/update.sh` robi `git pull`, przebieg pipeline'u, a potem commit i push `data/` i `docs/`, jeśli coś się zmieniło. Blokada pliku nie pozwala uruchomić dwóch przebiegów naraz. Timer startuje 1. dnia miesiąca o 4:17 i nadrabia przebieg, jeśli serwer był wtedy wyłączony. Pipeline jest przyrostowy, więc częstsze uruchamianie, np. co tydzień, też działa.

## Zastrzeżenia

Serwis jest nieoficjalny i tworzony automatycznie. Teksty pochodzą z OCR skanów i mogą zawierać błędy. Streszczenia i położenie punktów wyznacza automat (zawsze z linkiem do źródła), a rozstrzyga dokument w BIP. `robots.txt` BIP nie zabrania pobierania. Pipeline odpytuje BIP z opóźnieniem 1,5 s między żądaniami.
