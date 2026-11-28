---
name: kanban-protocol
description: Protocollo del team AGI1 per usare la Kanban AGI-ONE (progetto agi1-data-platform) - colonne, chi sposta cosa, claim, rapporti, link di prova, tool vietati. Da usare prima di ogni chiamata ai tool mcp__claude_ai_AGI-ONE-ProjectManagement__*.
---

# Protocollo Kanban — progetto `agi1-data-platform`

`nome_folder` è sempre `agi1-data-platform`. Le card hanno codice `DP-NNN` (assegnato dal server).

## Colonne e passaggi

| Colonna (id) | Significato | Chi la porta qui |
|---|---|---|
| `todo` | Card pronta, non iniziata | architect (create) |
| `analysis` | Studio in sola lettura, opzioni | architect / data eng con claim `tipo: analisi` |
| `dev` | Sviluppo in corso sul branch | data eng (dopo il claim); architect dopo request-changes; automatico dopo UAT ko |
| `blocked` | In attesa di decisione o sblocco (**motivo obbligatorio** in `nota`) | chiunque sia bloccato |
| `test` | PR aperta, CI verde, in review | data eng (`task_report` con `sposta_in: test`) |
| `uat` | Mergiata e deployata su dev, collaudo utente | architect (dopo merge + `deploy-dev` verde) |
| `ready-to-deploy` | Collaudata OK | **solo utente** (UAT ok) |
| `online` | In prod | architect (dopo `deploy-prod` riuscito, lanciato/approvato dall'utente) |
| `paused`, `archived` | Sospesa / non più attiva | architect |

## Regole

- **Prima di tutto `project_digest`** (l'architect con `mark_read: true`). Usa `project_get` solo se serve il dettaglio completo.
- **Optimistic lock:** passa sempre `revisione` (l'ultima letta) a `project_task_move`. Se il server la rifiuta, rileggi e ripeti: non sovrascrivere il lavoro altrui.
- **Claim:** nessuna modifica a file senza claim attivo sulla card. `sessione` = `<agente>-<YYYYMMDDHHmm>`, `file_toccati` = percorsi previsti. Mai `forza: true`. A fine lavoro sempre `azione: release`.
- **Identità `agente`:** `dp-architect`, `dp-data-eng-1`, `dp-data-eng-2`… Sul server tutti gli agenti appaiono come l'utente: l'unico modo per distinguerli è questo campo, quindi va sempre valorizzato.
- **Card ben fatte:** titolo breve all'imperativo; `obiettivo` = risultato; `problema` = perché serve; `proposta` = come, più **criteri di accettazione** numerati; `categoria` tra `infra`, `ingestion`, `transform`, `ci-cd`, `governance`, `docs`; priorità P0 (bloccante) … P3 (nice to have).
- **Decisioni:** se serve una scelta dell'utente, `opzioni` nel formato `[{"lettera":"A","testo":"…"},{"lettera":"B","testo":"…"}]` (anche C se ha senso) e card in `blocked` con nota "In attesa decisione utente: …". L'utente decide dalla UI; poi riparti dalla decisione registrata (`decisione_utente`).
- **Link di prova:** formato `[{"etichetta":"…","url":"…","verifica":"cosa fare","atteso":"cosa si deve vedere"}]`. Per l'UAT servono link che l'utente può aprire: PR, run di GitHub Actions, console BigQuery, e una query di verifica con il risultato atteso.
- **Rapporto (`rapporto_md`):** sezioni `## Cosa`, `## Scelte`, `## Come verificare`, `## Rischi aperti`. Breve e concreto.

## Tool vietati agli agenti

`project_task_decision`, `project_task_uat`, `project_undo`, `project_share`, `project_update`, `project_create`. Decisioni, collaudi, undo, condivisione e metadati del progetto sono dell'utente: sono bloccati dall'hook `.claude/hooks/guard.sh` (il server da solo non lo impedisce, vedi card TST-005 del progetto `test-claude`).

## Rilascio in prod

`main` può contenere card in `uat` non ancora collaudate: `deploy-prod` rilascia tutto `main`. L'architect propone il rilascio all'utente solo quando tutte le card mergiate dopo l'ultimo rilascio sono in `ready-to-deploy`.
