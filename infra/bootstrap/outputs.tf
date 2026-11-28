output "project_id" {
  value = var.project_id
}

output "wif_provider" {
  value = google_iam_workload_identity_pool_provider.github.name
}

output "plan_sa" {
  value = { for env, sa in google_service_account.plan : env => sa.email }
}

output "apply_sa" {
  value = { for env, sa in google_service_account.apply : env => sa.email }
}

output "tfstate_bucket" {
  value = { for env, b in google_storage_bucket.tfstate : env => b.name }
}

output "landing_bucket" {
  value = { for env, b in google_storage_bucket.landing : env => b.name }
}
