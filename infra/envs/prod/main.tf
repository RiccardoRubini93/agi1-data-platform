terraform {
  required_version = ">= 1.6"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
  # bucket passed at init: -backend-config="bucket=<project_id>-agi1-tfstate-prod"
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
  env                  = "prod"
  region               = "europe-west3"
  bigquery_location    = "EU"
  plan_sa_email        = "agi1-tf-plan-prod@${var.project_id}.iam.gserviceaccount.com"
  plan_sa_dataset_role = "roles/bigquery.metadataViewer"
}
