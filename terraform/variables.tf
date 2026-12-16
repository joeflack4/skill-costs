variable "project_id" {
  description = "The Google Cloud project to use. It must have billing turned on."
  type        = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "create_deployer" {
  description = "Create the accounts and GitHub trust for deploys. Turn off if the project already has them."
  type        = bool
  default     = true
}

variable "github_repository_id" {
  description = "Numeric ID of your copy of this repo. Only needed when create_deployer is true."
  type        = string
  default     = ""
}

variable "deployer_service_account" {
  description = "Email of an existing deploy account. Only needed when create_deployer is false."
  type        = string
  default     = ""
}

variable "builder_service_account" {
  description = "Email of an existing build account. Only needed when create_deployer is false."
  type        = string
  default     = ""
}

variable "workload_identity_provider" {
  description = "Existing provider, projects/NUMBER/locations/global/workloadIdentityPools/POOL/providers/NAME. Only needed when create_deployer is false."
  type        = string
  default     = ""
}
