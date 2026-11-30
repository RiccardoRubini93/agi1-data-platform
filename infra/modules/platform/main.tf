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

# ---------------------------------------------------------------------------
# DP-013: BigQuery datasets (raw, staging, mart) and raw external tables.
# Raw tables are external tables over the landing bucket (ADR 0002): no load
# jobs, no copies. Staging and mart will only hold views (DP-014, DP-015).
#
# NOTE: external tables read the GCS files with the credentials of whoever runs
# the query, also when the query goes through a view in staging or mart.
# Anyone querying these tables (directly or via views) must therefore be able
# to read the landing bucket (storage.objects.get/list on local.landing_bucket),
# in addition to BigQuery access on the dataset. A new consumer (service
# account, dashboard) needs a grant on the bucket.
# ---------------------------------------------------------------------------

locals {
  dp013_labels = merge(local.labels, { card = "dp-013" })

  datasets = {
    raw     = "External tables over the landing bucket (OpenWeatherMap NDJSON). Weather data © OpenWeather (ODbL)."
    staging = "Cleaned and deduplicated views over raw. Weather data © OpenWeather (ODbL)."
    mart    = "Analytics views (dimensions and facts). Weather data © OpenWeather (ODbL)."
  }

  # endpoint folder in the landing bucket -> raw table name
  owm_external_tables = {
    current  = "owm_current_weather"
    forecast = "owm_forecast_3h"
  }

  # payload is the untouched OpenWeather response: JSON keeps it whole, so an
  # upstream format change loses nothing (ADR 0002, point 4).
  owm_raw_schema = jsonencode([
    { name = "city_id", type = "STRING", mode = "NULLABLE" },
    { name = "endpoint", type = "STRING", mode = "NULLABLE" },
    { name = "ingested_at", type = "TIMESTAMP", mode = "NULLABLE" },
    { name = "run_id", type = "STRING", mode = "NULLABLE" },
    { name = "payload", type = "JSON", mode = "NULLABLE" },
  ])
}

resource "google_bigquery_dataset" "layer" {
  for_each = local.datasets

  project     = var.project_id
  dataset_id  = "${local.dataset_prefix}_${each.key}"
  location    = var.bigquery_location
  description = each.value
  labels      = local.dp013_labels
}

# Non-authoritative: keeps the owner role of the apply service account.
resource "google_bigquery_dataset_iam_member" "plan_sa" {
  for_each = google_bigquery_dataset.layer

  project    = var.project_id
  dataset_id = each.value.dataset_id
  role       = var.plan_sa_dataset_role
  member     = "serviceAccount:${var.plan_sa_email}"
}

resource "google_bigquery_table" "owm_raw" {
  for_each = local.owm_external_tables

  project             = var.project_id
  dataset_id          = google_bigquery_dataset.layer["raw"].dataset_id
  table_id            = each.value
  description         = "OpenWeatherMap ${each.key} responses, external table over gs://${local.landing_bucket}/openweathermap/${each.key}/. Weather data © OpenWeather (ODbL)."
  labels              = local.dp013_labels
  deletion_protection = false

  external_data_configuration {
    source_format = "NEWLINE_DELIMITED_JSON"
    autodetect    = false
    # TheLook city rows carry extra fields (thelook_country, thelook_city, timezone) that raw does not expose.
    ignore_unknown_values = true
    source_uris           = ["gs://${local.landing_bucket}/openweathermap/${each.key}/*"]
    schema                = local.owm_raw_schema

    hive_partitioning_options {
      mode              = "CUSTOM"
      source_uri_prefix = "gs://${local.landing_bucket}/openweathermap/${each.key}/{dt:DATE}/{hour:INTEGER}"
    }
  }
}

# ---------------------------------------------------------------------------
# DP-014: staging views over the raw external tables (deduplicated).
# SQL lives in sql/*.sql and is rendered with templatefile().
# ---------------------------------------------------------------------------

locals {
  dp014_labels = merge(local.labels, { card = "dp-014" })

  # view name -> SQL file under sql/
  staging_views = {
    stg_owm__current_weather = {
      file        = "stg_owm__current_weather.sql"
      description = "OpenWeatherMap current weather, one row per (city_id, observed_at), latest ingestion wins. Filter on dt to prune partitions. Weather data © OpenWeather (ODbL)."
    }
    stg_owm__forecast_3h = {
      file        = "stg_owm__forecast_3h.sql"
      description = "OpenWeatherMap 3-hourly forecast, one row per (city_id, dt, forecast_for), latest ingestion wins. Filter on dt to prune partitions. Weather data © OpenWeather (ODbL)."
    }
  }
}

