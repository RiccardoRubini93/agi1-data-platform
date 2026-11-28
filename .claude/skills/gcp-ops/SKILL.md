---
name: gcp-ops
description: Come gli agenti AGI1 usano GCP e BigQuery nel progetto condiviso d-one-deploy-mark1 - prefissi agi1, ambienti dev/prod, identità impersonata in sola lettura, terraform plan, comandi gcloud/bq ammessi, controllo dei costi. Da usare prima di qualsiasi comando gcloud, bq o terraform.
---

# Operazioni GCP

## Il progetto è condiviso

Tutta la piattaforma vive nel progetto **`d-one-deploy-mark1`**, che ospita anche altri servizi (Cloud Run, service account, dataset `bench_*`, bucket non `agi1`). Regola assoluta: **tocchi, leggi e nomini solo risorse della piattaforma.**

| Risorsa | Convenzione | Esempio |
|---|---|---|
| Dataset BigQuery | `agi1_<env>_<nome>` | `agi1_dev_raw` |
| Bucket | `d-one-deploy-mark1-agi1-<scopo>-<env>` (creati dal bootstrap) | `d-one-deploy-mark1-agi1-landing-dev` |
| Service account | `agi1-<nome>-<env>` | `agi1-tf-apply-dev` |
| Label obbligatorie | `app = "agi1-dp"`, `env`, `managed_by = "terraform"`, `card = "dp-nnn"` | |

Se una card richiede di leggere o modificare una risorsa senza prefisso `agi1`, fermati: è una decisione dell'utente.

## Ambienti e identità

| Ambiente | Dataset | Chi scrive | Come |
|---|---|---|---|
| dev | `agi1_dev_*` | CI, `agi1-tf-apply-dev` | merge su `main` → workflow `deploy-dev` |
| prod | `agi1_prod_*` | CI, `agi1-tf-apply-prod` | workflow `deploy-prod`, approvato dall'utente |

In locale lavori come **`agi1-tf-plan-dev` impersonato** (variabili impostate dalla sessione). Può: eseguire query e dry-run, leggere i dataset `agi1_dev_*` che il modulo gli ha condiviso, leggere il bucket landing di dev, scrivere i lock dello state di dev. **Non** ha permessi sul resto del progetto: `gcloud … list` sul progetto e `bq ls` falliranno con permission denied, ed è normale. Usa `bq show <dataset>` sui dataset `agi1_dev_*`. Non provare a cambiare identità: l'hook lo blocca.

## Terraform

- Codice in `infra/modules/platform` (e sotto-moduli), richiamato da `infra/envs/dev` e `infra/envs/prod`.
- Comandi in locale:
  ```
  terraform -chdir=infra/envs/dev init -backend-config="bucket=${CLOUDSDK_CORE_PROJECT}-agi1-tfstate-dev"
  terraform fmt -recursive infra
  terraform -chdir=infra/envs/dev validate
  terraform -chdir=infra/envs/dev plan
  ```
  (`project_id` arriva da `TF_VAR_project_id`.)
- Vietati (bloccati): `apply`, `destroy`, `import`, `state`, `taint`, `force-unlock`. Se il plan mostra **distruzioni o sostituzioni**, scrivilo in grassetto nel rapporto e nella PR.
- `agi1-tf-apply-<env>` ha solo `bigquery.user` sul progetto (crea dataset e ne diventa owner) e `objectAdmin` sui bucket `agi1` del suo ambiente. Quindi:
  - niente risorse a livello di progetto (IAM di progetto, API, bucket nuovi, Cloud Run…): se servono, vanno in `infra/bootstrap/` e le applica l'utente. Segnalalo nel rapporto;
  - ogni dataset creato deve concedere la lettura al service account di plan con `google_bigquery_dataset_iam_member` (non authoritative) usando `var.plan_sa_email` e `var.plan_sa_dataset_role`;
  - **mai** blocchi `access` authoritative né `google_bigquery_dataset_iam_policy`/`_binding`: toglierebbero l'ownership a `tf-apply`.

## BigQuery

- Prima di ogni query: `bq query --use_legacy_sql=false --dry_run '…'` per vedere i byte scansionati, poi la query vera con `--maximum_bytes_billed=1000000000` (1 GB). Il budget del progetto è condiviso con altri servizi: i costi della piattaforma devono restare minimi.
- Niente `SELECT *` su tabelle grandi; filtra su colonne di partizione. Le tabelle nuove sono partizionate e, se superano qualche GB, clusterizzate.
- Comandi di scrittura (`bq mk`, `bq rm`, `bq load`, `bq cp`, `bq update`, `bq insert`) bloccati: dataset, tabelle e caricamenti passano da Terraform o dalle pipeline in CI.

## Comandi ammessi in lettura

`bq show agi1_dev_…`, `bq head -n 10 agi1_dev_….tabella`, `bq query --dry_run`, `gcloud storage ls gs://d-one-deploy-mark1-agi1-landing-dev`. Eliminazioni, modifiche IAM e copie su storage sono bloccate.
