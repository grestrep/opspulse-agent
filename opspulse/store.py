"""Synthetic telemetry, runbooks, and SQLite-backed incident store for Acme Cloud Retail."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Completely synthetic microservices catalog (fictional Acme Cloud Retail storefront).
SYNTHETIC_SERVICES: dict[str, dict[str, Any]] = {
    "checkout-api": {
        "current_version": "v2.14.0",
        "previous_stable_version": "v2.13.4",
        "blast_radius": "Tier-1 storefront checkout flow (regional us-central1 cluster)",
        "error_rate_pct": 18.4,
        "p99_latency_ms": 2840,
        "cpu_utilization_pct": 87.5,
        "active_alerts": [
            "High5xxErrorRate (>5% for 5m)",
            "P99LatencyBudgetBurn (>2000ms)",
        ],
        # Intentionally includes synthetic PII so active redaction is exercised & testable.
        "raw_error_logs": [
            "2026-12-29T17:10:01Z ERROR checkout-api v2.14.0 DB connection pool exhausted for user alice.tester@example.com from 198.51.100.42",
            "2026-12-29T17:10:03Z ERROR checkout-api v2.14.0 Deadlock waiting on shard_03 lock; auth header Bearer eyJhbGciOiJIUzI1NiJ9.synthetic_token_value",
            "2026-12-29T17:10:05Z ERROR checkout-api v2.14.0 Retry budget exceeded; callback phone 555-019-2834",
            "2026-12-29T17:10:07Z ERROR checkout-api v2.14.0 Connection timeout after 2500ms against inventory-svc",
            "2026-12-29T17:10:09Z ERROR checkout-api v2.14.0 Circuit breaker OPEN on pool checkout-db-primary",
            "2026-12-29T17:10:11Z ERROR checkout-api v2.14.0 Request aborted by upstream load balancer (503)",
            "2026-12-29T17:10:13Z ERROR checkout-api v2.14.0 Slow query regression introduced in PR #482 (missing composite index)",
            "2026-12-29T17:10:15Z ERROR checkout-api v2.14.0 Pod checkout-api-7f8b9 OOMKilled after memory spike",
        ],
    },
    "inventory-svc": {
        "current_version": "v1.9.2",
        "previous_stable_version": "v1.9.1",
        "blast_radius": "Tier-2 stock availability cache",
        "error_rate_pct": 0.4,
        "p99_latency_ms": 145,
        "cpu_utilization_pct": 38.2,
        "active_alerts": [],
        "raw_error_logs": [
            "2026-12-29T17:08:12Z WARN inventory-svc v1.9.2 Cache miss burst on SKU-9001; fell back to read replica",
        ],
    },
    "payment-gateway": {
        "current_version": "v3.4.1",
        "previous_stable_version": "v3.4.0",
        "blast_radius": "Tier-1 payment authorization proxy",
        "error_rate_pct": 6.2,
        "p99_latency_ms": 1920,
        "cpu_utilization_pct": 64.0,
        "active_alerts": ["UpstreamGatewayTimeouts (>5% for 3m)"],
        "raw_error_logs": [
            "2026-12-29T17:09:44Z ERROR payment-gateway v3.4.1 TLS handshake timeout to synthetic-processor.example.net (card 4111-1111-1111-1111)",
            "2026-12-29T17:09:48Z ERROR payment-gateway v3.4.1 Retry attempt 3 failed for customer bob.demo@example.org",
        ],
    },
    "notification-worker": {
        "current_version": "v1.3.0",
        "previous_stable_version": "v1.2.8",
        "blast_radius": "Tier-3 asynchronous order confirmation emails",
        "error_rate_pct": 0.1,
        "p99_latency_ms": 95,
        "cpu_utilization_pct": 21.0,
        "active_alerts": [],
        "raw_error_logs": [],
    },
}

SYNTHETIC_RUNBOOKS: list[dict[str, Any]] = [
    {
        "runbook_id": "RB-101",
        "title": "Checkout API 5xx Spike & DB Connection Pool Exhaustion",
        "service_name": "checkout-api",
        "symptoms": [
            "High5xxErrorRate",
            "DB connection pool exhausted",
            "P99LatencyBudgetBurn",
            "slow query regression",
        ],
        "recommended_steps": [
            "Confirm current_version vs previous_stable_version via fetch_service_telemetry.",
            "Verify whether downstream inventory-svc is healthy to rule out cascading failure.",
            "Create a SEV-1 critical incident record with scrubbed diagnostic findings.",
            "Request explicit Human-in-the-Loop approval before executing rollback to v2.13.4.",
        ],
        "requires_human_approval": True,
    },
    {
        "runbook_id": "RB-204",
        "title": "Payment Gateway Upstream Timeout Mitigation",
        "service_name": "payment-gateway",
        "symptoms": [
            "UpstreamGatewayTimeouts",
            "TLS handshake timeout",
            "retry attempt failed",
        ],
        "recommended_steps": [
            "Check payment-gateway telemetry and verify error_rate_pct threshold.",
            "Open a SEV-2 incident if error_rate_pct exceeds 5% for more than 3 minutes.",
            "Validate TLS trust bundle version; request human approval before rolling back to v3.4.0.",
        ],
        "requires_human_approval": True,
    },
    {
        "runbook_id": "RB-309",
        "title": "Inventory Cache Miss Burst Triage",
        "service_name": "inventory-svc",
        "symptoms": ["Cache miss burst", "read replica fallback"],
        "recommended_steps": [
            "Confirm error_rate_pct remains below 1% and latency under 250ms.",
            "Monitor cache warm-up for 10 minutes; no rollback required unless errors exceed 2%.",
        ],
        "requires_human_approval": False,
    },
]


class SyntheticOpsStore:
    """SQLite-backed store for synthetic incidents and rollback state."""

    def __init__(self, db_path: str | Path = "./data/opspulse_ops.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS incidents (
                    incident_id TEXT PRIMARY KEY,
                    service_name TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rollbacks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service_name TEXT NOT NULL,
                    from_version TEXT NOT NULL,
                    target_version TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    executed_at TEXT NOT NULL
                )
                """
            )

    def create_incident(self, service_name: str, severity: str, summary: str) -> dict[str, Any]:
        """Persist a synthetic incident ticket and return its record."""
        created_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM incidents").fetchone()
            next_num = 1001 + int(row["cnt"] if row else 0)
            incident_id = f"INC-{next_num}"
            conn.execute(
                "INSERT INTO incidents (incident_id, service_name, severity, summary, created_at) VALUES (?, ?, ?, ?, ?)",
                (incident_id, service_name, severity, summary, created_at),
            )
        return {
            "incident_id": incident_id,
            "service_name": service_name,
            "severity": severity,
            "summary": summary,
            "created_at": created_at,
        }

    def record_rollback(
        self,
        service_name: str,
        from_version: str,
        target_version: str,
        reason: str,
    ) -> dict[str, Any]:
        """Persist an approved rollback execution audit entry."""
        executed_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO rollbacks (service_name, from_version, target_version, reason, executed_at) VALUES (?, ?, ?, ?, ?)",
                (service_name, from_version, target_version, reason, executed_at),
            )
        return {
            "service_name": service_name,
            "from_version": from_version,
            "target_version": target_version,
            "reason": reason,
            "executed_at": executed_at,
        }

    def list_incidents(self) -> list[dict[str, Any]]:
        """List all persisted synthetic incidents."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM incidents ORDER BY created_at DESC").fetchall()
        return [dict(row) for row in rows]


_DEFAULT_STORE: SyntheticOpsStore | None = None


def get_ops_store(db_path: str | Path | None = None) -> SyntheticOpsStore:
    """Return a shared or custom SyntheticOpsStore instance."""
    global _DEFAULT_STORE
    if db_path is not None:
        return SyntheticOpsStore(db_path)
    if _DEFAULT_STORE is None:
        _DEFAULT_STORE = SyntheticOpsStore()
    return _DEFAULT_STORE
