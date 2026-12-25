#!/usr/bin/env python3
"""Standalone MCP smoke test for coop_mcp.py.

Run with the VulnClaw virtualenv interpreter (it has the mcp library)::

    ~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/tests/test_mcp_smoke.py
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import coop_state as cs  # noqa: E402
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

VENV_PYTHON = Path.home() / ".local/venvs/vulnclaw/bin/python"
SERVER = HERE / "coop_mcp.py"


async def run(run_dir: Path, pointer: Path) -> None:
    params = StdioServerParameters(
        command=str(VENV_PYTHON),
        args=[str(SERVER)],
        env={
            "VULNCLAW_COOP_POINTER": str(pointer),
            "VULNCLAW_COOP_DIR": str(run_dir),
        },
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            expected = {
                "coop_mission",
                "coop_next_idea",
                "coop_update_idea",
                "coop_add_idea",
                "coop_record_finding",
                "coop_progress",
                "coop_feedback",
                "coop_tool_catalog",
                "coop_note",
                "coop_finish",
            }
            missing = expected - tools
            assert not missing, f"missing tools: {missing}"

            async def call(name: str, arguments: dict) -> dict:
                result = await session.call_tool(name, arguments)
                text = "\n".join(
                    getattr(item, "text", str(item)) for item in result.content
                )
                return json.loads(text)

            mission = await call("coop_mission", {})
            assert mission["mission"]["target"] == "http://127.0.0.1:18091/"

            claim = await call("coop_next_idea", {})
            assert claim["done"] is False
            idea_id = claim["idea"]["id"]

            updated = await call(
                "coop_update_idea",
                {
                    "idea_id": idea_id,
                    "status": "confirmed",
                    "result_summary": "smoke confirmed",
                    "evidence_paths": [str(run_dir / "evidence" / "smoke.txt")],
                },
            )
            assert updated["counts"]["confirmed"] == 1

            finding = await call(
                "coop_record_finding",
                {
                    "title": "smoke finding",
                    "severity": "high",
                    "vuln_type": "command_injection",
                    "evidence": "FLAG{smoke}",
                    "verified": True,
                    "endpoint": "http://127.0.0.1:18091/calc",
                    "reproduction_steps": ["GET /calc?num=1;cat /flag"],
                    "idea_id": idea_id,
                },
            )
            assert finding["finding"]["status"] == "verified"

            catalog = await call("coop_tool_catalog", {"query": "sql injection"})
            assert catalog["matches"][0]["id"] == "sqlmap"

            added = await call(
                "coop_add_idea",
                {
                    "title": "smoke follow-up",
                    "hypothesis": "child idea",
                    "approach": "test child",
                    "priority": 2,
                    "parent_id": idea_id,
                },
            )
            assert added["idea"]["created_by"] == "vulnclaw"

            progress = await call("coop_progress", {})
            assert progress["findings"]["verified"] == 1

            finished = await call("coop_finish", {"reason": "smoke done"})
            assert finished["finished"] is True
            assert (await call("coop_next_idea", {}))["done"] is True


def main() -> int:
    temp = Path(tempfile.mkdtemp(prefix="coop-mcp-smoke-"))
    try:
        run_dir = cs.ensure_run_dir(temp / "run")
        cs.write_mission(
            run_dir,
            {
                "run_id": "smoke",
                "target": "http://127.0.0.1:18091/",
                "goal": "smoke",
                "task": "smoke",
                "scope": "web",
                "success_criteria": ["smoke"],
                "stop_conditions": ["done"],
            },
        )
        cs.add_idea(
            run_dir,
            title="smoke idea",
            hypothesis="smoke hypothesis",
            approach="smoke approach",
            tool_hints=["fetch"],
            success_signals=["smoke"],
            priority=1,
            round_num=1,
        )
        pointer = temp / "pointer.json"
        cs.write_pointer(run_dir, run_id="smoke", pointer_path=pointer)
        asyncio.run(run(run_dir, pointer))
        print("MCP SMOKE OK")
        return 0
    finally:
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
