"""Test console: plain HTML served by the harness on the local machine.

Four jobs, nothing more:

1. Start a run: pick the task set, set the experiment switches, launch.
2. Watch a run live: per-task attempts as they happen, evaluator verdicts,
   failure signatures, running token/time/cost totals.
3. Read a finished run in full: every attempt entry with its evidence.
4. Compare runs: the results table across configurations, side by side.
5. Read the rulebook (Day 11): proposals, referee verdicts, safe
   passages, probation results and active rules, from their logs.

Runs are data in the logs (`runs/<run-id>/results.jsonl` + `summary.json`);
the console renders whatever run is picked. No per-run generated pages,
no accounts, no public deployment. Binds loopback only.

Stdlib only, no dependencies. Run it with:

    python -m loop_harness.console [--port 8123]

Usage:
    python -m loop_harness.console [--port PORT] [--runs-dir runs]
        [--task-sets-dir task_sets]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .probation import ProbationStore
from .referee import VerdictStore
from .results import new_run_id, read_results, run_dir
from .rulebook import Rulebook
from .runner import run_experiment
from .tasks import load_task_set

DEFAULT_PORT = 8123
MAX_BODY_BYTES = 64 * 1024
RUN_ID_RE = re.compile(r"^[0-9a-f]{12}$")
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

# Config switches the form may set. Types and ranges are enforced on every
# POST; unknown keys are rejected so a typo cannot silently pass.
CONFIG_SPEC = {
    "experiment": ("int", 1, 7),
    "governor": ("bool", None, None),
    "memory": ("bool", None, None),
    "feedback_loop": ("bool", None, None),
    "model": ("str_or_none", None, None),
    "actor_tier": ("enum", ("cheap", "strong"), None),
    "meter_visible": ("bool", None, None),
    "rule_learning": ("bool", None, None),
    "referee": ("bool", None, None),
    "judged_rule_learning": ("bool", None, None),
    "max_attempts_per_task": ("int", 1, 10),
    "max_tokens_per_task": ("int_or_none", 1, None),
    "max_tokens_per_run": ("int_or_none", 1, None),
    "max_time_s_per_task": ("int_or_none", 1, None),
    "executor": ("enum", ("local", "actions"), None),
}


def validate_config(raw: object) -> dict:
    """Validate a posted config dict against CONFIG_SPEC. Raises ValueError."""
    if not isinstance(raw, dict):
        raise ValueError("config must be a JSON object")
    config: dict = {}
    for key, value in raw.items():
        if key not in CONFIG_SPEC:
            raise ValueError(f"unknown config key {key!r}")
        kind, low, high = CONFIG_SPEC[key]
        if kind == "bool":
            if not isinstance(value, bool):
                raise ValueError(f"config {key!r} must be true or false")
        elif kind == "enum":
            if value not in low:
                raise ValueError(f"config {key!r} must be one of {list(low)}")
        elif kind == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"config {key!r} must be an integer")
            if not low <= value <= high:
                raise ValueError(f"config {key!r} must be between {low} and {high}")
        elif kind == "int_or_none":
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, int):
                    raise ValueError(f"config {key!r} must be an integer or null")
                if value < low:
                    raise ValueError(f"config {key!r} must be at least {low}")
        elif kind == "str_or_none":
            if value is not None and not isinstance(value, str):
                raise ValueError(f"config {key!r} must be a string or null")
            if isinstance(value, str) and not value.strip():
                value = None
        config[key] = value
    return config


def discover_task_sets(task_sets_dir: str | Path) -> dict[str, dict]:
    """List valid task sets by file stem. A broken file is skipped, never fatal."""
    found: dict[str, dict] = {}
    directory = Path(task_sets_dir)
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob("*.json")):
        try:
            task_set = load_task_set(path)
        except ValueError:
            continue
        found[path.stem] = {
            "name": path.stem,
            "version": task_set.version,
            "tasks": [{"id": t.id, "description": t.description} for t in task_set.tasks],
        }
    return found


def run_status(runs_dir: str | Path, run_id: str, active: set[str]) -> str:
    """running while the thread holds it, finished once summary.json lands."""
    directory = Path(runs_dir) / run_id
    if run_id in active:
        return "running"
    if (directory / "summary.json").exists():
        return "finished"
    return "interrupted"


def run_overview(runs_dir: str | Path, run_id: str, active: set[str]) -> dict:
    """One row for the run list / compare table."""
    directory = Path(runs_dir) / run_id
    summary = {}
    summary_file = directory / "summary.json"
    if summary_file.exists():
        try:
            summary = json.loads(summary_file.read_text())
        except (OSError, json.JSONDecodeError):
            summary = {}
    rows = read_results(runs_dir, run_id)
    return {
        "run_id": run_id,
        "status": run_status(runs_dir, run_id, active),
        "task_set_version": summary.get("task_set_version"),
        "config": summary.get("config") or (rows[0].get("config") if rows else None),
        "score": summary.get("score"),
        "passed": summary.get("passed"),
        "tasks": summary.get("tasks", len({r["task_id"] for r in rows})),
        "total_wall_time_s": summary.get("total_wall_time_s"),
        "total_tokens": summary.get("total_tokens"),
        "total_cost_estimated": summary.get("total_cost_estimated"),
        "stop_rule_firings": summary.get("stop_rule_firings"),
        "promotions": summary.get("promotions"),
    }


def list_runs(runs_dir: str | Path, active: set[str]) -> list[dict]:
    """All runs, newest first."""
    base = Path(runs_dir)
    if not base.is_dir():
        return []
    dirs = [d for d in base.iterdir() if d.is_dir() and RUN_ID_RE.match(d.name)]
    dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    return [run_overview(runs_dir, d.name, active) for d in dirs]


def rulebook_view(rulebook_path: str | Path, verdicts_path: str | Path,
                  probation_path: str | Path) -> dict:
    """The rule evolution layer, read from its three append-only logs.

    Proposals, probation rules and active rules are each rule's latest
    entry grouped by status; verdicts and probation results are their
    full records; safe passages are flattened out of the verdicts that
    wrote them. Missing files read as empty, a broken hash chain raises
    ValueError so the console reports it instead of rendering a lie.
    """
    latest: dict[str, object] = {}
    for entry in Rulebook(rulebook_path).entries():
        latest[entry.rule_id] = entry
    rules = [e.to_dict() for e in latest.values()]
    verdicts = [v.to_dict() for v in VerdictStore(verdicts_path).entries()]
    passages = [
        {**passage, "verdict_id": verdict["verdict_id"]}
        for verdict in verdicts for passage in verdict["safe_passages"]
    ]
    return {
        "rules": rules,
        "proposals": [r for r in rules if r["status"] == "proposed"],
        "probation_rules": [r for r in rules if r["status"] == "probation"],
        "active_rules": [r for r in rules if r["status"] == "active"],
        "verdicts": verdicts,
        "safe_passages": passages,
        "probation_results": [
            r.to_dict() for r in ProbationStore(probation_path).entries()],
    }


def make_handler(runs_dir: Path, task_sets_dir: Path, active: set[str],
                 active_lock: threading.Lock,
                 rulebook_path: Path = Path("rulebook.jsonl"),
                 verdicts_path: Path = Path("referee.jsonl"),
                 probation_path: Path = Path("probation.jsonl")):
    """Build the request handler bound to these dirs and the active-run set."""

    class ConsoleHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        # -- helpers ------------------------------------------------------
        def _send_json(self, status: int, payload: dict | list) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_error_json(self, status: int, message: str) -> None:
            self._send_json(status, {"error": message})

        def _read_json_body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY_BYTES:
                raise ValueError("request body too large")
            raw = self.rfile.read(length) if length else b""
            try:
                parsed = json.loads(raw or b"{}")
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON: {exc}") from exc
            if not isinstance(parsed, dict):
                raise ValueError("request body must be a JSON object")
            return parsed

        # -- routes -------------------------------------------------------
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_html()
            elif parsed.path == "/api/task-sets":
                sets = discover_task_sets(task_sets_dir)
                self._send_json(200, {"task_sets": list(sets.values())})
            elif parsed.path == "/api/rulebook":
                try:
                    view = rulebook_view(rulebook_path, verdicts_path,
                                         probation_path)
                except (OSError, ValueError) as exc:
                    self._send_error_json(500, f"rulebook unreadable: {exc}")
                    return
                self._send_json(200, view)
            elif parsed.path == "/api/runs":
                self._send_json(200, {"runs": list_runs(runs_dir, active)})
            elif parsed.path.startswith("/api/runs/"):
                self._send_run_detail(parsed.path[len("/api/runs/"):])
            else:
                self._send_error_json(404, "not found")

        def do_POST(self) -> None:
            if urlparse(self.path).path != "/api/runs":
                self._send_error_json(404, "not found")
                return
            try:
                body = self._read_json_body()
                run_id = self._start_run(body)
            except ValueError as exc:
                self._send_error_json(400, str(exc))
                return
            self._send_json(202, {"run_id": run_id, "status": "running"})

        # -- handlers -----------------------------------------------------
        def _send_html(self) -> None:
            html_path = Path(__file__).with_name("console.html")
            try:
                body = html_path.read_bytes()
            except OSError as exc:
                self._send_error_json(500, f"console page missing: {exc}")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_run_detail(self, run_id: str) -> None:
            if not RUN_ID_RE.match(run_id):
                self._send_error_json(400, "invalid run id")
                return
            if not (runs_dir / run_id).is_dir():
                self._send_error_json(404, "run not found")
                return
            overview = run_overview(runs_dir, run_id, active)
            overview["rows"] = read_results(runs_dir, run_id)
            self._send_json(200, overview)

        def _start_run(self, body: dict) -> str:
            """Validate, register, and launch a run in a background thread."""
            sets = discover_task_sets(task_sets_dir)
            name = body.get("task_set")
            if not isinstance(name, str) or name not in sets:
                raise ValueError("task_set must be one of the available task sets")
            config = validate_config(body.get("config") or {})
            task_set = load_task_set(task_sets_dir / f"{name}.json")
            run_id = new_run_id()
            run_dir(runs_dir, run_id)  # the run exists from the moment we return it
            with active_lock:
                active.add(run_id)

            def _run() -> None:
                try:
                    run_experiment(task_set, config=config, runs_dir=runs_dir,
                                   run_id=run_id)
                finally:
                    with active_lock:
                        active.discard(run_id)

            threading.Thread(target=_run, daemon=True).start()
            return run_id

    return ConsoleHandler


def check_host(host: str) -> None:
    """The console is local only; refuse anything that is not loopback."""
    if host not in LOOPBACK_HOSTS:
        raise ValueError(f"console binds loopback only, refusing host {host!r}")


def make_server(host: str = "127.0.0.1", port: int = DEFAULT_PORT,
                runs_dir: str | Path = "runs",
                task_sets_dir: str | Path = "task_sets",
                rulebook_path: str | Path = "rulebook.jsonl",
                verdicts_path: str | Path = "referee.jsonl",
                probation_path: str | Path = "probation.jsonl"
                ) -> ThreadingHTTPServer:
    check_host(host)
    active: set[str] = set()
    handler = make_handler(Path(runs_dir), Path(task_sets_dir), active,
                           threading.Lock(), Path(rulebook_path),
                           Path(verdicts_path), Path(probation_path))
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the Loop Harness test console.")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address; loopback only (default 127.0.0.1).")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT,
                        help=f"Port to listen on (default {DEFAULT_PORT}).")
    parser.add_argument("--runs-dir", default="runs", help="Where run output lives.")
    parser.add_argument("--task-sets-dir", default="task_sets",
                        help="Directory of task set JSON files.")
    parser.add_argument("--rulebook", default="rulebook.jsonl",
                        help="Rulebook log for the rulebook view.")
    parser.add_argument("--verdicts", default="referee.jsonl",
                        help="Referee verdict log for the rulebook view.")
    parser.add_argument("--probation", default="probation.jsonl",
                        help="Probation result log for the rulebook view.")
    args = parser.parse_args(argv)
    try:
        server = make_server(args.host, args.port, args.runs_dir,
                             args.task_sets_dir, args.rulebook, args.verdicts,
                             args.probation)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Loop Harness console at http://{args.host}:{server.server_address[1]}/")
    print("Local only. Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
