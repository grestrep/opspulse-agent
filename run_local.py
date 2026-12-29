"""Local CLI runner demonstrating ADK Runner, persistent DatabaseSessionService, and Memory."""

from __future__ import annotations

import asyncio
import uuid

from google.adk.runners import Runner
from google.genai import types

from opspulse.agent import app
from opspulse.memory import build_memory_service, build_session_service
from opspulse.observability import configure_observability


async def main() -> None:
    configure_observability()
    session_service = build_session_service()
    memory_service = build_memory_service()

    runner = Runner(
        app=app,
        session_service=session_service,
        memory_service=memory_service,
    )

    user_id = "local_operator"
    session_id = f"session-{uuid.uuid4().hex[:8]}"
    await session_service.create_session(
        app_name=app.name,
        user_id=user_id,
        session_id=session_id,
    )

    print(f"OpsPulse session started ({session_id}). Type 'exit' to quit.\n")
    while True:
        prompt = input("operator> ").strip()
        if not prompt or prompt.lower() in {"exit", "quit"}:
            break

        content = types.Content(role="user", parts=[types.Part(text=prompt)])
        async for event in runner.run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=content,
        ):
            if event.is_final_response() and event.content and event.content.parts:
                print("\nopspulse>", event.content.parts[0].text, "\n")


if __name__ == "__main__":
    asyncio.run(main())
