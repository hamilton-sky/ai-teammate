"""Public, best-effort telemetry. Never stream model, Git or verification output."""

import json
import os
import re
import subprocess
import time
from pathlib import Path

from checkpoint import FEATURE, TARGET
from feature_flow.infra import state

PHASES = {"test", "build", "review", "ask", "final", "merge"}
STATUSES = {
    "approval_required",
    "planning_required",
    "clarification_required",
    "escalation_required",
    "blocked",
    "failed",
    "paused",
    "completed",
    "waiting",
}
REASONS = {
    "acceptance_startup",
    "acceptance_inconclusive",
    "acceptance_failed",
    "preflight_failed",
    "coverage_failed",
    "plan_review_failed",
    "story_review_limit",
    "review_limit",
    "verification_failed",
    "review_reply_conflict",
    "plan_required",
    "route_escalation",
    "engineering_approval",
    "engineering_prerequisite",
    "invalid_engineering_report",
    "interrupted_builder",
    "dispatch_required",
    "worker_pending",
    "stale_evidence",
    "publication_failed",
    "time",
    "handoff",
    "limit",
    "ticket_status_mismatch",
    "ticket_status_repeated",
    "ticket_status_blocked",
} | STATUSES


def label(value, allowed):
    return value if isinstance(value, str) and value in allowed else "unknown"


def snapshot(operation, top=TARGET):
    """Report only the serial conductor phase, numeric ticket and abbreviated HEAD."""
    folder = top / state.STATE_DIR
    phase, ticket, revision = "unknown", "-", "unknown"
    try:
        path = state.state_path(folder, FEATURE)
        if path.resolve() == path and path.is_file() and path.stat().st_size <= 1_048_576:
            data = state.load(path)
            phase = label(data["phase"], PHASES) if data.get("phase") else "scheduling"
            if not data.get("phase") and data.get("completion_head"):
                phase = "finished"
            if re.fullmatch("[0-9]{2,3}", data.get("num", "")):
                ticket = data["num"]
        elif operation == "plan":
            phase = "planning" if (folder / "draft" / FEATURE).is_dir() else "routing"
        else:
            phase = label(operation, {"approve", "resume"})
    except (OSError, RuntimeError, ValueError):
        pass
    try:
        raw = subprocess.check_output(
            ["git", "--no-optional-locks", "rev-parse", "--verify", "HEAD"],
            cwd=top,
            stderr=subprocess.DEVNULL,
            timeout=3,
            text=True,
        ).strip()
        if re.fullmatch("[a-f0-9]{40}", raw):
            revision = raw[:10]
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return f"phase={phase} ticket={ticket} revision={revision}"


def log_end(top=TARGET):
    path = state.log_path(top / state.STATE_DIR, FEATURE)
    try:
        return path.stat().st_size if path.resolve() == path and path.is_file() else 0
    except (OSError, RuntimeError):
        return 0


def events_since(offset, top=TARGET):
    """Read complete new records. Only known event names and numeric ticket labels may leave the job."""
    path = state.log_path(top / state.STATE_DIR, FEATURE)
    messages = []
    try:
        if path.resolve() == path and path.is_file():
            with path.open("rb") as stream:
                stream.seek(offset)
                for raw in stream:
                    if not raw.endswith(b"\n"):
                        break
                    offset += len(raw)
                    if len(raw) > 4096:
                        continue
                    for num, event, detail in state.parse_log(raw.decode("utf-8", "replace")):
                        if event not in {"STATUS-MISMATCH", "STATUS-REPEATED", "STATUS-RETRY"}:
                            continue
                        ticket = num if re.fullmatch("[0-9]{2,3}", num) else "-"
                        fixed = event != "STATUS-RETRY" and detail == "submitted expected resolved"
                        suffix = " submitted expected resolved" if fixed else ""
                        messages.append(f"{event} ticket={ticket}{suffix}")
    except (OSError, RuntimeError):
        pass
    return offset, messages


def observe(process, operation, offset, interval=10):
    """Poll the checkpoint while the child writes directly to private files."""
    last = None
    heartbeat = 0
    while True:
        line = snapshot(operation)
        now = time.monotonic()
        if line != last or now >= heartbeat:
            print("Baatra progress", line, flush=True)
            last = line
            heartbeat = now + 60
        try:
            code = process.wait(timeout=interval)
        except subprocess.TimeoutExpired:
            code = None
        offset, messages = events_since(offset)
        for message in messages:
            print("Baatra event", message, flush=True)
        if code is not None:
            return code


def finish(operation, results, passed, offset):
    """Report the producer decision separately from the controller's evidence checks."""
    status = reason = code = "unknown"
    try:
        raw = (results / "result.json.exit").read_text()
        if re.fullmatch("-?[0-9]{1,3}", raw):
            code = raw
    except (OSError, ValueError):
        pass
    try:
        path = results / "result.json"
        if path.resolve() == path and path.is_file() and path.stat().st_size <= 2_097_152:
            data = json.loads(path.read_text())
            outcome = data.get("outcome") or {}
            status = label(data.get("status"), STATUSES)
            reason = label(data.get("terminal_reason") or outcome.get("reason"), REASONS)
    except (OSError, ValueError, AttributeError, RecursionError, RuntimeError):
        pass
    verdict = "passed" if passed else "stopped"
    operation = label(operation, {"plan", "approve", "resume"})
    line = (
        f"Baatra {operation} • controller={verdict} producer={status} exit={code} reason={reason} "
        + snapshot(operation)
    )
    _, messages = events_since(offset)
    if messages:
        line += " • " + " • ".join(messages[-3:])
    print(line, flush=True)
    if path := os.getenv("GITHUB_STEP_SUMMARY"):
        try:
            with Path(path).open("a", encoding="utf-8") as summary:
                print(
                    "### Baatra supervised pilot\n\n"
                    + line
                    + "\n\nInspect the private checkpoint before continuing.",
                    file=summary,
                )
        except OSError:
            print("Job summary unavailable", flush=True)
