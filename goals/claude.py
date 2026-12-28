"""Claude, through Claude Code on your own subscription (`claude -p`), not the API: no key, no per-call bill.
Used to set up learning goals, mark the diagnostic and stage tests, and plan each next block (coach.py), and to settle a
project's decisions (project.py)."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from . import db

CLAUDE = os.environ.get("GOALS_CLAUDE", str(Path("~/.local/bin/claude").expanduser()))
# Exact names: "opus" and "sonnet" mean whatever the installed Claude Code thinks is newest (5.5 on 2026-12-22).
MODEL = os.environ.get("GOALS_CLAUDE_MODEL", "claude-opus-5-6")
MARKER = "claude-sonnet-5-6"   # marks answers and finished texts, where the wait matters


class Failed(Exception):
    pass


def run(prompt: str, *, system: str, schema: dict, tools: str = "", resume: str | None = None,
        timeout: int = 900, model: str = MODEL) -> tuple[dict, str]:
    """One `claude -p` run with a JSON-schema answer. Returns (answer, session id). No tools unless given; no project
    settings, hooks or MCP servers; runs in its own folder under the app's data."""
    work = db.DATA_DIR / "claude"
    work.mkdir(parents=True, exist_ok=True)
    cmd = [CLAUDE, "-p", prompt, "--model", model, "--append-system-prompt", system,
           "--output-format", "json", "--json-schema", json.dumps(schema),
           "--tools", tools, "--strict-mcp-config", "--setting-sources", ""]
    if tools:
        cmd += ["--allowedTools", tools]
    if resume:
        cmd += ["--resume", resume]
    try:
        out = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout,
                             stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise Failed(f"Claude took longer than {timeout // 60} minutes") from e
    try:
        d = json.loads(out.stdout)
    except json.JSONDecodeError as e:
        raise Failed((out.stderr or out.stdout)[-500:] or f"exit code {out.returncode}") from e
    if d.get("is_error") or not isinstance(d.get("structured_output"), dict):
        raise Failed(str(d.get("result") or d)[:500])
    return d["structured_output"], d.get("session_id", "")
