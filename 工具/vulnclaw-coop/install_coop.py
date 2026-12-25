#!/usr/bin/env python3
"""Install or roll back the VulnClaw-side cooperative-executor adaptation.

What it changes (all with backups):
1. ``vulnclaw/agent/constraint_policy.py`` — registers the coop_* MCP tools as
   local meta tools so they are never blocked by action constraints.
2. ``vulnclaw/agent/solver.py`` — appends the active coop contract file to the
   solve system prompt (enabled by VULNCLAW_COOP_DIR or the pointer file).
3. ``~/.vulnclaw/config.yaml`` — adds the stdio MCP server ``coop``.
4. ``~/.vulnclaw/skills/coop-executor/SKILL.md`` — installs the executor skill.

Run with the VulnClaw virtualenv interpreter::

    ~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py
    ~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py --rollback
"""

from __future__ import annotations

import argparse
import json
import py_compile
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SKILL_SRC = HERE / "skill" / "coop-executor"
POINTER = ROOT / "vulnclaw-output" / ".coop_active.json"

COOP_TOOLS = [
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
]

COOP_CONTRACT_HELPER = '''def _coop_contract() -> str:
    """Return the cooperative executor contract when a coop run is active."""
    candidates: list[Path] = []
    run_dir = os.environ.get("VULNCLAW_COOP_DIR", "").strip()
    if run_dir:
        candidates.append(Path(run_dir) / "coop_contract.md")
    pointer = os.environ.get("VULNCLAW_COOP_POINTER", "").strip()
    if pointer:
        try:
            data = json.loads(Path(pointer).read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("run_dir"):
                candidates.append(Path(str(data["run_dir"])) / "coop_contract.md")
        except Exception:
            pass
    for path in candidates:
        try:
            if path.is_file():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    return "\\n\\n" + text
        except OSError:
            continue
    return ""


'''


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def backup_once(path: Path, tag: str = "coop") -> Path:
    """Back up path unless an identical backup already exists.

    After a pip upgrade the file content changes, so a fresh backup is created
    instead of silently reusing the previous version's backup.
    """
    content = path.read_bytes()
    existing = sorted(path.parent.glob(path.name + f".bak-{tag}-*"))
    for candidate in existing:
        try:
            if candidate.read_bytes() == content:
                return candidate
        except OSError:
            continue
    target = path.with_name(path.name + f".bak-{tag}-{stamp()}")
    shutil.copy2(path, target)
    return target


def patch_constraint_policy(path: Path) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8")
    if "coop_mission" in text:
        return False, "already patched"
    match = re.search(r"(LOCAL_META_TOOLS\s*=\s*\{)(.*?)(\n\})", text, re.DOTALL)
    if not match:
        raise RuntimeError("LOCAL_META_TOOLS block not found")
    block = match.group(2)
    if block and not block.endswith("\n"):
        block += "\n"
    additions = "".join(f'    "{tool}",\n' for tool in COOP_TOOLS)
    new_text = (
        text[: match.start(2)] + block + additions + text[match.end(2) :]
    )
    backup_once(path)
    path.write_text(new_text, encoding="utf-8")
    return True, "registered coop_* in LOCAL_META_TOOLS"


def patch_solver(path: Path) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8")
    changed = False
    notes: list[str] = []

    if "_coop_contract" not in text:
        if "import os\n" not in text:
            anchor = "import json\nimport re\n"
            if anchor not in text:
                raise RuntimeError("solver.py import anchor not found")
            text = text.replace(
                anchor, "import json\nimport os\nimport re\nfrom pathlib import Path\n", 1
            )
            notes.append("imports")
        elif "from pathlib import Path" not in text:
            text = text.replace("import os\n", "import os\nfrom pathlib import Path\n", 1)
            notes.append("pathlib import")

        anchor = "def _system_prompt(agent: AgentContext, state: AgentState) -> str:\n"
        if anchor not in text:
            raise RuntimeError("solver.py _system_prompt anchor not found")
        text = text.replace(anchor, COOP_CONTRACT_HELPER + anchor, 1)
        notes.append("helper")
        changed = True

    if 'f"{_coop_contract()}"' not in text:
        old = '        f"Goal: {state.goal}"\n        f"{constraints}"\n    )'
        new = '        f"Goal: {state.goal}"\n        f"{constraints}"\n        f"{_coop_contract()}"\n    )'
        if old not in text:
            raise RuntimeError("solver.py system prompt return anchor not found")
        text = text.replace(old, new, 1)
        notes.append("prompt")
        changed = True

    if changed:
        backup_once(path)
        path.write_text(text, encoding="utf-8")
        return True, "patched " + ", ".join(notes)
    return False, "already patched"


