# Ingestion OpenWeatherMap

Client Python per le API gratuite di OpenWeatherMap: meteo corrente (`/data/2.5/weather`) e previsioni a 5 giorni / 3 ore (`/data/2.5/forecast`) per le 10 città in `cities.csv`. Scrive file NDJSON con il layout del bucket landing. Non usa GCP: upload e load in BigQuery arriveranno con una card successiva.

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

## Comportamento del client

- Timeout 10 s; al massimo 3 tentativi con backoff esponenziale (1 s, 2 s) su 429, 5xx, timeout ed errori di connessione; nessun retry su 401/403/404.
- Al massimo 1 chiamata al secondo.
- La chiave `appid` viaggia in query string: gli errori sono sollevati come `OwmError` con URL redatta (`appid=***`) e senza causa originale, così la chiave non compare in log o traceback.

## Limiti del piano free

Il piano free consente 60 chiamate al minuto e 1.000.000 al mese; una run completa fa 10 chiamate per endpoint. Il forecast free ha passo di 3 ore su 5 giorni. Verificare i limiti aggiornati sul sito OpenWeather.

## Attribuzione

Weather data © OpenWeather. I dati sono rilasciati con licenza ODbL: attribuzione obbligatoria, e le risposte reali non vanno committate nel repo (le fixture dei test sono sintetiche).
