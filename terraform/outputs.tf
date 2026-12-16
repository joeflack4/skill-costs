# What scripts/deploy.sh and GitHub Actions need. None of these are passwords.
output "deploy_settings" {
  value = {
    GCP_PROJECT_ID   = var.project_id
    GCP_REGION       = var.region
    GCP_RUNTIME_SA   = google_service_account.runtime.email
    GCP_BUILDER_SA   = local.builder
    GCP_DEPLOYER_SA  = local.deployer
    GCP_WIF_PROVIDER = var.create_deployer ? google_iam_workload_identity_pool_provider.github[0].name : var.workload_identity_provider
  }
}
