"""agent_cli.py — invoke the CLI agent that is actually running the analysis.

Card synthesis must use the same agent the operator is already driving, not a
vendor HTTP API selected from whichever API key happens to be exported. This
module detects the nearest supported agent in the process ancestry (falling
back to its own environment markers) and wraps its non-interactive CLI.

Supported agents: Freebuff, Claude Code, Codex, OpenCode.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence


class AgentCLIError(RuntimeError):
    """The active agent was found but its non-interactive call failed."""


class AgentAdapterUnavailable(AgentCLIError):
    """The active agent has no usable non-interactive card-synthesis adapter."""


SUPPORTED_AGENTS = ("freebuff", "claude", "codex", "opencode")

_PROCESS_MARKERS = (
    ("freebuff", ("freebuff", "codebuff")),
    ("claude", ("claude",)),
    ("codex", ("codex",)),
    ("opencode", ("opencode",)),
)

_ENV_MARKERS = (
    ("freebuff", ("FREEBUFF_DESKTOP", "FREEBUFF_APP_VERSION", "CODEBUFF_WASM_DIR")),
    ("claude", ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")),
    ("codex", ("CODEX_HOME", "CODEX_SANDBOX", "CODEX_THREAD_ID")),
    ("opencode", ("OPENCODE_BIN", "OPENCODE_CONFIG", "OPENCODE_SERVER")),
)

_OVERRIDE_VARS = ("DRYLAB_CARD_BUILDER_AGENT", "DRYLAB_AGENT", "AIOS_AGENT_NAME")
_OFF_VALUES = {"", "none", "off", "disabled", "false", "0"}
_CODE_FENCE = re.compile(r"```python\s*(.*?)\s*```", re.DOTALL)


def _normalize_agent(value: Optional[str]) -> Optional[str]:
    text = (value or "").strip().lower()
    if text in _OFF_VALUES:
        return None
    if "fcc" in text or "free claude" in text:
        return "claude"
    for agent, markers in _PROCESS_MARKERS:
        if agent in text or any(marker in text for marker in markers):
            return agent
    return text or None


def _process_ancestry(max_depth: int = 10) -> List[str]:
    """Return nearby ancestor command lines, nearest first (Linux /proc)."""
    chain: List[str] = []
    try:
        pid = os.getpid()
        for _ in range(max_depth):
            stat_path = Path(f"/proc/{pid}/stat")
            cmdline_path = Path(f"/proc/{pid}/cmdline")
            if not stat_path.exists() or not cmdline_path.exists():
                break
            raw = cmdline_path.read_bytes().replace(b"\x00", b" ").decode(
                "utf-8", "replace"
            )
            if raw.strip():
                chain.append(raw)
            fields = stat_path.read_text(encoding="utf-8").rsplit(")", 1)[-1].split()
            parent = int(fields[1]) if len(fields) > 1 else 0
            if parent <= 1:
                break
            pid = parent
    except (OSError, ValueError, IndexError):
        return chain
    return chain


def _agent_from_argv(raw: str) -> Optional[str]:
    """Match a process command line by executable basename, not substring."""
    try:
        tokens = shlex.split(raw, posix=True)
    except ValueError:
        tokens = raw.split()
    for token in tokens[:4]:
        base = Path(token).name.lower()
        for agent, markers in _PROCESS_MARKERS:
            if any(base == marker or base.startswith(marker + "-") for marker in markers):
                return agent
    return None


def _agent_from_env(environ: Mapping[str, str]) -> Optional[str]:
    for agent, markers in _ENV_MARKERS:
        if any(environ.get(marker) for marker in markers):
            return agent
    return None


def detect_active_agent(
    environ: Optional[Mapping[str, str]] = None,
    process_argv: Optional[Sequence[str]] = None,
) -> Optional[str]:
    """Detect the currently running agent.

    Precedence: explicit override -> nearest process ancestor -> environment
    marker. Process ancestry wins over environment because a Claude/Codex
    session launched from Freebuff Desktop inherits the Freebuff variables;
    reporting Freebuff there would call the wrong agent.
    """
    env = os.environ if environ is None else environ
    for name in _OVERRIDE_VARS:
        raw = env.get(name)
        if raw is not None:
            return _normalize_agent(raw)

    if process_argv is not None:
        chain = list(process_argv)
    elif environ is None:
        chain = _process_ancestry()
    else:
        # A caller supplying a synthetic environment expects an isolated
        # detection, not the test/agent process that happens to run it.
        chain = []
    for raw in chain:
        agent = _agent_from_argv(raw)
        if agent:
            return agent

    return _agent_from_env(env)


def adapter_available(agent: Optional[str], environ: Optional[Mapping[str, str]] = None) -> bool:
    """Whether ``agent`` has a non-interactive card-synthesis adapter."""
    env = os.environ if environ is None else environ
    if agent in ("claude", "codex", "opencode"):
        return shutil.which(agent, path=env.get("PATH")) is not None
    if agent == "freebuff":
        # Freebuff Desktop has no documented headless CLI. An operator can
        # provide one explicitly; otherwise the caller must fail closed.
        return bool(env.get("DRYLAB_FREEBUFF_CMD"))
    return False


def build_command(
    agent: str,
    prompt: str,
    environ: Optional[Mapping[str, str]] = None,
) -> List[str]:
    """Build the non-interactive command for ``agent`` without running it."""
    env = os.environ if environ is None else environ
    if agent == "claude":
        executable = shutil.which("claude", path=env.get("PATH"))
        if not executable:
            raise AgentAdapterUnavailable("claude executable not found on PATH")
        return [
            executable,
            "-p",
            "--output-format",
            "text",
            "--permission-mode",
            "plan",
            prompt,
        ]
    if agent == "codex":
        executable = shutil.which("codex", path=env.get("PATH"))
        if not executable:
            raise AgentAdapterUnavailable("codex executable not found on PATH")
        return [
            executable,
            "exec",
            "--skip-git-repo-check",
            "-s",
            "read-only",
            "--color",
            "never",
            prompt,
        ]
    if agent == "opencode":
        executable = shutil.which("opencode", path=env.get("PATH"))
        if not executable:
            raise AgentAdapterUnavailable("opencode executable not found on PATH")
        return [executable, "run", "--pure", prompt]
    if agent == "freebuff":
        raw = (env.get("DRYLAB_FREEBUFF_CMD") or "").strip()
        if not raw:
            raise AgentAdapterUnavailable(
                "Freebuff has no headless CLI; set DRYLAB_FREEBUFF_CMD to a "
                "non-interactive Freebuff command that accepts the prompt as "
                "its final argument"
            )
        try:
            command = shlex.split(raw, posix=True)
        except ValueError as exc:
            raise AgentAdapterUnavailable(
                f"DRYLAB_FREEBUFF_CMD is not valid shell syntax: {exc}"
            ) from exc
        if not command:
            raise AgentAdapterUnavailable("DRYLAB_FREEBUFF_CMD is empty")
        return [*command, prompt]
    raise AgentAdapterUnavailable(
        f"no card-synthesis adapter for agent {agent!r}; supported="
        f"{list(SUPPORTED_AGENTS)}"
    )


def _extract_code(output: str) -> Optional[str]:
    match = _CODE_FENCE.search(output)
    return match.group(1).strip() if match else None


def invoke_agent(
    agent: str,
    prompt: str,
    *,
    timeout: float = 240.0,
    environ: Optional[Mapping[str, str]] = None,
) -> str:
    """Run the agent's non-interactive command and return fenced Python code."""
    env: Dict[str, str] = dict(os.environ if environ is None else environ)
    command = build_command(agent, prompt, environ=env)
    with tempfile.TemporaryDirectory(prefix="drylab-card-agent-") as cwd:
        try:
            completed = subprocess.run(
                command,
                cwd=cwd,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AgentCLIError(f"{agent} timed out after {timeout:g}s") from exc
        except OSError as exc:
            raise AgentCLIError(f"{agent} could not start: {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "no diagnostic output").strip()
        raise AgentCLIError(
            f"{agent} exited {completed.returncode}: {detail[:400]}"
        )
    combined = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
    source = _extract_code(combined)
    if not source:
        raise AgentCLIError(
            f"{agent} returned no ```python code block; output head="
            f"{combined.strip()[:300]!r}"
        )
    return source
