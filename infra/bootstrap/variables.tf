variable "project_id" {
  description = "Shared GCP project hosting the platform"
  type        = string
  default     = "d-one-deploy-mark1"
}

variable "region" {
  type    = string
  default = "europe-west3"
}

variable "github_repository" {
  type    = string
  default = "RiccardoRubini93/agi1-data-platform"
}

variable "github_repository_id" {
  description = "Numeric id of the repository: gh api repos/RiccardoRubini93/agi1-data-platform --jq .id"
  type        = string
}

variable "operators" {
  description = "Identities allowed to impersonate agi1-tf-plan-dev locally (the base login of the agents' sessions)"
  type        = list(string)
  default     = ["user:riru93@gmail.com"]
}