resource "google_bigquery_table" "staging_view" {
  for_each = local.staging_views

  project             = var.project_id
  dataset_id          = google_bigquery_dataset.layer["staging"].dataset_id
  table_id            = each.key
  description         = each.value.description
  labels              = local.dp014_labels
  deletion_protection = false

  view {
    use_legacy_sql = false
    query = templatefile("${path.module}/sql/${each.value.file}", {
      project_id  = var.project_id
      raw_dataset = google_bigquery_dataset.layer["raw"].dataset_id
    })
  }

  depends_on = [google_bigquery_table.owm_raw]
}

# ---------------------------------------------------------------------------
# DP-015: mart views for ad hoc queries (dimension and facts, ADR 0002).
# dim_city is generated from the ingestion cities.csv (single source of truth);
# the facts join it, so they are a separate resource that depends on it.
# Column descriptions are not set in "schema": on views the provider would
# need the full column list and types kept in sync with the SQL by hand.
# ---------------------------------------------------------------------------

locals {
  dp015_labels = merge(local.labels, { card = "dp-015" })

  cities = [
    for c in csvdecode(file("${path.module}/../../../pipelines/ingestion/openweathermap/cities.csv")) : {
      city_id = c.city_id
      name    = c.name
      country = c.country
      lat     = tonumber(c.lat)
      lon     = tonumber(c.lon)
    }
  ]

  mart_dim_views = {
    dim_city = {
      file        = "dim_city.sql"
      description = "Dimension of the monitored cities (city_id, name, country, lat, lon), generated from pipelines/ingestion/openweathermap/cities.csv. Weather data © OpenWeather (ODbL)."
    }
  }

  mart_fact_views = {
    fct_weather_daily = {
      file        = "fct_weather_daily.sql"
      description = "Last current-weather observation of each day per city (one row per city_id, dt), with city name. Filter on dt to prune partitions. Weather data © OpenWeather (ODbL)."
    }
    fct_forecast_latest = {
      file        = "fct_forecast_latest.sql"
      description = "3-hourly forecast slots of the most recent issue per city (issued_dt = latest dt), with city name. Weather data © OpenWeather (ODbL)."
    }
  }

  mart_sql_vars = {
    project_id      = var.project_id
    staging_dataset = google_bigquery_dataset.layer["staging"].dataset_id
    mart_dataset    = google_bigquery_dataset.layer["mart"].dataset_id
    cities          = local.cities
  }
}

resource "google_bigquery_table" "mart_dim_view" {
  for_each = local.mart_dim_views

  project             = var.project_id
  dataset_id          = google_bigquery_dataset.layer["mart"].dataset_id
  table_id            = each.key
  description         = each.value.description
  labels              = local.dp015_labels
  deletion_protection = false

  view {
    use_legacy_sql = false
    query          = templatefile("${path.module}/sql/${each.value.file}", local.mart_sql_vars)
  }
}

resource "google_bigquery_table" "mart_fact_view" {
  for_each = local.mart_fact_views

  project             = var.project_id
  dataset_id          = google_bigquery_dataset.layer["mart"].dataset_id
  table_id            = each.key
  description         = each.value.description
  labels              = local.dp015_labels
  deletion_protection = false

  view {
    use_legacy_sql = false
    query          = templatefile("${path.module}/sql/${each.value.file}", local.mart_sql_vars)
  }

  depends_on = [
    google_bigquery_table.mart_dim_view,
    google_bigquery_table.staging_view,
  ]
}

# ---------------------------------------------------------------------------
# DP-023: daily weather per TheLook city (local day in the city timezone).
# City keys, lat/lon and timezone come from thelook_cities.csv (seed, DP-020).
# ---------------------------------------------------------------------------

locals {
  dp023_labels = merge(local.labels, { card = "dp-023" })

  thelook_cities = [
    for c in csvdecode(file("${path.module}/../../../pipelines/ingestion/openweathermap/thelook_cities.csv")) : {
      city_id         = c.city_id
      thelook_country = c.thelook_country
      thelook_city    = c.thelook_city
      lat             = tonumber(c.lat)
      lon             = tonumber(c.lon)
      timezone        = c.timezone
    }
  ]
}

