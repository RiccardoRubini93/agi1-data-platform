# Setup manuale (card DP-002)

Questi passi richiedono privilegi di owner su GitHub e GCP e alcuni costano denaro: li esegue l'utente, non gli agenti.
In una sessione Claude Code i comandi `gh`/`git commit`/`git push`/`git config` sono bloccati dall'hook: lanciali da un **terminale normale**, fuori da Claude Code (oppure in una sessione `AGI1_GUARD=off claude`).

## 0. Trust della cartella

Lancia una volta `claude` nella cartella del repo e accetta il dialogo di fiducia: senza, Claude Code ignora gli `allow` di `.claude/settings.json` e le sessioni headless degli agenti non possono usare la Kanban.

## 1. Commit iniziale e repo GitHub

```bash
cd ~/Devs/Agi1-DP-builder/mark1
git config core.hooksPath .githooks
git add -A
git commit -m "bootstrap: team agentico, guardrail, CI e bootstrap GCP"
gh repo create RiccardoRubini93/agi1-data-platform --public --source . --push \
  --description "Data platform di test su GCP + BigQuery sviluppata da un team di agenti"
gh repo edit RiccardoRubini93/agi1-data-platform --enable-issues=false --enable-wiki=false \
  --enable-projects=false --enable-squash-merge --enable-merge-commit=false \
  --enable-rebase-merge=false --delete-branch-on-merge
gh api repos/RiccardoRubini93/agi1-data-platform --jq .id   # → github_repository_id (passo 5)
```

## 2. Impostazioni di sicurezza del repo pubblico

```bash
R=repos/RiccardoRubini93/agi1-data-platform
# GITHUB_TOKEN in sola lettura, Actions non può creare/approvare PR
gh api -X PUT $R/actions/permissions/workflow -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false
# Solo i collaboratori possono commentare/aprire PR (scade dopo 6 mesi: rinnovare)
gh api -X PUT $R/interaction-limits -f limit=collaborators_only -f expiry=six_months
```

Da UI, *Settings → Actions → General*: **Fork pull request workflows from outside collaborators → Require approval for all external contributors**.

## 3. GitHub App (una per ruolo)

*Settings → Developer settings → GitHub Apps → New GitHub App*, due volte:

| Campo | architect | data-eng |
|---|---|---|
| Nome | `agi1-architect` | `agi1-data-eng` |
| Homepage URL | `https://github.com/RiccardoRubini93/agi1-data-platform` | idem |
| Webhook | disattivato | disattivato |
| Repository permissions | Contents: R/W · Pull requests: R/W · Checks: R · Actions: R · Commit statuses: R · Metadata: R | idem |
| Tutto il resto (Workflows, Administration, Secrets, Variables, Environments…) | **No access** | **No access** |
| Where can this app be installed | Only on this account | Only on this account |

Per ciascuna app:
1. *Generate a private key* → sposta il file in `~/.config/agi1/<ruolo>.pem` e `chmod 600`.
2. *Install App* → **Only select repositories** → `agi1-data-platform`. L'Installation ID è l'ultimo numero nell'URL della pagina di installazione.
3. Crea `~/.config/agi1/<ruolo>.env` (`chmod 600`), dove `<ruolo>` è `architect` o `data-eng`:

```bash
APP_ID=123456
INSTALLATION_ID=7890123
PRIVATE_KEY=$HOME/.config/agi1/architect.pem
BOT_LOGIN='agi1-architect[bot]'
BOT_USER_ID=$(curl -s 'https://api.github.com/users/agi1-architect%5Bbot%5D' | jq .id)
```

Prova: `scripts/gh-as architect gh repo view RiccardoRubini93/agi1-data-platform --json name`.

## 4. Progetto GCP condiviso

La piattaforma vive nel progetto esistente **`d-one-deploy-mark1`** (billing "Gemini computer Use", EUR), insieme ad altri servizi. Non si crea nessun progetto; il confine è dato da nomi e permessi:

- tutto ha prefisso `agi1` (dataset `agi1_<env>_*`, bucket `d-one-deploy-mark1-agi1-*`, service account `agi1-*`) e label `app=agi1-dp`;
- i service account della piattaforma non hanno ruoli di lettura sul progetto: vedono solo le proprie risorse;
- le risorse esistenti (Cloud Run, `ai-one-deployer`, `data-gateway-sa`, `bench_*`, `daitanone-terraform-state`) non vengono toccate.

**Costi.** Un budget sul progetto conterebbe anche gli altri servizi, quindi non dice quanto spende la piattaforma. Per seguirla: *Billing → Reports*, filtro label `app = agi1-dp` (vale per storage e per le query dei job con label). Il freno vero lato agenti è `--maximum_bytes_billed` (skill `gcp-ops`).

## 5. Bootstrap Terraform (state, landing, WIF, service account)

Un solo apply crea le risorse di dev e prod. Prima leggi il plan: deve contenere **solo** risorse `agi1`, abilitazioni di API e binding IAM per i service account `agi1-*`.

```bash
gcloud auth application-default login
cd infra/bootstrap
cp env.tfvars.example bootstrap.tfvars   # github_repository_id dal passo 1
terraform init
terraform plan  -var-file=bootstrap.tfvars
terraform apply -var-file=bootstrap.tfvars
terraform output
```

