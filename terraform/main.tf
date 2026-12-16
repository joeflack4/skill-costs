# The Google Cloud side of skill-costs. It never holds a secret's value: scripts/set_secrets.py adds those afterwards.
terraform {
  required_version = ">= 1.5"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

locals {
  secrets = toset(["skill-costs-database-url", "skill-costs-password-hash", "skill-costs-session-key"])
  apis = toset(concat(["secretmanager.googleapis.com"], var.create_deployer ? [
    "run.googleapis.com", "cloudbuild.googleapis.com", "artifactregistry.googleapis.com",
    "iam.googleapis.com", "iamcredentials.googleapis.com", "sts.googleapis.com",
  ] : []))
  deployer = var.create_deployer ? google_service_account.deployer[0].email : var.deployer_service_account
  builder  = var.create_deployer ? google_service_account.builder[0].email : var.builder_service_account
}

resource "google_project_service" "api" {
  for_each           = local.apis
  service            = each.value
  disable_on_destroy = false
}

# The dashboard's own account. It can read these three secrets and nothing else.
resource "google_service_account" "runtime" {
  account_id   = "skill-costs-runtime"
  display_name = "skill-costs dashboard"
  depends_on   = [google_project_service.api]
}

resource "google_secret_manager_secret" "app" {
  for_each  = local.secrets
  secret_id = each.value
  replication {
    auto {}
  }
  depends_on = [google_project_service.api]
}

resource "google_secret_manager_secret_iam_member" "runtime" {
  for_each  = google_secret_manager_secret.app
  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.runtime.email}"
}

resource "google_service_account_iam_member" "deployer_uses_runtime" {
  service_account_id = google_service_account.runtime.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${local.deployer}"
}
