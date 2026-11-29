locals {
  labels = {
    app        = "agi1-dp"
    env        = var.env
    managed_by = "terraform"
    card       = "dp-012"
  }
  function_name  = "agi1-owm-ingest-${var.env}"
  owm_key_secret = "agi1-owm-api-key-${var.env}"
}

# Only the files the function needs at runtime (no tests, README, CLI, caches).
data "archive_file" "source" {
  type        = "zip"
  output_path = "${path.module}/.build/${local.function_name}.zip"

  dynamic "source" {
    for_each = ["main.py", "client.py", "core.py", "cities.csv", "thelook_cities.csv", "requirements.txt"]
    content {
      filename = source.value
      content  = file("${var.source_dir}/${source.value}")
    }
  }
}

# Name carries the content hash: any code change creates a new object and
# makes the function redeploy.
resource "google_storage_bucket_object" "source" {
  name   = "${local.function_name}/${data.archive_file.source.output_md5}.zip"
  bucket = var.source_bucket
  source = data.archive_file.source.output_path
}

resource "google_cloudfunctions2_function" "owm" {
  name        = local.function_name
  project     = var.project_id
  location    = var.region
  description = "Daily OpenWeatherMap ingestion into the landing bucket. Weather data (c) OpenWeather (ODbL)."
  labels      = local.labels

  build_config {
    runtime           = "python312"
    entry_point       = "owm_ingest"
    service_account   = "projects/${var.project_id}/serviceAccounts/${var.build_sa_email}"
    docker_repository = var.docker_repository

    source {
      storage_source {
        bucket = google_storage_bucket_object.source.bucket
        object = google_storage_bucket_object.source.name
      }
    }
  }

  service_config {
    service_account_email = var.runtime_sa_email
    available_memory      = "256M"
    timeout_seconds       = var.timeout_seconds
    max_instance_count    = 1
    min_instance_count    = 0
    # Auth is mandatory (no public invoker); the Scheduler calls from outside
    # the VPC, so "internal" ingress would block it.
    ingress_settings = "ALLOW_ALL"

    environment_variables = {
      LANDING_BUCKET = var.landing_bucket
    }

    secret_environment_variables {
      key        = "OWM_API_KEY"
      project_id = var.project_id
      secret     = local.owm_key_secret
      version    = "latest"
    }
  }
}

# Only the scheduler SA may invoke the underlying Cloud Run service.
resource "google_cloud_run_v2_service_iam_member" "scheduler_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloudfunctions2_function.owm.service_config[0].service
  role     = "roles/run.invoker"
  member   = "serviceAccount:${var.scheduler_sa_email}"
}

resource "google_cloud_scheduler_job" "owm" {
  name        = local.function_name
  project     = var.project_id
  region      = var.region
  description = "Hourly trigger of ${local.function_name}"
  schedule    = var.schedule
  time_zone   = "Europe/Rome"

  # Must exceed the function timeout.
  # No retry_config block on purpose: Cloud Scheduler defaults to 0 retries,
  # which is what we want (a retry would rewrite the cities that already
  # succeeded). Declaring retry_count = 0 caused a perpetual diff (DP-017),
  # because the API omits the block when the value is the default.
  attempt_deadline = "${var.timeout_seconds + 30}s"

  http_target {
    http_method = "POST"
    uri         = google_cloudfunctions2_function.owm.service_config[0].uri

    oidc_token {
      service_account_email = var.scheduler_sa_email
      audience              = google_cloudfunctions2_function.owm.service_config[0].uri
    }
  }

  depends_on = [google_cloud_run_v2_service_iam_member.scheduler_invoker]
}

output "function_uri" {
  value = google_cloudfunctions2_function.owm.service_config[0].uri
}
