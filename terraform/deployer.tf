# Keyless deploys from GitHub Actions. Skipped (create_deployer = false) if the project already has this.
resource "google_service_account" "deployer" {
  count        = var.create_deployer ? 1 : 0
  account_id   = "skill-costs-deployer"
  display_name = "skill-costs deploys from GitHub"
  depends_on   = [google_project_service.api]
}

resource "google_service_account" "builder" {
  count        = var.create_deployer ? 1 : 0
  account_id   = "skill-costs-builder"
  display_name = "skill-costs container builds"
  depends_on   = [google_project_service.api]
}

resource "google_project_iam_member" "deployer" {
  for_each = var.create_deployer ? toset(["roles/run.admin", "roles/run.sourceDeveloper", "roles/serviceusage.serviceUsageConsumer"]) : toset([])
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.deployer[0].email}"
}

resource "google_project_iam_member" "builder" {
  count   = var.create_deployer ? 1 : 0
  project = var.project_id
  role    = "roles/run.builder"
  member  = "serviceAccount:${google_service_account.builder[0].email}"
}

resource "google_service_account_iam_member" "deployer_uses_builder" {
  count              = var.create_deployer ? 1 : 0
  service_account_id = google_service_account.builder[0].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer[0].email}"
}

resource "google_iam_workload_identity_pool" "github" {
  count                     = var.create_deployer ? 1 : 0
  workload_identity_pool_id = "skill-costs-github"
  display_name              = "skill-costs GitHub Actions"
  depends_on                = [google_project_service.api]
}

# Trusts one repository's main branch, by its numeric ID: unlike a name, an ID can't be taken over by someone else.
resource "google_iam_workload_identity_pool_provider" "github" {
  count                              = var.create_deployer ? 1 : 0
  workload_identity_pool_id          = google_iam_workload_identity_pool.github[0].workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  attribute_mapping = {
    "google.subject"          = "assertion.sub"
    "attribute.repository_id" = "assertion.repository_id"
  }
  attribute_condition = "assertion.repository_id == '${var.github_repository_id}' && assertion.ref == 'refs/heads/main' && assertion.event_name in ['push', 'workflow_dispatch']"
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
  lifecycle {
    precondition {
      condition     = can(regex("^[0-9]+$", var.github_repository_id))
      error_message = "Set github_repository_id. Find it with: gh api repos/YOU/skill-costs --jq .id"
    }
  }
}

resource "google_service_account_iam_member" "github_uses_deployer" {
  count              = var.create_deployer ? 1 : 0
  service_account_id = google_service_account.deployer[0].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github[0].name}/attribute.repository_id/${var.github_repository_id}"
}