resource "google_bigquery_table" "mart_weather_daily_city_view" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.layer["mart"].dataset_id
  table_id            = "fct_weather_daily_city"
  description         = "Daily weather aggregates per TheLook city (one row per city_id, local_date in the city timezone; hourly observations deduplicated). Join key: thelook_country, thelook_city. Weather data © OpenWeather (ODbL)."
  labels              = local.dp023_labels
  deletion_protection = false

  view {
    use_legacy_sql = false
    query = templatefile("${path.module}/sql/fct_weather_daily_city.sql", {
      project_id      = var.project_id
      staging_dataset = google_bigquery_dataset.layer["staging"].dataset_id
      thelook_cities  = local.thelook_cities
    })
  }

  depends_on = [google_bigquery_table.staging_view]
}

# ---------------------------------------------------------------------------
# DP-025: weather history views in the mart for all monitored cities
# (10 Italian + TheLook): hourly observations, daily history, forecast history.
# local.weather_cities merges cities.csv and thelook_cities.csv; the Italian
# cities have no timezone column in the seed, so Europe/Rome is set here.
# Empty strings stand for "no TheLook key" (the SQL turns them into NULL).
# ---------------------------------------------------------------------------

locals {
  dp025_labels = merge(local.labels, { card = "dp-025" })

  weather_cities = concat(
    [
      for c in local.cities : {
        city_id         = c.city_id
        city_name       = c.name
        thelook_country = ""
        thelook_city    = ""
        lat             = c.lat
        lon             = c.lon
        timezone        = "Europe/Rome"
      }
    ],
    [
      for c in local.thelook_cities : {
        city_id         = c.city_id
        city_name       = c.thelook_city
        thelook_country = c.thelook_country
        thelook_city    = c.thelook_city
        lat             = c.lat
        lon             = c.lon
        timezone        = c.timezone
      }
    ]
  )

  mart_history_sql_vars = {
    project_id      = var.project_id
    staging_dataset = google_bigquery_dataset.layer["staging"].dataset_id
    mart_dataset    = google_bigquery_dataset.layer["mart"].dataset_id
    weather_cities  = local.weather_cities
  }

  mart_history_views = {
    fct_weather_hourly = {
      file        = "fct_weather_hourly.sql"
      description = "Hourly weather observations of all monitored cities (10 Italian + TheLook), one row per (city_id, local_date, local_hour) in the city timezone, latest ingestion wins, all staging measures. Filter on dt to prune partitions. Weather data © OpenWeather (ODbL)."
    }
    fct_forecast_history = {
      file        = "fct_forecast_history.sql"
      description = "All forecast slots ever ingested for all monitored cities, one row per (city_id, ingested_at, forecast_at), to compare forecast and observed. Filter on issued_dt to prune partitions. Weather data © OpenWeather (ODbL)."
    }
  }
}

resource "google_bigquery_table" "mart_history_view" {
  for_each = local.mart_history_views

  project             = var.project_id
  dataset_id          = google_bigquery_dataset.layer["mart"].dataset_id
  table_id            = each.key
  description         = each.value.description
  labels              = local.dp025_labels
  deletion_protection = false

  view {
    use_legacy_sql = false
    query          = templatefile("${path.module}/sql/${each.value.file}", local.mart_history_sql_vars)
  }

  depends_on = [google_bigquery_table.staging_view]
}

# Built on fct_weather_hourly, so it must be created after it.
resource "google_bigquery_table" "mart_weather_daily_history_view" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.layer["mart"].dataset_id
  table_id            = "fct_weather_daily_history"
  description         = "Daily weather aggregates of all monitored cities, one row per (city_id, local_date), same aggregates and is_complete_day as fct_weather_daily_city; thelook_country and thelook_city are NULL for the Italian cities. Weather data © OpenWeather (ODbL)."
  labels              = local.dp025_labels
  deletion_protection = false

  view {
    use_legacy_sql = false
    query          = templatefile("${path.module}/sql/fct_weather_daily_history.sql", local.mart_history_sql_vars)
  }

  depends_on = [google_bigquery_table.mart_history_view]
}
