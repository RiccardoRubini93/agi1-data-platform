# ADR 0003 — L'architect esegue Terraform sul bootstrap

- **Stato:** proposta (diventa accettata al merge; si attiva dopo i prerequisiti sotto)
- **Data:** 2026-11-29
- **Decisa da:** RiccardoRubini93 (DP-016, opzione B)
- **Card:** DP-016. Modifica ADR 0001, punti 4 e 6.

## Contesto

`infra/bootstrap/` crea quello che la CI non può creare da sola: API, service account, Workload Identity Federation, IAM a livello di progetto, bucket, secret e repository di Artifact Registry. Finora lo applicava solo l'utente, a mano e con le credenziali owner (ADR 0001). L'architect scriveva il codice e uno script (es. DP-009), e l'utente lo eseguiva.

L'utente vuole che anche l'architect possa lanciare Terraform sul bootstrap. Le opzioni (DP-016) erano:

- **A.** Solo plan, con un SA in sola lettura sul progetto.
- **B.** Plan e apply, con un SA amministratore.
- **C.** Nessun cambiamento.

## Decisione

**B.** L'architect fa plan e apply del bootstrap impersonando `agi1-bootstrap-admin`, **solo** tramite `scripts/tf-bootstrap`.

1. **Identità.** `agi1-bootstrap-admin` ha i ruoli di progetto che servono a gestire ciò che il bootstrap contiene:
   - `projectIamAdmin`, `iam.serviceAccountAdmin` e `iam.workloadIdentityPoolAdmin`;
   - `serviceusage.serviceUsageAdmin`, `storage.admin`, `secretmanager.admin` e `artifactregistry.admin`;
   - `browser`.

   Può impersonarlo solo il login degli operatori (`var.operators`). Lo crea l'apply dell'utente, non l'architect.
2. **Unico punto d'ingresso.** `scripts/tf-bootstrap` imposta lui stesso l'impersonazione e accetta solo `plan` e `apply <sha256>`. L'hook:
   - consente il wrapper solo come comando singolo, con `AGI1_ROLE=architect`, fuori dai subagent e dai worktree degli agenti;
   - blocca ogni altro uso di `agi1-bootstrap-admin` e `--impersonate-service-account`;
   - blocca `terraform -chdir=infra/bootstrap` diretto.
3. **Il plan.**
   - Rifiuta se `infra/bootstrap` differisce da `origin/main` o se ci sono `.tf` non tracciati. Il codice applicato è sempre quello revisionato e mergiato.
   - Rifiuta il plan, non si limita ad avvisare, se trova eliminazioni o sostituzioni, IAM authoritative (`_binding`/`_policy`), grant di `roles/owner`/`roles/editor`, grant pubblici o risorse create senza `agi1` nel nome.
   - Stampa il riepilogo, con i ruoli concessi, e l'hash del planfile.
4. **L'apply.**
   - Applica solo il planfile con quell'hash, se ha meno di 30 minuti e se `origin/main` non è cambiato.
   - Rigenera il JSON dal planfile e ripete i controlli.
   - Fa il backup dello state in `~/agi1-backups/` prima di applicare.
   - In Claude Code `scripts/tf-bootstrap apply` è una regola `ask`: ogni apply chiede l'approvazione esplicita dell'utente.
5. **Il flusso** resta PR → review dell'utente → merge, poi plan → approvazione → apply. L'architect non applica mai codice che l'utente non ha mergiato.

## Prerequisiti per l'attivazione

1. Il ruleset su `main` è applicato (DP-002, passo 7). Senza, il controllo "solo codice mergiato" non vale nulla.
2. La sessione architect parte con `AGI1_ROLE=architect` (DP-007, opzione C), per esempio con `AGI1_ROLE=architect claude --agent architect`.
3. L'utente applica `bootstrap_admin.tf`, `scripts/tf-bootstrap` e le modifiche a `guard.sh` e `settings.json` (patch in DP-016).
4. È mergiata la PR di DP-009 (`owm_function.tf`) e il checkout principale è aggiornato. Altrimenti il primo plan rifiuta, ed è giusto così.

## Conseguenze

- **L'architect è di fatto owner del progetto condiviso.** `projectIamAdmin` permette di concedere qualsiasi ruolo, anche a se stesso, e quindi di toccare gli altri servizi di `d-one-deploy-mark1`. I controlli del wrapper limitano cosa viene applicato **attraverso il wrapper**, non cosa l'identità potrebbe fare.
- **Il limite noto di ADR 0001 diventa più grave.** Le sessioni girano sul Mac dell'utente e l'hook è un filtro euristico, aggirabile. Prima un aggiramento portava alle credenziali owner dell'utente; ora porta anche a un'identità owner-equivalente impersonabile con lo stesso login. La mitigazione reale resta un utente macOS separato, o un container, senza le credenziali personali. Va fatto prima di usare il team su qualcosa che non sia sperimentale.
- **"Il cloud si modifica solo da GitHub Actions" (CLAUDE.md, regola 4) ha un'eccezione:** il bootstrap, dalla sessione architect, tramite il wrapper e con approvazione per ogni apply.
- **State.** Lo state del bootstrap resta un file locale nel checkout dell'utente, senza lock. Utente e architect non devono applicare in parallelo. Una card successiva può spostarlo su un backend GCS con lock.
- **Revoca.** Per tornare all'opzione C basta togliere il grant `serviceAccountTokenCreator` su `agi1-bootstrap-admin` (o eliminare il SA) e la regola `tf-bootstrap` dall'hook.
