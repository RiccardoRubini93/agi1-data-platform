# Ingestion OpenWeatherMap

Client Python per le API gratuite di OpenWeatherMap: meteo corrente (`/data/2.5/weather`) e previsioni a 5 giorni / 3 ore (`/data/2.5/forecast`) per le 54 città dei seed: le 10 italiane in `cities.csv` e le 44 di TheLook in `thelook_cities.csv`. Scrive file NDJSON con il layout del bucket landing. La CLI scrive su disco; l'entry point Cloud Function (`main.py`) scrive su GCS. Il deploy della function è una card separata.

## Output

```
<out-dir>/openweathermap/<endpoint>/dt=YYYY-MM-DD/hour=HH/run-<run_id>.ndjson
```

Data e ora sono UTC (quelle di `ingested_at`, uguale per tutte le righe di un run). Una riga per città:

```json
{"city_id": "rome", "endpoint": "current", "ingested_at": "2026-03-05T07:30:15+00:00", "run_id": "…", "payload": { "...risposta originale OWM..." }}
```

Se una città fallisce le altre proseguono; il log finale riporta `ok=N ko=M`. Codici di uscita: `0` tutte ok, `1` almeno una città fallita, `2` chiave mancante o `--cities` non valido.

## Esecuzione in locale

Da un terminale con la propria chiave (non va mai committata né incollata in issue/PR):

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r pipelines/ingestion/openweathermap/requirements.txt

export OWM_API_KEY=<la-tua-chiave>
python -m pipelines.ingestion.openweathermap --endpoint current --out-dir /tmp/owm
python -m pipelines.ingestion.openweathermap --endpoint forecast --out-dir /tmp/owm --cities rome,milan
```

Test (senza rete e senza chiave): `pip install -r pipelines/ingestion/openweathermap/requirements-dev.txt && python -m pytest -q`.

## Cloud Function

Entry point HTTP `owm_ingest` in `main.py` (functions-framework). Una invocazione scarica per tutte le 54 città (`cities.csv` + `thelook_cities.csv`) i soli endpoint selezionati e scrive un nuovo oggetto per endpoint:

```
gs://$LANDING_BUCKET/openweathermap/<endpoint>/dt=YYYY-MM-DD/hour=HH/run-<run_id>.ndjson
```

**Quali endpoint.** `current` a ogni invocazione (lo Scheduler orario è la card DP-022). `forecast` solo se l'ora locale `Europe/Rome` dell'invocazione è 06 (06:00-06:59, ora legale compresa), cioè una volta al giorno. Il parametro `?endpoints=` forza la scelta, per i lanci manuali: `?endpoints=current,forecast` li esegue entrambi, `?endpoints=current` solo il current; un valore sconosciuto dà 400 senza chiamare OWM.

**Campi delle righe.** Le righe delle città italiane non cambiano. Quelle delle città TheLook aggiungono `thelook_country`, `thelook_city` e `timezone` (e non hanno `name` né `country`). Un `city_id` duplicato tra i due seed è un errore (`ValueError`).

Gli oggetti sono creati con `if_generation_match=0` (mai sovrascritti): basta il ruolo `objectCreator`. La logica città x endpoint e il layout sono condivisi con la CLI (`core.py`).

| Variabile | Contenuto |
|---|---|
| `LANDING_BUCKET` | nome del bucket landing, senza `gs://` |
| `OWM_API_KEY` | chiave OpenWeatherMap (in cloud iniettata da Secret Manager) |

Se una delle due manca la risposta è 500 con il solo nome della variabile. Risposta: 200 con `{"run_id": "…", "endpoints": {"current": {"ok": 54, "ko": 0}}}` (più `forecast` se eseguito) se tutte le città riescono, altrimenti 500 con gli stessi conteggi. Una run solo current fa 54 chiamate a OWM (circa 54 s per il throttle a 1 chiamata/s), con il forecast 108 (circa 108 s), dentro il timeout di 300 s.

Il sorgente deployato è la cartella di questo package (`main.py` top-level, `requirements.txt` con versioni fissate).

### Prova locale

Scrive davvero su GCS e chiama OWM: usare un bucket di prova e credenziali proprie (ADC con permesso di creazione oggetti). Non committare la chiave.

```bash
pip install -r pipelines/ingestion/openweathermap/requirements.txt
export OWM_API_KEY=<la-tua-chiave> LANDING_BUCKET=<bucket-di-prova>
functions-framework --source pipelines/ingestion/openweathermap/main.py --target owm_ingest --port 8080
# in un altro terminale
curl -s -X POST localhost:8080
```

