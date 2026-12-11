"""One read: a whole paper and one prompt to a model with no tools.

The call is `claude -p` on the subscription sign-in, never the API balance:
every ANTHROPIC_* variable is removed from the child's environment (the
corpus .env holds an API key for vision OCR), and a read fails if the session
reports any key source. The session runs in an empty folder outside every
project, with user, project and local settings excluded, so no instructions,
hooks or memory reach the reader. A read also fails unless the session's
only tool is StructuredOutput, it has no MCP servers, no hook printed
anything, and no tool request was denied.

read() returns the record stored as runs/N.json; it raises ReadFailed (or
UsageLimit, when the subscription's limit refused the call).
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

MODEL, EFFORT = "sonnet", "high"
TIMEOUT = 45 * 60
ORIGINAL_SEPARATOR = ("\n\n==================== ORIGINAL-LANGUAGE TEXT OF THE SAME PAPER "
                      "====================\n\n")
PAGE_MARKER_FORM = "<!-- page N -->"


class ReadFailed(RuntimeError):
    def __init__(self, message: str, record: dict | None = None):
        super().__init__(message)
        self.record = record or {}


class UsageLimit(ReadFailed):
    pass


def empty_folder() -> Path:
    """A folder with nothing in it, outside any project, for the call to run in."""
    folder = Path(tempfile.gettempdir()) / "corpus-reader-empty"
    folder.mkdir(exist_ok=True)
    if any(folder.iterdir()):
        raise ReadFailed(f"{folder} is not empty: the reader must run in an empty folder")
    return folder


def child_environment() -> dict[str, str]:
    """This process's environment without anything that selects an API key,
    another provider, another model or an effort."""
    return {name: value for name, value in os.environ.items()
            if not name.startswith("ANTHROPIC_") and not name.startswith("CLAUDE_CODE_USE_")
            and name not in ("CLAUDE_EFFORT", "CLAUDE_CODE_EFFORT")}


def command(system: str, schema: dict, *, model: str, effort: str, images: bool) -> list[str]:
    args = ["claude", "-p", "--tools", "", "--strict-mcp-config", "--no-session-persistence",
            "--setting-sources", "", "--system-prompt", system, "--model", model, "--effort", effort,
            "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema)]
    if images:
        args += ["--input-format", "stream-json"]
    return args


def message_with_images(prompt: str, images: list[tuple[int, Path]]) -> str:
    """One stream-json user message: each page image under a line naming its
    PDF page, then the prompt."""
    content: list[dict] = []
    for page, path in images:
        content.append({"type": "text", "text": f"Image of PDF page {page}:"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": "image/jpeg",
            "data": base64.b64encode(Path(path).read_bytes()).decode("ascii")}})
    content.append({"type": "text", "text": prompt})
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"


def read(system: str, prompt: str, schema: dict, *, images: list[tuple[int, Path]] | None = None,
         model: str = MODEL, effort: str = EFFORT, timeout: int = TIMEOUT) -> dict:
    started = datetime.now(timezone.utc)
    clock = time.time()
    try:
        process = subprocess.run(
            command(system, schema, model=model, effort=effort, images=bool(images)),
            input=message_with_images(prompt, images) if images else prompt,
            capture_output=True, text=True, cwd=empty_folder(), env=child_environment(), timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ReadFailed(f"no answer after {timeout} s") from None
    except FileNotFoundError:
        raise ReadFailed("the `claude` command is not on PATH") from None
    record = parse(process.stdout)
    record.update({"started": started.isoformat(timespec="seconds"),
                   "seconds": round(time.time() - clock, 1),
                   "requested": {"model": model, "effort": effort},
                   "returncode": process.returncode})
    problem = verdict(record)
    if problem:
        if not record.get("events"):
            record["stderr"] = process.stderr[-2000:]
        kind = UsageLimit if record.get("usage_limited") else ReadFailed
        raise kind(problem, record)
    return record


def parse(stdout: str) -> dict:
    """The facts of one session, from its stream-json output."""
    record: dict = {"events": 0, "hooks": [], "rate_limit": None}
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        record["events"] += 1
        kind, subtype = event.get("type"), event.get("subtype")
        if kind == "system" and subtype == "init":
            record.update({"tools": event.get("tools"), "mcp_servers": event.get("mcp_servers"),
                           "api_key_source": event.get("apiKeySource"), "model": event.get("model"),
                           "cli_version": event.get("claude_code_version"), "cwd": event.get("cwd")})
        elif kind == "system" and subtype == "hook_response":
            printed = "".join(str(event.get(field) or "") for field in ("output", "stdout"))
            record["hooks"].append({"name": event.get("hook_name"), "printed": len(printed)})
        elif kind == "rate_limit_event":
            record["rate_limit"] = event.get("rate_limit_info")
        elif kind == "result":
            record.update({"is_error": event.get("is_error"), "num_turns": event.get("num_turns"),
                           "permission_denials": event.get("permission_denials"),
                           "usage": event.get("usage"), "model_usage": event.get("modelUsage"),
                           "stop_reason": event.get("stop_reason"),
                           "api_error_status": event.get("api_error_status"),
                           "answer": event.get("structured_output")})
            if event.get("structured_output") is None:
                record["result_text"] = str(event.get("result") or "")[:2000]
    return record


def verdict(record: dict) -> str | None:
    """Why this read cannot be used, or None."""
    if record.get("api_key_source") not in ("none", None):
        return (f"the call reports the key source {record['api_key_source']!r}: it would bill an API "
                "key, not the subscription")
    if "tools" not in record:
        return "the session did not start: " + (record.get("result_text") or "no output")
    if record["tools"] != ["StructuredOutput"]:
        return f"the session has tools other than StructuredOutput: {record['tools']}"
    if record.get("mcp_servers"):
        return f"the session has MCP servers: {record['mcp_servers']}"
    if any(hook["printed"] for hook in record["hooks"]):
        return "a hook added text to the session: " + ", ".join(h["name"] for h in record["hooks"] if h["printed"])
    limit = record.get("rate_limit") or {}
    if record.get("is_error") or record.get("answer") is None:
        text = record.get("result_text") or "no structured answer"
        if record.get("api_error_status") == 429 or limit.get("status") not in ("allowed", "allowed_warning", None):
            record["usage_limited"] = True
            resets = limit.get("resetsAt")
            when = datetime.fromtimestamp(resets).astimezone().isoformat(timespec="minutes") if resets else "unknown"
            return f"the subscription's usage limit refused the call (resets {when}): {text}"
        if "too long" in text.lower():
            return f"the paper does not fit in one read: {text}"
        return f"the call failed: {text}"
    if record.get("permission_denials"):
        return f"the reader asked for a tool and was denied: {record['permission_denials']}"
    return None
