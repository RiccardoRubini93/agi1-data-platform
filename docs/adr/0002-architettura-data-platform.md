# ADR 0002 — Architettura della data platform e prima sorgente OpenWeatherMap

- **Stato:** proposta (diventa accettata al merge della PR)
- **Data:** 2026-11-29
- **Decisa da:** RiccardoRubini93 (DP-003 e DP-004, decisioni del 2026-11-29)
- **Card:** DP-003 (architettura), DP-004 (sorgente OpenWeatherMap)

## Contesto

La piattaforma vive nel progetto GCP condiviso `d-one-deploy-mark1` (ADR 0001): ogni risorsa ha prefisso `agi1`, la CI scrive solo via Terraform e i service account hanno permessi minimi. La prima sorgente scelta dall'utente è l'API di OpenWeatherMap (OWM), piano free.

Serviva decidere:

- come si esegue l'ingestion;
- come si passa da landing a raw, staging e mart;
- con quale cadenza;
- dove sta la chiave API;
- quali ambienti si popolano.

## Opzioni considerate

Dettagli e costi nei rapporti di DP-003 e DP-004.

**Architettura (DP-003)**

- **A. Solo BigQuery + Terraform:** external table in raw, viste in staging e mart. Nella versione iniziale i dati erano campioni caricati da Terraform, senza scheduler.
- **B. Loader Python + dbt su GitHub Actions:** richiede un SA `agi1-pipeline-<env>` nel bootstrap e un workflow schedulato.
- **C. GCP-native:** Cloud Run Jobs, Scheduler e Dataform. Richiede nuove API e ruoli di progetto per la CI.

**Sorgente (DP-004)**

- **A.** Piano free: Current Weather + Forecast 5 giorni/3 ore.
- **B.** A + Air Pollution.
- **C.** A + History Bulk a pagamento.

## Decisione

**DP-003: A, modificata.** Gli strati sono quelli dell'opzione A, ma l'ingestion è reale: Cloud Function e Scheduler (card F3). **DP-004: A**, con cadenza giornaliera.

```
Cloud Scheduler (0 6 * * *, Europe/Rome)
  │  OIDC, SA agi1-scheduler-dev
  ▼
Cloud Function owm_ingest (europe-west3, SA agi1-owm-fn-dev, chiave da Secret Manager)
  │  10 città × {current, forecast}, un file nuovo per run
  ▼
gs://d-one-deploy-mark1-agi1-landing-dev/openweathermap/<endpoint>/dt=YYYY-MM-DD/hour=HH/run-<run_id>.ndjson
  │  righe: city_id, endpoint, ingested_at, run_id, payload (JSON originale OWM)
  ▼
agi1_dev_raw      external table owm_current_weather, owm_forecast_3h (hive partitioning dt, hour)
  ▼
agi1_dev_staging  viste stg_owm__current_weather, stg_owm__forecast_3h (colonne piatte, deduplicate)
  ▼
agi1_dev_mart     viste dim_city, fct_weather_daily, fct_forecast_latest
```

1. **Ingestion:** Cloud Function HTTP `owm_ingest` invocata da Cloud Scheduler. La function scrive NDJSON nel landing di dev ed è l'unico componente con nuove API e identità. Il delta del bootstrap è in DP-009, deploy e Terraform in DP-010, DP-011 e DP-012.
2. **Cadenza:** giornaliera, un'esecuzione alle 06:00 ora di Roma per entrambi gli endpoint. La cron string sta in una variabile Terraform, così si passa a orario senza toccare il codice.
3. **Chiave API:**
   - vive solo in Secret Manager (`agi1-owm-api-key-dev`) e l'aggiunge l'utente;
   - Terraform crea solo il contenitore, mai la versione, perché la chiave finirebbe nello state;
   - nessun secret GitHub per OWM;
   - la chiave non deve mai comparire nel repo, in chat, sulla Kanban, nei log o nei messaggi di errore (garanzie di DP-006).
4. **Raw:**
   - external table BigQuery sui file del landing, con hive partitioning su `dt` (DATE) e `hour` (INTEGER);
   - nessun load job e nessuna copia dei dati;
   - il payload OWM resta intero, così un cambio di formato non perde informazioni.
5. **Staging e mart:**
   - **solo viste SQL** definite in Terraform;
   - niente dbt e niente Dataform;
   - niente scheduled query, che girano sul Data Transfer Service e richiederebbero una nuova API e una nuova identità;
   - la deduplica si fa in staging: su (`city_id`, `observed_at`) per il meteo corrente e su (`city_id`, `dt`, `forecast_for`) tenendo l'ultima `ingested_at` per le previsioni (resta la storia delle emissioni giornaliere, `fct_forecast_latest` prende l'ultima). Così i retry dello Scheduler, che creano un nuovo `run_id`, non generano doppioni.
6. **Città:** le 10 del seed `pipelines/ingestion/openweathermap/cities.csv`, con lat e lon fisse e senza Geocoding. `dim_city` nasce dallo stesso file, letto da Terraform (`csvdecode`), così c'è una sola fonte.
7. **Ambienti:** per ora solo dev. Prod arriverà con card dedicate dopo il collaudo di dev.
8. **Consumatori:** query ad hoc in BigQuery. Le descrizioni dei dataset e delle viste mart riportano "Weather data © OpenWeather", come richiede la licenza ODbL.

## Conseguenze

- **Nessun delta al bootstrap per gli strati BigQuery:** dataset, external table e viste li crea `agi1-tf-apply-dev`, che ha già `bigquery.user`. Le card del modello dati non dipendono da DP-009, ma solo da DP-002 (bootstrap applicato, `plan-dev` attivo).
- **Lettura del landing per chi interroga:** le external table su GCS leggono i file con le credenziali di chi esegue la query, anche quando passa da una vista. Chi interroga raw, staging o mart deve quindi avere lettura sul bucket landing. Oggi ce l'hanno l'utente e `agi1-tf-plan-dev`. Un consumatore nuovo (SA, dashboard) richiede un grant sul bucket, oppure la materializzazione descritta al punto successivo.
- **Costo e prestazioni:** ogni query sulle viste rilegge i file NDJSON. Con 20 file al giorno e pochi MB al mese il costo è trascurabile (stima). Per tenere basse le scansioni le query vanno filtrate su `dt`. Se volumi o consumatori crescono, si materializzano raw o mart con un ADR dedicato: tabelle native caricate dalla function, oppure un job schedulato.
- **Buchi nei dati:** con un'esecuzione al giorno c'è una sola osservazione del meteo corrente per città e giorno. Il piano free non ha storico, quindi un'esecuzione mancata è un giorno perso. Non promettiamo copertura completa.
- **Schema del payload:** nell'NDJSON `payload` è un oggetto annidato. Il tipo della colonna in raw (JSON nativo oppure RECORD esplicito con i soli campi usati) va verificato con dry-run e plan nella card delle external table, prima di costruirci sopra le viste.
- **Dati di esempio:** finché DP-012 non ha girato almeno una volta, il landing è vuoto e le viste restituiscono 0 righe. Il collaudo con dati reali delle card del modello dati si fa dopo la prima esecuzione della function.
- **Evoluzione:** passare a orario cambia solo la variabile dello Scheduler (circa 480 chiamate al giorno, dentro il piano free). Aggiungere dbt (opzione B) o lo streaming (opzione C) richiede un nuovo ADR.
