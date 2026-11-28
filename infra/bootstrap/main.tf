# Base resources of the AGI1 data platform inside the SHARED project d-one-deploy-mark1.
# The project also hosts unrelated workloads: everything here is prefixed "agi1" and the
# platform identities get permissions on their own resources only, never project-wide reads.
# Applied manually by the user with owner credentials (docs/SETUP.md, step 5), once for dev+prod.

terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  envs = toset(["dev", "prod"])
  apis = [
    "bigquery.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "serviceusage.googleapis.com",
    "storage.googleapis.com",
    "sts.googleapis.com",
  ]
  labels = { app = "agi1-dp", managed_by = "terraform", scope = "bootstrap" }
  pool   = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}"
}

# Already enabled APIs are a no-op; never disabled on destroy (other workloads use them)
resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}

# --- Buckets: Terraform state and landing zone, one per environment
resource "google_storage_bucket" "tfstate" {
  for_each                    = local.envs
  name                        = "${var.project_id}-agi1-tfstate-${each.key}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  versioning {
    enabled = true
  }
  labels     = merge(local.labels, { env = each.key })
  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket" "landing" {
  for_each                    = local.envs
  name                        = "${var.project_id}-agi1-landing-${each.key}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = merge(local.labels, { env = each.key })
  depends_on                  = [google_project_service.apis]
}

# --- Workload Identity Federation: only this exact GitHub repository can authenticate
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "agi1-github"
  display_name              = "AGI1 GitHub Actions"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "agi1-data-platform"
  display_name                       = "agi1-data-platform"
  attribute_mapping = {
    "google.subject"         = "assertion.sub"
    "attribute.repository"   = "assertion.repository"
    "attribute.ref"          = "assertion.ref"
    "attribute.environment"  = "assertion.environment"
    "attribute.event_name"   = "assertion.event_name"
    "attribute.workflow_ref" = "assertion.job_workflow_ref"
  }
  # repository_id survives renames and cannot be reused by a new repo with the same name
  attribute_condition = "assertion.repository_id == \"${var.github_repository_id}\" && assertion.repository == \"${var.github_repository}\""
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# --- Identities
resource "google_service_account" "plan" {
  for_each     = local.envs
  account_id   = "agi1-tf-plan-${each.key}"
  display_name = "AGI1 Terraform plan (read-only) - ${each.key}"
}

resource "google_service_account" "apply" {
  for_each     = local.envs
  account_id   = "agi1-tf-apply-${each.key}"
  display_name = "AGI1 Terraform apply - ${each.key}"
}

# --- Project-level roles: only what cannot be scoped to a resource
# jobUser: run (and dry-run) queries; no access to any dataset by itself
resource "google_project_iam_member" "plan_job_user" {
  for_each = local.envs
  project  = var.project_id
  role     = "roles/bigquery.jobUser"
  member   = "serviceAccount:${google_service_account.plan[each.key].email}"
}

# bigquery.user: create datasets (the creator becomes their owner) and run jobs;
# it does NOT grant access to existing datasets such as bench_*
resource "google_project_iam_member" "apply_bq_user" {
  for_each = local.envs
  project  = var.project_id
  role     = "roles/bigquery.user"
  member   = "serviceAccount:${google_service_account.apply[each.key].email}"
}

# --- Bucket-level roles
resource "google_storage_bucket_iam_member" "plan_state" {
  for_each = local.envs
  bucket   = google_storage_bucket.tfstate[each.key].name
  role     = "roles/storage.objectAdmin" # plan writes the state lock
  member   = "serviceAccount:${google_service_account.plan[each.key].email}"
}

resource "google_storage_bucket_iam_member" "apply_state" {
  for_each = local.envs
  bucket   = google_storage_bucket.tfstate[each.key].name
  role     = "roles/storage.objectAdmin"
  member   = "serviceAccount:${google_service_account.apply[each.key].email}"
}

resource "google_storage_bucket_iam_member" "apply_landing" {
  for_each = local.envs
  bucket   = google_storage_bucket.landing[each.key].name
  role     = "roles/storage.objectAdmin"
  member   = "serviceAccount:${google_service_account.apply[each.key].email}"
}

resource "google_storage_bucket_iam_member" "plan_landing_dev" {
  bucket = google_storage_bucket.landing["dev"].name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.plan["dev"].email}"
}

# --- Who can act as the identities
# Any workflow of the repository (PR plans, prod plan) can use the plan identities
resource "google_service_account_iam_member" "plan_wif" {
  for_each           = local.envs
  service_account_id = google_service_account.plan[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "${local.pool}/attribute.repository/${var.github_repository}"
}

# Only jobs running in the GitHub environment "<env>" (restricted to main) can apply
resource "google_service_account_iam_member" "apply_wif" {
  for_each           = local.envs
  service_account_id = google_service_account.apply[each.key].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "${local.pool}/attribute.environment/${each.key}"
}

# Local agent sessions impersonate the dev plan identity only
resource "google_service_account_iam_member" "plan_dev_operator" {
  for_each           = toset(var.operators)
  service_account_id = google_service_account.plan["dev"].name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = each.value
}
