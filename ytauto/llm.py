"""Claude integration through the official Claude Code CLI (`claude -p`), billed to your Claude Pro plan.

Safety rules built in:
- ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN are removed from the child environment, so Claude Code can never
  switch to paid API billing by accident.
- Claude runs in an empty sandbox folder with only the tools we allow (web search/fetch), so it cannot touch
  your files.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from .log import get_logger

log = get_logger("llm")


class LLMError(RuntimeError):
    pass


class UsageLimitError(LLMError):
    """Claude Pro usage limit reached: the pipeline pauses and resumes on the next run."""


_LIMIT_PAT = re.compile(r"(usage limit|rate limit|limit reached|out of usage|5-hour limit|weekly limit)", re.I)


def extract_json(text: str) -> Any:
    """Pull the first JSON object/array out of a model reply (handles ```json fences and chatter)."""
    fence = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", text, re.S)
    if fence:
        try:
            return json.loads(fence.group(1))
        except json.JSONDecodeError:
            pass
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(text)):
                ch = text[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(text[start:i + 1])
                        except json.JSONDecodeError:
                            break
            start = text.find(opener, start + 1)
    raise LLMError("No valid JSON found in Claude reply")


class Claude:
    def __init__(self, cfg, mock_handler: Callable[[str, str], Any] | None = None):
        self.cfg = cfg
        self.binary = cfg.get("claude.binary", "claude")
        self.model = cfg.get("claude.model") or ""
        self.timeout = int(cfg.get("claude.timeout_sec", 1200))
        self.retries = int(cfg.get("claude.max_retries", 2))
        self.mock = bool(cfg.get("claude.mock", False))
        self.mock_handler = mock_handler
        self.usage: list[dict] = []  # one entry per Claude call: tokens, seconds, turns (for capacity planning)

    def available(self) -> bool:
        return self.mock or shutil.which(self.binary) is not None

    def _cmd(self, tools: list[str] | None, max_turns: int) -> list[str]:
        exe = shutil.which(self.binary) or self.binary
        cmd = [exe, "-p", "Follow the task given on standard input exactly. Reply in the requested format only.",
               "--output-format", "json", "--max-turns", str(max_turns)]
        if tools:
            cmd += ["--allowedTools", ",".join(tools)]
        if self.model:
            cmd += ["--model", self.model]
        return cmd

    def _run_once(self, prompt: str, tools: list[str] | None, max_turns: int) -> str:
        env = dict(os.environ)
        env.pop("ANTHROPIC_API_KEY", None)
        env.pop("ANTHROPIC_AUTH_TOKEN", None)
        with tempfile.TemporaryDirectory(prefix="ytauto_claude_") as sandbox:
            proc = subprocess.run(self._cmd(tools, max_turns), input=prompt, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=self.timeout, cwd=sandbox, env=env)
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        payload: dict | None = None
        if out:
            try:
                payload = json.loads(out.splitlines()[-1]) if not out.startswith("{") else json.loads(out)
            except json.JSONDecodeError:
                payload = None
        if payload is None:
            msg = (out + "\n" + err)[-2000:]
            if _LIMIT_PAT.search(msg):
                raise UsageLimitError(msg)
            raise LLMError(f"Claude CLI failed (exit {proc.returncode}): {msg}")
        result = str(payload.get("result", ""))
        self._record_usage(payload)
        if payload.get("is_error") or payload.get("subtype", "success") != "success":
            if _LIMIT_PAT.search(result + err):
                raise UsageLimitError(result or err)
            raise LLMError(f"Claude returned an error: {(result or err)[:1500]}")
        return result

    def _record_usage(self, payload: dict) -> None:
        u = payload.get("usage") or {}
        entry = {"task": getattr(self, "_task", ""), "seconds": round((payload.get("duration_ms") or 0) / 1000, 1),
                 "turns": payload.get("num_turns"), "input_tokens": u.get("input_tokens", 0),
                 "output_tokens": u.get("output_tokens", 0),
                 "cache_read_tokens": u.get("cache_read_input_tokens", 0),
                 "cache_write_tokens": u.get("cache_creation_input_tokens", 0)}
        self.usage.append(entry)
        try:
            path = self.cfg.data_dir / "claude_usage.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}) + "\n")
        except Exception:
            pass

    def usage_summary(self) -> dict:
        keys = ("seconds", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
        tot = {k: round(sum(float(e.get(k) or 0) for e in self.usage), 1) for k in keys}
        tot["calls"] = len(self.usage)
        tot["by_task"] = self.usage
        return tot

    def ask(self, task: str, prompt: str, *, tools: list[str] | None = None, expect_json: bool = True,
            max_turns: int = 30) -> Any:
        """task = short name (used for logs and the mock handler)."""
        if self.mock:
            if not self.mock_handler:
                raise LLMError("mock mode enabled but no mock handler")
            log.info("[mock] Claude task=%s", task)
            return self.mock_handler(task, prompt)
        self._task = task
        last_err: Exception | None = None
        current = prompt
        for attempt in range(1, self.retries + 2):
            t0 = time.time()
            try:
                text = self._run_once(current, tools, max_turns)
                log.info("Claude task=%s ok in %.0fs", task, time.time() - t0)
                if not expect_json:
                    return text
                return extract_json(text)
            except UsageLimitError:
                raise
            except (LLMError, subprocess.TimeoutExpired) as e:
                last_err = e
                log.warning("Claude task=%s attempt %d failed: %s", task, attempt, str(e)[:300])
                current = prompt + "\n\nIMPORTANT: Your previous reply was not valid. Reply with ONLY valid JSON, nothing else."
                time.sleep(min(60, 10 * attempt))
        raise LLMError(f"Claude task {task} failed after retries: {last_err}")


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def read_json(path: Path, default: Any = None) -> Any:
    if not Path(path).exists():
        return default
    return json.loads(Path(path).read_text(encoding="utf-8"))
