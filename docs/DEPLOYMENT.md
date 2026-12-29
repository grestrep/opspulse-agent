# OpsPulse — Production Deployment & AgentOps Guide

This guide covers deploying **OpsPulse** from a local prototype to a governed **Vertex AI Agent Runtime (Agent Engine)** environment using **Terraform** and **`google-agents-cli` / ADK CLI**.

## 1. Provision Least-Privilege GCP Infrastructure with Terraform

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your GCP project ID and region

terraform init
terraform plan -out=tfplan
terraform apply tfplan
```

Terraform provisions:
* Required APIs (`aiplatform.googleapis.com`, `secretmanager.googleapis.com`, `cloudtrace.googleapis.com`, `logging.googleapis.com`, `monitoring.googleapis.com`, `artifactregistry.googleapis.com`).
* A dedicated least-privilege service account (`opspulse-agent-<env>`) with zero broad `Editor` or `Owner` roles.
* A Secret Manager secret container (`opspulse-pager-webhook-token`) with `roles/secretmanager.secretAccessor` scoped strictly to that single secret.
* A uniform-access, public-access-prevented GCS staging bucket and Artifact Registry repository.

## 2. Populate Secret Manager Out-of-Band (Zero Hardcoded Keys)

```bash
printf '%s' "your-synthetic-webhook-token" | \
  gcloud secrets versions add opspulse-pager-webhook-token \
    --project="${GOOGLE_CLOUD_PROJECT}" \
    --data-file=-
```

## 3. Configure Standard Mode & Deploy via `agents-cli` / ADK

```bash
export GOOGLE_GENAI_USE_VERTEXAI=True
export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
export GOOGLE_CLOUD_LOCATION="us-central1"
export OPSPULSE_ENABLE_CLOUD_TRACE="true"

# Option A: Install/initialize Agent Platform skills & deploy via google-agents-cli
uvx google-agents-cli setup
agents-cli deploy \
  --project="${GOOGLE_CLOUD_PROJECT}" \
  --region="${GOOGLE_CLOUD_LOCATION}" \
  --agent-module="opspulse"

# Option B: Deploy directly with ADK CLI to Vertex AI Agent Engine
adk deploy agent_engine \
  --project="${GOOGLE_CLOUD_PROJECT}" \
  --region="${GOOGLE_CLOUD_LOCATION}" \
  --staging_bucket="gs://${GOOGLE_CLOUD_PROJECT}-opspulse-staging-dev" \
  opspulse
```

## 4. Run Golden Evaluation Gate Before Production Promotion

```bash
# Fast deterministic unit & security guardrail suite (offline)
pytest -v tests/test_opspulse_unit.py

# Live trajectory & response evaluation via ADK CLI
adk eval opspulse evals/golden_evalset.json --config_file_path=evals/test_config.json
```
