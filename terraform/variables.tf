variable "project_id" {
  description = "Target Google Cloud project ID where OpsPulse infrastructure is provisioned."
  type        = string
}

variable "region" {
  description = "Primary Google Cloud region for Artifact Registry and Vertex AI Agent Runtime."
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Deployment environment label (dev, staging, prod)."
  type        = string
  default     = "dev"
}

variable "pager_secret_name" {
  description = "Secret Manager secret ID storing the pager webhook token (value populated out-of-band)."
  type        = string
  default     = "opspulse-pager-webhook-token"
}