def patch_config(path: Path) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8")
    python_bin = Path(sys.executable)
    server_script = (HERE / "coop_mcp.py").resolve()
    command = json.dumps(str(python_bin), ensure_ascii=False)
    script = json.dumps(str(server_script), ensure_ascii=False)
    pointer = json.dumps(str(POINTER), ensure_ascii=False)
    if re.search(r"^    coop:\s*$", text, re.MULTILINE):
        # Self-heal stale interpreter / script / pointer paths (e.g. after a
        # workspace migration or an earlier install from another directory).
        updates: list[str] = []
        for pattern, replacement, label in (
            (r"(^    coop:\n(?:.*\n)*?        command: )([^\n]+)\n", command, "command"),
            (r"(^    coop:\n(?:.*\n)*?          - )([^\n]+)\n", script, "args"),
            (
                r"(^    coop:\n(?:.*\n)*?          VULNCLAW_COOP_POINTER: )([^\n]+)\n",
                pointer,
                "pointer",
            ),
        ):
            match = re.search(pattern, text, re.MULTILINE)
            if match and match.group(2).strip() != replacement:
                text = text[: match.start(2)] + replacement + text[match.end(2) :]
                updates.append(label)
        if updates:
            backup_once(path)
            path.write_text(text, encoding="utf-8")
            return True, "updated coop MCP " + "/".join(updates)
        return False, "coop server already configured"
    anchor = "mcp:\n  servers:\n"
    if anchor not in text:
        raise RuntimeError("config.yaml mcp.servers anchor not found")
    block = (
        "    coop:\n"
        "      description: Cooperative control plane for the Claude <-> VulnClaw loop (coop_* tools)\n"
        "      enabled: true\n"
        "      name: coop\n"
        "      priority: 0\n"
        "      transport:\n"
        f"        args:\n          - {script}\n"
        f"        command: {command}\n"
        "        env:\n"
        f"          VULNCLAW_COOP_POINTER: {pointer}\n"
        "        startup_timeout: 30000\n"
        "        tool_timeout: 300000\n"
        "        type: stdio\n"
        "        url: null\n"
    )
    backup_once(path)
    path.write_text(text.replace(anchor, anchor + block, 1), encoding="utf-8")
    return True, "added coop MCP server"


def install_skill() -> tuple[bool, str]:
    target = Path.home() / ".vulnclaw" / "skills" / "coop-executor"
    source_text = (SKILL_SRC / "SKILL.md").read_text(encoding="utf-8")
    target_file = target / "SKILL.md"
    if target_file.is_file() and target_file.read_text(encoding="utf-8") == source_text:
        return False, "skill already up to date"
    if target.exists():
        backup = target.with_name(f"coop-executor.bak-coop-{stamp()}")
        shutil.copytree(target, backup)
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_SRC / "SKILL.md", target_file)
    return True, str(target_file)


def verify(sp: Path) -> dict:
    import vulnclaw.config.settings as settings
    from vulnclaw.agent import constraint_policy, solver

    config = settings.load_config()
    coop_server = config.mcp.servers.get("coop")
    results = {
        "solver_helper": hasattr(solver, "_coop_contract"),
        "constraint_tools": all(
            tool in constraint_policy.LOCAL_META_TOOLS for tool in COOP_TOOLS
        ),
        "config_server": bool(coop_server and coop_server.enabled),
        "config_command": coop_server.transport.command if coop_server else None,
        "config_args": coop_server.transport.args if coop_server else None,
        "config_pointer": (
            (coop_server.transport.env or {}).get("VULNCLAW_COOP_POINTER")
            if coop_server
            else None
        ),
        "skill_file": (Path.home() / ".vulnclaw" / "skills" / "coop-executor" / "SKILL.md").is_file(),
        "package": str(sp),
    }
    return results


def rollback(sp: Path) -> dict:
    """恢复每个文件最近一次安装前的备份（字典序最大 = 时间最新）。

    多次安装/升级后，最旧备份对应早期版本，恢复它会与已升级的其他组件不匹配。
    """
    restored = []
    for rel in ("agent/solver.py", "agent/constraint_policy.py"):
        path = sp / "vulnclaw" / rel
        backups = sorted(path.parent.glob(path.name + ".bak-coop-*"))
        if backups:
            shutil.copy2(backups[-1], path)
            restored.append(str(path))
    config = Path.home() / ".vulnclaw" / "config.yaml"
    backups = sorted(config.parent.glob("config.yaml.bak-coop-*"))
    if backups:
        shutil.copy2(backups[-1], config)
        restored.append(str(config))
    skill_baks = sorted((Path.home() / ".vulnclaw" / "skills").glob("coop-executor.bak-coop-*"))
    skill = Path.home() / ".vulnclaw" / "skills" / "coop-executor"
    if skill_baks:
        if skill.exists():
            shutil.rmtree(skill)
        shutil.copytree(skill_baks[-1], skill)
        restored.append(str(skill))
    else:
        if skill.exists():
            shutil.rmtree(skill)
            restored.append(f"removed {skill}")
    return {"restored": restored}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args(argv)

    import vulnclaw

    sp = Path(vulnclaw.__file__).resolve().parent.parent
    if args.rollback:
        print(json.dumps(rollback(sp), ensure_ascii=False, indent=2))
        return 0

    solver_path = sp / "vulnclaw" / "agent" / "solver.py"
    policy_path = sp / "vulnclaw" / "agent" / "constraint_policy.py"
    config_path = Path.home() / ".vulnclaw" / "config.yaml"

    results = {}
    results["constraint_policy"] = patch_constraint_policy(policy_path)
    results["solver"] = patch_solver(solver_path)
    results["config"] = patch_config(config_path)
    results["skill"] = install_skill()

    for path in (solver_path, policy_path):
        py_compile.compile(str(path), doraise=True)

    verification = verify(sp)
    print(
        json.dumps(
            {"changes": results, "verify": verification},
            ensure_ascii=False,
            indent=2,
        )
    )
    ok = (
        verification["solver_helper"]
        and verification["constraint_tools"]
        and verification["config_server"]
        and verification["skill_file"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
