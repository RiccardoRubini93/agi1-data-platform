# Data platform resources, shared by infra/envs/dev and infra/envs/prod.
# The GCP project is shared with unrelated workloads: every dataset is named
# "${local.dataset_prefix}_<name>" and carries local.labels plus a "card" label.
# Every dataset must grant var.plan_sa_dataset_role to var.plan_sa_email with
# google_bigquery_dataset_iam_member (never authoritative access blocks).

terraform {
  required_providers {
    google = {
      source = "hashicorp/google"
    }
  }
}

variable "project_id" {
  type = string
}

variable "env" {
  type = string
}

variable "region" {
  type = string
}

variable "bigquery_location" {
  type = string
}

variable "plan_sa_email" {
  description = "Read-only identity used by CI plans and by the agents"
  type        = string
}

variable "plan_sa_dataset_role" {
  description = "Role granted to plan_sa_email on each dataset (data read in dev, metadata only in prod)"
  type        = string
}

locals {
  dataset_prefix = "agi1_${var.env}"
  bucket_prefix  = "${var.project_id}-agi1"
  landing_bucket = "${local.bucket_prefix}-landing-${var.env}" # created by infra/bootstrap
  labels = {
    app        = "agi1-dp"
    env        = var.env
    managed_by = "terraform"
  }
}
