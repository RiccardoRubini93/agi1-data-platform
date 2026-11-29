terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
  # bucket passed at init: -backend-config="bucket=<project_id>-agi1-tfstate-dev"
  backend "gcs" {
    prefix = "platform"
  }
}

variable "project_id" {
  description = "Shared project (d-one-deploy-mark1); from CI variables or TF_VAR_project_id"
  type        = string
}

provider "google" {
  project = var.project_id
  region  = "europe-west3"
}

module "platform" {
  source               = "../../modules/platform"
  project_id           = var.project_id
  env                  = "dev"
  region               = "europe-west3"
  bigquery_location    = "EU"
  plan_sa_email        = "agi1-tf-plan-dev@${var.project_id}.iam.gserviceaccount.com"
  plan_sa_dataset_role = "roles/bigquery.dataViewer"
}

module "owm_function" {
  source             = "../../modules/owm_function"
  project_id         = var.project_id
  env                = "dev"
  region             = "europe-west3"
  source_dir         = "${path.module}/../../../pipelines/ingestion/openweathermap"
  source_bucket      = "${var.project_id}-agi1-fn-src-dev"
  landing_bucket     = "${var.project_id}-agi1-landing-dev"
  runtime_sa_email   = "agi1-owm-fn-dev@${var.project_id}.iam.gserviceaccount.com"
  scheduler_sa_email = "agi1-scheduler-dev@${var.project_id}.iam.gserviceaccount.com"
  build_sa_email     = "agi1-fn-build-dev@${var.project_id}.iam.gserviceaccount.com"
  docker_repository  = "projects/${var.project_id}/locations/europe-west3/repositories/agi1-fn-dev"
  # Hourly at minute 5 (Europe/Rome): one invocation per hour, so the daily
  # forecast (downloaded only at local hour 6) is fetched once.
  schedule = "5 * * * *"
}
