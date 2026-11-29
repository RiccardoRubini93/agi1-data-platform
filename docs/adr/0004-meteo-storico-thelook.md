# ADR 0004 — Meteo OpenWeather (piano free) per le città di TheLook

- **Stato:** proposta (diventa accettata al merge della PR)
- **Data:** 2026-11-29
- **Decisa da:** RiccardoRubini93 (DP-018)
- **Card:** DP-018

## Contesto

L'utente vuole capire se il clima influenza l'acquisto di certe categorie di capi in TheLook (`bigquery-public-data.thelook_ecommerce`, dataset pubblico e fittizio, location US). Il join con TheLook lo fa l'utente nel suo progetto: alla piattaforma spetta solo portare il **meteo da OpenWeather (OWM)** per le location giuste.

Fatti rilevati in DP-018:

- **Periodo:** TheLook va dal 14/01/2019 in poi, con date generate anche nel futuro.
- **Città:** i clienti stanno soprattutto in Cina, USA e Brasile; nessuno in Italia. Le prime 30 città coprono il 22,6% dei capi non cancellati.
- **Coordinate:** le lat/lon dei clienti cinesi in TheLook non corrispondono alle città (es. Shanghai a 32,9N/115,9E).
- **Storico:** il piano free di OWM **non ha storico**. I prodotti storici (One Call 3.0 `day_summary`, History Bulk) richiedono un abbonamento o un acquisto, e l'utente ha deciso di **non sottoscrivere nulla** e restare sul piano free attuale.

## Opzioni considerate

- One Call 3.0 `day_summary` entro la quota gratuita (abbonamento con carta), con storico dal 2022: scartata dall'utente.
- History Bulk a pagamento: scartata.
- **Piano free, raccolta da oggi in avanti: scelta.**

## Decisione

1. **Fonte:** gli endpoint free già in uso, **Current Weather** e **5 day / 3 hour Forecast**, con la stessa chiave e lo stesso secret. Nessun abbonamento.
2. **Città:**
   - le 10 città italiane di DP-004 restano;
   - si aggiungono **44 città di TheLook** (DP-020 e DP-024), da un seed versionato `thelook_cities.csv`:
     - le prime 30 per capi venduti, esclusa la città "null";
     - 14 città dei paesi che restavano scoperti: Francia, Germania, Australia, Belgio e Polonia. Colombia, Austria e "España" restano fuori (29, 9 e 1 capi), e "Schwedt/Oder" è esclusa perché è tedesca ma risulta sotto Polonia;
     - ogni riga del seed ha:
     - `thelook_country` e `thelook_city` **identici a TheLook**, la chiave di join;
     - lat/lon **reali** e fuso IANA, con la fonte documentata;
     - un `city_id` interno.
3. **Cadenza:**
   - **Current Weather ogni ora**: lo Scheduler esistente passa da giornaliero a orario; la cron string era già una variabile (DP-012). Una foto all'ora permette aggregati giornalieri veri: min, max, media, pioggia cumulata, ore di pioggia.
   - **Forecast una volta al giorno**, solo nell'esecuzione delle 06:00 Europe/Rome, come oggi. Scaricarlo ogni ora moltiplicherebbe per 24 il volume (circa 7 GB l'anno) e le scansioni delle viste forecast.
   - Volume con 54 città (10 italiane e 44 TheLook): 54 × 24 + 54 = circa 1.350 chiamate al giorno, circa 41k al mese, sotto il limite free di 1M al mese e di 60 al minuto (throttle a 1/s). Una run con il forecast dura circa 108 s, dentro il timeout di 300 s.
4. **Periodo:** **dal deploy in avanti**, senza fine. Non esiste backfill.
5. **Dati:**
   - stesso landing, stessa function e stesse external table e viste staging (ADR 0002);
   - le righe delle città TheLook portano `thelook_country`, `thelook_city` e il fuso;
   - nuova vista mart **`fct_weather_daily_city`**, una riga per città e **data locale**, con gli aggregati delle osservazioni orarie, un flag di giornata completa e la chiave di join verso TheLook.
6. **Location:** tutto resta in **EU**. L'utente ha detto che la location del join non conta.
7. **Nessun dato di TheLook nel progetto** (richiesta dell'utente, 2026-11-29). Dal dataset TheLook arrivano solo i nomi `country`/`city` delle città nel seed, che servono come chiave di join; le tabelle, i capi e gli ordini restano dove sono, e il join lo fa l'utente. Le verifiche sui nomi sono query in sola lettura su `bigquery-public-data.thelook_ecommerce`, con `maximum_bytes_billed`, e non salvano nulla.

## Conseguenze

- **Nessuna analisi sul passato.** La sovrapposizione con TheLook cresce di un giorno al giorno: dopo 1 mese ci sono circa 30 giorni per città, e una correlazione leggibile richiede diversi mesi, meglio un anno per coprire le stagioni. Se in futuro servirà lo storico, si riapre la scelta tra abbonamento e fonte alternativa.
- **Nessuna modifica al bootstrap** e nessun costo aggiuntivo: stessi SA, stessa chiave.
- **`fct_weather_daily` (DP-015) cambia significato:** con la cadenza oraria diventa l'ultima osservazione del giorno (circa le 23:00) invece di quella delle 06:00. Per gli aggregati giornalieri si usa `fct_weather_daily_city`.
- **Più volume** nel landing: circa 1,5 MB al giorno, circa 0,5 GB l'anno. Il costo è trascurabile. Le viste che scansionano tutto lo storico (es. `fct_forecast_latest`) vanno tenute d'occhio.
- **Copertura:** 44 città su migliaia, cioè circa il 22,6% dei capi per le prime 30 più circa 19k capi dei cinque paesi aggiunti. Aggiungere altre città costa solo chiamate free.
- **Dati fittizi:** TheLook è generato, quindi una correlazione nulla è il risultato atteso.
- **Licenza ODbL di OpenWeather:** attribuzione "Weather data © OpenWeather" su questi dati e su ciò che ne deriva.