I test usano uno storage finto e `responses`: nessuna rete, nessuna chiamata GCP.

## Comportamento del client

- Timeout 10 s; al massimo 3 tentativi con backoff esponenziale (1 s, 2 s) su 429, 5xx, timeout ed errori di connessione; nessun retry su 401/403/404.
- Al massimo 1 chiamata al secondo.
- La chiave `appid` viaggia in query string: gli errori sono sollevati come `OwmError` con URL redatta (`appid=***`) e senza causa originale, così la chiave non compare in log o traceback.

## Limiti del piano free

Il piano free consente 60 chiamate al minuto e 1.000.000 al mese; una run fa 54 chiamate per endpoint; con current orario (24 x 54) e forecast giornaliero (54) sono 1.350 chiamate al giorno, circa 41.000 al mese. Il forecast free ha passo di 3 ore su 5 giorni. Verificare i limiti aggiornati sul sito OpenWeather.

## Città TheLook

`thelook_cities.csv` elenca 44 città del dataset pubblico `bigquery-public-data.thelook_ecommerce`: le 30 con più utenti (Cina, Corea, Giappone, USA, Brasile, UK, Spagna) più 14 di paesi europei e australiani (Francia, Germania, Australia, Belgio, Polonia, DP-024), per collegare meteo e ordini. Il seed contiene solo i nomi delle città, necessari alla chiave di join; nessuna tabella di TheLook è copiata in questo progetto. Colonne: `city_id,thelook_country,thelook_city,lat,lon,timezone`. È un seed letto dalla function (DP-021) accanto a `cities.csv`; il file è incluso nello zip del sorgente in `infra/modules/owm_function/main.tf`. Il piano free non ha storico (ADR 0004): si raccoglie da oggi in avanti.

- **Chiave di join:** (`thelook_country`, `thelook_city`) corrisponde a `users.country` e `users.city` di TheLook, scritti identici (anche "Brasil", "São Paulo", "Xi'an", "Shan Tou"). Le lat/lon di TheLook per la Cina sono false, quindi qui si usano coordinate reali del centro città.
- **`city_id`:** slug ASCII con prefisso ISO2 del paese (`cn-shanghai`, `br-sao-paulo`); non collide con gli id senza prefisso di `cities.csv`.
- **Fonte coordinate:** centri città da Wikipedia / GeoNames (conoscenza nota, nessuna chiamata di rete), 4 decimali, valori arrotondati e verificati solo per plausibilità con bounding box per paese. `timezone` è un nome IANA (Salvador: `America/Bahia`, tutta la Cina: `Asia/Shanghai`, Houston: `America/Chicago`).
- **Francia, Germania, Australia, Belgio, Polonia (DP-024):** `city_id` come sopra (`fr-paris`, `de-munchen`, `au-sydney`, `be-ghent`, `pl-bogatynia`, `pl-gorzow-wielkopolski`…). Nome con diacritici identico a TheLook (`München`, `Gorzów Wielkopolski`). Fusi: `Europe/Paris`, `Europe/Berlin`, `Europe/Brussels`, `Europe/Warsaw`, `Australia/Sydney`, `Australia/Melbourne`, `Australia/Brisbane`. Le 14 coppie sono state verificate presenti in `users` con una query di sola lettura (solo `country, city, COUNT(*)`).
- **Poland:** Bogatynia e Gorzów Wielkopolski sono città piccole e il dataset è sintetico: il paese non è una vera "capitale meteo" per gli ordini, le coordinate sono quelle reali della città. "Schwedt/Oder", finita sotto Poland ma in realtà tedesca, è esclusa di proposito.
- **Omonimie:** "Fuzhou" è Fuzhou (Fujian), capoluogo con circa 8 milioni di abitanti, più grande di Fuzhou (Jiangxi). "Shan Tou" è Shantou (Guangdong).
- **Test:** `tests/ingestion/openweathermap/test_thelook_cities.py` (offline) controlla numero righe, id, coppie attese, range e bounding box per paese (inclusi FR, DE, AU, BE, PL), fusi IANA.

## Attribuzione

Weather data © OpenWeather. I dati sono rilasciati con licenza ODbL: attribuzione obbligatoria, e le risposte reali non vanno committate nel repo (le fixture dei test sono sintetiche).
