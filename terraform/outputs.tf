output "agent_service_account_email" {
  description = "Least-privilege service account email assigned to the OpsPulse agent."
  value       = google_service_account.opspulse_agent_sa.email
}

output "secret_manager_resource_id" {
  description = "Secret Manager resource ID for runtime credential injection."
  value       = google_secret_manager_secret.pager_webhook_token.id
}

output "artifact_registry_url" {
  description = "Docker repository URI for OpsPulse deployments."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.opspulse_repo.repository_id}"
}

output "staging_bucket_uri" {
  description = "GCS staging bucket URI used by ADK / agents-cli deployments."
  value       = "gs://${google_storage_bucket.agent_staging.name}"
}
