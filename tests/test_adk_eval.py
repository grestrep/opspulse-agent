"""Live ADK AgentEvaluator integration test against evals/golden_evalset.json."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.mark.asyncio
@pytest.mark.skipif(
    not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_CLOUD_PROJECT")),
    reason="Requires GEMINI_API_KEY or GOOGLE_CLOUD_PROJECT to execute live ADK evaluation.",
)
async def test_opspulse_golden_evalset() -> None:
    """Run ADK AgentEvaluator against the golden dataset when model credentials are configured."""
    from google.adk.evaluation.agent_evaluator import AgentEvaluator

    eval_file = Path(__file__).resolve().parent.parent / "evals" / "golden_evalset.json"
    await AgentEvaluator.evaluate(
        agent_module="opspulse",
        eval_dataset_file_path_or_dir=str(eval_file),
    )
