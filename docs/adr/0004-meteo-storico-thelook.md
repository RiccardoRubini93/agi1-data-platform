# ADR 0004 — Meteo storico OpenWeather per le città di TheLook

- **Stato:** proposta (diventa accettata al merge della PR)
- **Data:** 2026-11-29
- **Decisa da:** RiccardoRubini93 (DP-018: opzione A, scenario S2)
- **Card:** DP-018

## Contesto

L'utente vuole capire se il clima influenza l'acquisto di certe categorie di capi in TheLook (`bigquery-public-data.thelook_ecommerce`, dataset pubblico e fittizio, location US). Il join con TheLook lo fa l'utente nel suo progetto: alla piattaforma spetta solo portare il **meteo storico da OpenWeather (OWM)** per le location e il periodo giusti.

Fatti rilevati in DP-018:

- **Periodo:** TheLook va dal 14/01/2019 in poi, con date generate anche nel futuro. Circa l'85% dei capi è dal 2022.
- **Città:** i clienti stanno soprattutto in Cina, USA e Brasile; nessuno in Italia. Le prime 30 città coprono il 22,6% dei capi non cancellati.
- **Coordinate:** le lat/lon dei clienti cinesi in TheLook non corrispondono alle città (es. Shanghai a 32,9N/115,9E).
- **Fonte:** il piano free di OWM non ha storico. La pipeline attuale (ADR 0002) raccoglie solo una foto al giorno da oggi in avanti.

## Decisione

1. **Fonte:** OWM **One Call 3.0, endpoint `day_summary`**: una chiamata per città e per giorno, con l'aggregato giornaliero locale (temperatura min/max/mattina/pomeriggio/sera/notte, precipitazione totale, umidità, nuvolosità, vento massimo).
   - Serve l'abbonamento "One Call by Call" sull'account dell'utente, con **limite giornaliero impostato a 1.000 chiamate**, cioè la quota gratuita (opzione A).
   - Il secret resta `agi1-owm-api-key-dev`, la stessa chiave.
2. **Città:** le prime 30 città di TheLook per capi non cancellati, esclusa la città "null". Stanno in un seed versionato `thelook_cities.csv` con:
   - `thelook_country` e `thelook_city` **identici a TheLook** (sono la chiave di join);
   - lat/lon **reali** e fuso IANA, con la fonte delle coordinate documentata;
   - `city_id` interno.
3. **Periodo:** dal **2022-01-01 a ieri** (scenario S2, circa 54k chiamate), poi ogni giorno il giorno precedente.
4. **Esecuzione:**
   - una seconda Cloud Function `agi1-owm-history-dev`, nello stesso package e con gli stessi SA, chiamata ogni ora da Cloud Scheduler;
   - un **budget di chiamate per esecuzione** (circa 37 all'ora, cioè circa 900 al giorno) lascia margine sotto le 1.000;
   - procede dal giorno più recente al più vecchio, quindi i giorni nuovi entrano per primi;
   - salta le coppie (città, giorno) già presenti e si ferma al primo 429.
   - Il backfill dura circa 2 mesi, poi a regime servono circa 30 chiamate al giorno.
5. **Dati:**
   - un oggetto per città e giorno: `gs://…-landing-dev/openweathermap/day_summary/dt=YYYY-MM-DD/city=<city_id>.ndjson`, creato con `if_generation_match=0`. Il nome deterministico rende il backfill idempotente;
   - external table raw `owm_day_summary` (hive su `dt` e `city`);
   - una vista staging piatta;
   - una vista mart **`fct_weather_daily_city`**, con una riga per città e data locale e le colonne `thelook_country`/`thelook_city` per il join.
6. **Location:** tutto resta in **EU**, come la pipeline esistente. L'utente ha detto che la location del join non conta. Se servirà unire con TheLook (US), la copia o l'export sono a carico suo, oppure saranno una card futura.

## Conseguenze

- **Bootstrap:** il runtime SA della function deve poter **leggere** il landing, non solo crearvi oggetti, per sapere quali giorni mancano. Serve `objectViewer` su `landing-dev` in `infra/bootstrap`, modifica a cura dell'utente.
- **Costo:** zero finché il limite giornaliero dell'account OWM resta a 1.000. Il limite è l'unica protezione contro un addebito: va impostato nell'account, non solo nel codice.
- **Data locale:** `day_summary` aggrega per data locale tramite il parametro `tz`. La function calcola l'offset per ogni data dal fuso IANA della città, ora legale compresa.
- **Copertura:** 30 città su migliaia (22,6% dei capi). Aggiungere città costa circa 1.790 chiamate ciascuna per lo storico, cioè circa 2 giorni di quota.
- **Dati fittizi:** TheLook è generato, quindi una correlazione nulla è il risultato atteso. La pipeline resta riusabile su dati reali.
- **Licenza ODbL di OpenWeather:** attribuzione "Weather data © OpenWeather" anche su questi dati e su ciò che ne deriva.
