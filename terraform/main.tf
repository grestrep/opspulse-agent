locals {
  required_apis = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "cloudtrace.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "secretmanager.googleapis.com",
  ])

  agent_sa_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

# 1. Enable required Google Cloud APIs for Vertex AI Agent Runtime, Observability, and Secrets.
resource "google_project_service" "enabled_apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# 2. Dedicated least-privilege runtime service account (never uses overly broad Editor/Owner roles).
resource "google_service_account" "opspulse_agent_sa" {
  account_id   = "opspulse-agent-${var.environment}"
  display_name = "OpsPulse ADK Agent Runtime (${var.environment})"
  description  = "Least-privilege identity for OpsPulse Vertex AI Agent Engine deployment."
  depends_on   = [google_project_service.enabled_apis]
}

resource "google_project_iam_member" "agent_sa_bindings" {
  for_each = local.agent_sa_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.opspulse_agent_sa.email}"
}

# 3. Secret Manager container for runtime webhook credentials (zero hardcoded secret values in IaC).
resource "google_secret_manager_secret" "pager_webhook_token" {
  secret_id = var.pager_secret_name
  project   = var.project_id

  replication {
    auto {}
  }

  labels = {
    app         = "opspulse"
    environment = var.environment
  }

  depends_on = [google_project_service.enabled_apis]
}

# Grant secretAccessor ONLY on the specific secret resource (principle of least privilege).
resource "google_secret_manager_secret_iam_member" "agent_secret_accessor" {
  project   = var.project_id
  secret_id = google_secret_manager_secret.pager_webhook_token.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.opspulse_agent_sa.email}"
}

# 4. Artifact Registry repository for containerized agent builds & CI/CD releases.
resource "google_artifact_registry_repository" "opspulse_repo" {
  location      = var.region
  repository_id = "opspulse-${var.environment}"
  description   = "Container artifacts for OpsPulse ADK agent."
  format        = "DOCKER"
  depends_on    = [google_project_service.enabled_apis]
}

# 5. GCS staging bucket with uniform bucket-level access and public access prevention.
resource "google_storage_bucket" "agent_staging" {
  name                        = "${var.project_id}-opspulse-staging-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  versioning {
    enabled = true
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_storage_bucket_iam_member" "agent_staging_access" {
  bucket = google_storage_bucket.agent_staging.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.opspulse_agent_sa.email}"
}
