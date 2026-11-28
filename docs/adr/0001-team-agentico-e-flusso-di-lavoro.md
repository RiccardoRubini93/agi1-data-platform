# ADR 0001 — Team agentico e flusso di lavoro

- **Stato:** accettata
- **Data:** 2026-11-28
- **Decisa da:** RiccardoRubini93

## Contesto

Vogliamo sviluppare una data platform di test con un team di agenti Claude Code che lavora come un team reale: un architect che orchestra e uno o più data engineer che implementano. Gli agenti devono usare la Kanban AGI-ONE, GitHub (`gh`) e il cloud (CLI), con l'utente che mantiene il controllo su decisioni, review, collaudi e rilasci.

## Decisione

1. **Ruoli:** `architect` (Opus) e `data-engineer` (Sonnet, 1..n), definiti in `.claude/agents/`. L'utente è product owner e code owner.
2. **Coordinamento solo via Kanban** (progetto `agi1-data-platform`, prefisso `DP`). Catena tracciabile card `DP-NNN` → branch `feat/DP-NNN-…` → commit `DP-NNN:` → PR `[DP-NNN]`.
3. **Esecuzione:** prima modello A (sessione unica, l'architect lancia i data engineer come subagent in worktree), poi modello B (sessioni parallele in worktree, `scripts/start-agent.sh`).
4. **Cloud:** GCP + BigQuery nel progetto **condiviso** `d-one-deploy-mark1` (dev e prod nello stesso progetto, separati da prefissi `agi1_<env>_`, bucket e service account per ambiente). I service account della piattaforma hanno solo `bigquery.jobUser`/`bigquery.user` sul progetto e permessi sulle proprie risorse; nessuna lettura delle risorse non `agi1`. Infrastruttura solo via Terraform. Scritture sul cloud **solo da GitHub Actions** tramite Workload Identity Federation: merge su `main` → `deploy-dev`; `deploy-prod` manuale con approvazione dell'utente (environment `prod`). In locale gli agenti impersonano il service account `tf-plan` (sola lettura).
5. **GitHub:** repo pubblico (piano Free: serve per ruleset ed environments). Una GitHub App per ruolo (`agi1-architect`, `agi1-data-eng`) senza permessi su workflow, amministrazione e secret. `main` protetto da un ruleset; ogni PR richiede la review dell'utente (CODEOWNERS); l'architect fa review tecnica e merge.
6. **Guardrail locali:** hook `.claude/hooks/guard.sh` su Bash, Edit/Write e tool Kanban (blocca decisioni/UAT, comandi distruttivi, cambi di identità, modifiche ai guardrail).

## Conseguenze

- Gli agenti non possono deployare né approvare da soli: ogni modifica passa da PR, CI, review dell'utente, UAT.
- I guardrail lato server sono: ruleset su `main` (nessun push diretto, nemmeno dell'admin), environment `prod` con approvazione, app senza permessi su workflow/amministrazione/secret, service account in sola lettura.
- **Limite noto:** le sessioni degli agenti girano sul Mac dell'utente, dove esistono le sue credenziali (`gh` con scope `repo`/`workflow` su tutti i repo, `gcloud` owner). L'impersonazione di `tf-plan` è solo una variabile d'ambiente e l'hook è un filtro euristico, aggirabile (es. scrivere uno script su file ed eseguirlo). Per un isolamento reale servono un utente macOS separato (o un container/VM) senza le credenziali personali, con un proprio `CLOUDSDK_CONFIG` e senza accesso al keychain: da fare prima di usare il team su qualcosa di non sperimentale.
- La Kanban non distingue utente e agenti lato server (TST-005): il campo `agente` è l'unica traccia di chi ha fatto cosa, e decisioni/UAT sono riservate all'utente solo grazie all'hook.
- `main` può contenere card non ancora collaudate: il rilascio in prod va fatto a "treno", quando tutte le card mergiate sono in `ready-to-deploy`.
- Repo pubblico: nessun secret nel repo, gitleaks in CI, contenuti di autori esterni trattati come non fidati.
