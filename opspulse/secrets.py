"""Google Cloud Secret Manager integration with safe local-development fallback."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any

from opspulse.config import load_config

logger = logging.getLogger("opspulse.secrets")


def _build_secret_manager_client() -> Any:
    """Lazily instantiate the Google Cloud Secret Manager client."""
    from google.cloud import secretmanager  # type: ignore[import-untyped]

    return secretmanager.SecretManagerServiceClient()


@lru_cache(maxsize=32)
def get_secret(
    secret_name: str,
    *,
    version: str = "latest",
    env_fallback: str | None = None,
) -> str:
    """Retrieve a secret from Google Cloud Secret Manager at runtime.

    Never hardcodes credentials. When running on GCP (GOOGLE_CLOUD_PROJECT set
    and Secret Manager accessible), fetches the secret version via IAM-bound
    Secret Manager access (`roles/secretmanager.secretAccessor`). Falls back to
    a specified environment variable for offline unit tests and local demos.
    """
    cfg = load_config()
    if cfg.project_id and cfg.use_vertex_ai:
        resource_name = f"projects/{cfg.project_id}/secrets/{secret_name}/versions/{version}"
        try:
            client = _build_secret_manager_client()
            response = client.access_secret_version(request={"name": resource_name})
            return response.payload.data.decode("utf-8").strip()
        except Exception as exc:  # noqa: BLE001  # pragma: no cover - requires live GCP Secret Manager
            logger.warning(
                "Secret Manager lookup failed; falling back to environment variable.",
                extra={"event_type": "secret_fallback", "secret_name": secret_name, "error": str(exc)},
            )

    if env_fallback:
        value = os.getenv(env_fallback, "").strip()
        if value:
            return value

    # Synthetic sentinel for offline unit tests / dry-run local evaluation only.
    return "synthetic-local-dry-run-token"
