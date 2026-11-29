variable "project_id" {
  type = string
}

variable "env" {
  type = string
}

variable "region" {
  type = string
}

variable "source_dir" {
  description = "Directory with the function code (pipelines/ingestion/openweathermap)"
  type        = string
}

variable "source_bucket" {
  description = "Bucket (created by bootstrap) holding the zipped function sources"
  type        = string
}

variable "landing_bucket" {
  description = "Landing bucket the function writes to (LANDING_BUCKET)"
  type        = string
}

variable "runtime_sa_email" {
  type = string
}

variable "scheduler_sa_email" {
  type = string
}

variable "build_sa_email" {
  type = string
}

variable "docker_repository" {
  description = "Full Artifact Registry repository id: projects/<p>/locations/<r>/repositories/<name>"
  type        = string
}

variable "api_key_secret_id" {
  description = "Secret Manager secret id holding the OpenWeatherMap API key"
  type        = string
}

variable "schedule" {
  type    = string
  default = "0 6 * * *"
}

variable "timeout_seconds" {
  type    = number
  default = 300
}