Lo state del bootstrap resta in locale (`infra/bootstrap/terraform.tfstate`, escluso da git): conservalo.

## 6. Variabili ed environments GitHub

Con gli output del passo 5:

```bash
R=RiccardoRubini93/agi1-data-platform
# Variabili di repo
gh variable set GCP_PROJECT_ID   -R $R -b d-one-deploy-mark1
gh variable set GCP_WIF_PROVIDER -R $R -b "$(terraform -chdir=infra/bootstrap output -raw wif_provider)"
gh variable set DEV_PLAN_SA      -R $R -b agi1-tf-plan-dev@d-one-deploy-mark1.iam.gserviceaccount.com
gh variable set PROD_PLAN_SA     -R $R -b agi1-tf-plan-prod@d-one-deploy-mark1.iam.gserviceaccount.com

# Environments: solo il branch main può deployare; prod richiede la tua approvazione
ME=$(gh api users/RiccardoRubini93 --jq .id)
gh api -X PUT repos/$R/environments/dev  --input - <<<'{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}'
gh api -X PUT repos/$R/environments/prod --input - <<<"{\"reviewers\":[{\"type\":\"User\",\"id\":$ME}],\"prevent_self_review\":false,\"deployment_branch_policy\":{\"protected_branches\":false,\"custom_branch_policies\":true}}"
for env in dev prod; do
  gh api -X POST repos/$R/environments/$env/deployment-branch-policies -f name=main -f type=branch
done
for env in dev prod; do
  gh variable set APPLY_SA -R $R -e $env -b agi1-tf-apply-$env@d-one-deploy-mark1.iam.gserviceaccount.com
done
```

## 7. Ruleset su `main`

Un ruleset al posto della branch protection classica: **nessuno**, nemmeno tu, può fare push diretto su `main`; tu (admin) puoi solo saltare i requisiti *dentro una PR*, così puoi mergiare le tue PR su `.github/`, `.claude/`, `infra/bootstrap/` (GitHub non permette di approvare le proprie PR). Conta perché le sessioni degli agenti girano sul tuo Mac, dove le tue credenziali `gh` esistono.

```bash
gh api -X POST repos/RiccardoRubini93/agi1-data-platform/rulesets --input - <<'EOF'
{
  "name": "main",
  "target": "branch",
  "enforcement": "active",
  "conditions": { "ref_name": { "include": ["~DEFAULT_BRANCH"], "exclude": [] } },
  "bypass_actors": [ { "actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request" } ],
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    { "type": "required_linear_history" },
    { "type": "pull_request", "parameters": {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": true,
        "require_code_owner_review": true,
        "require_last_push_approval": false,
        "required_review_thread_resolution": true } },
    { "type": "required_status_checks", "parameters": {
        "strict_required_status_checks_policy": false,
        "required_status_checks": [ { "context": "lint" }, { "context": "secrets-scan" }, { "context": "plan-dev" } ] } }
  ]
}
EOF
```

Dopo averlo creato, controlla in *Settings → Rules → Rulesets → main* che il bypass sia "Repository admin — For pull requests only" (`actor_id: 5` dovrebbe essere il ruolo admin, ma non è documentato esplicitamente).

`strict_required_status_checks_policy: false` è voluto: con `true`, ogni merge obbligherebbe le altre PR aperte ad aggiornarsi, e con `dismiss_stale_reviews_on_push` dovresti ri-approvarle tutte. Se preferisci la massima sicurezza a costo di più review, mettilo a `true`.

## 8. Identità GCP degli agenti in locale

```bash
cp .claude/settings.local.json.example .claude/settings.local.json
```

Le sessioni `claude` nel repo impersonano così `agi1-tf-plan-dev` (il bootstrap concede a `riru93@gmail.com` di farlo). Verifica dal terminale, con la stessa impersonazione:

```bash
export CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT=agi1-tf-plan-dev@d-one-deploy-mark1.iam.gserviceaccount.com
bq query --project_id=d-one-deploy-mark1 --use_legacy_sql=false --dry_run 'SELECT 1'   # deve funzionare
bq ls --project_id=d-one-deploy-mark1 bench_nhtsa                                       # deve dare permission denied
unset CLOUDSDK_AUTH_IMPERSONATE_SERVICE_ACCOUNT
```

**Limite:** l'impersonazione è solo una variabile d'ambiente sopra il tuo login, che è owner del progetto. Per togliere davvero le credenziali owner alle sessioni degli agenti (facoltativo, consigliato dato che il progetto è condiviso):

1. crea un account Google secondario solo per gli agenti e aggiungilo a `operators` in `infra/bootstrap/variables.tf` (riapplica il bootstrap). Non dargli nessun altro ruolo;
2. crea una config gcloud separata e fai il login con quell'account:
   ```bash
   export CLOUDSDK_CONFIG=$HOME/.config/agi1-gcloud
   gcloud auth login <account-agenti> && gcloud auth application-default login
   ```
3. aggiungi `"CLOUDSDK_CONFIG": "/Users/riccardorubini/.config/agi1-gcloud"` a `env` in `.claude/settings.local.json`.

Così le sessioni non vedono il tuo login: l'account secondario può solo impersonare `agi1-tf-plan-dev`.

## 9. Fatto

Riporta su DP-002 (dalla UI della Kanban) gli App ID e l'esito del bootstrap, poi avvia l'architect: `claude --agent architect`.
