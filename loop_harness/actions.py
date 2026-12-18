"""GitHub Actions execution backend: run a PatchPilot task on a fresh
Actions runner instead of this machine.

The runner dispatches the `patchpilot-task` workflow (workflow_dispatch),
polls the run to completion, and downloads the repro artifact back into
the run record. No interactive sessions to manage, unlike the EC2 pattern
where the box had to be started, reached, and stopped by hand. Images
are pulled fresh on every run by the job itself.

Auth is a token from the environment (`LOOP_HARNESS_GITHUB_TOKEN`, else
`GITHUB_TOKEN`), passed only as an Authorization header and never logged;
when it is missing the error names the variable, never a value. The
transport is injectable so tests can stub the API without a network.
Stdlib only, no new dependencies.
"""

from __future__ import annotations

import http.client
import json
import os
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import urlparse

from .actor import Attempt
from .patchpilot import MAX_LOG_CHARS

API_BASE = "https://api.github.com"
DEFAULT_REPO = "abdullah129026/loop-harness"
DEFAULT_WORKFLOW = "patchpilot-task.yml"
DEFAULT_REF = "main"
POLL_INTERVAL_S = 15
POLL_TIMEOUT_S = 1800
# find_run robustness (Day 7 repair): GitHub's clock runs behind this
# machine's (measured ~2s on 2026-12-08), so a run dispatched just now can
# be stamped slightly before the `since` taken before the dispatch, and
# the list endpoint can lag the dispatch by seconds. The margin covers
# the skew; the retry covers the lag. Runs already consumed by this
# client are tracked in _seen_run_ids and never re-found. The margin
# stays narrow (20s): at 120s a fresh client starting the next
# experiment re-found the previous run's last dispatch and downloaded
# the wrong artifact name (hit live 2026-12-15, experiment 5 attempt 1).
FIND_RUN_SKEW_MARGIN_S = 20
FIND_RUN_TIMEOUT_S = 60
FIND_RUN_POLL_INTERVAL_S = 5
# Artifact download robustness (2026-12-18): the zip GET (api.github.com
# redirecting to a signed blob URL, through a proxy tunnel) intermittently
# dies with RemoteDisconnected, killing a whole experiment run after the
# model tokens were already spent (batches 4-5). Listing artifacts and
# downloading the zip are idempotent GETs, so retry just those calls with
# backoff; this never re-dispatches a task or re-runs the model. HTTP
# errors (ActionsError) are not retried: a 404/401 will not heal itself.
DOWNLOAD_ATTEMPTS = 10
DOWNLOAD_BACKOFF_S = 5
# Without a socket timeout a dead proxy connection hangs the transport
# forever and no retry or poll deadline ever fires (hit live 2026-12-18,
# batch 6 run 2: 32 min idle socket, past the wait cap). 60s is far above
# any healthy API/artifact response here. Dispatch is never retried (a
# timed-out POST may still have landed); idempotent GET polls and the
# artifact download absorb transient failures instead.
TRANSPORT_TIMEOUT_S = 60
_TRANSIENT = (urllib.error.URLError, ConnectionError, TimeoutError,
              http.client.HTTPException)


class ActionsError(ValueError):
    """The Actions backend failed (auth, dispatch, poll, artifact)."""


def _truncate_log(log: str) -> str:
    if len(log) <= MAX_LOG_CHARS:
        return log
    head = MAX_LOG_CHARS // 5
    return log[:head] + "\n[log truncated]\n" + log[-(MAX_LOG_CHARS - head):]


def artifact_name(run_id: str, task_id: str, attempt_no: int) -> str:
    """Artifact name; the workflow uploads under exactly this name."""
    return f"repro-{run_id}-{task_id}-{attempt_no}"


class StripAuthOnCrossHostRedirect(urllib.request.HTTPRedirectHandler):
    """Drop Authorization when a redirect leaves the original host.

    Artifact downloads redirect from api.github.com to a signed Azure
    blob URL; forwarding the GitHub Authorization header there makes
    Azure reject the signed request (401 InvalidAuthenticationInfo,
    hit live on Day 12 after 54 clean downloads). The signed URL needs
    no auth header, and the token must never travel to a third host.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and \
                urlparse(newurl).netloc != urlparse(req.full_url).netloc:
            new.remove_header("Authorization")
        return new


def _default_transport(token: str):
    """urllib transport: (method, url, payload) -> (status, body, headers)."""
    def transport(method: str, url: str, payload: dict | None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        req.add_header("User-Agent", "loop-harness-actions")
        req.add_header("Authorization", f"Bearer {token}")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            opener = urllib.request.build_opener(
                StripAuthOnCrossHostRedirect)
            with opener.open(req, timeout=TRANSPORT_TIMEOUT_S) as resp:
                return resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers
    return transport


@dataclass
class ActionsClient:
    """Minimal client for the workflow_dispatch/poll/artifact flow."""

    token: str
    repo: str = DEFAULT_REPO
    workflow: str = DEFAULT_WORKFLOW
    ref: str = DEFAULT_REF
    # Task set path inside the repo, passed as workflow input. The
    # workflow defaults to patchpilot-v1; v2 pilot tasks are not in
    # v1, so dispatching without this made the check fail before any
    # artifact existed (hit live 2026-12-18, pyflakes-401).
    task_set: str = "task_sets/patchpilot-v1.json"
    transport: Any = None

    def __post_init__(self):
        if not self.token:
            raise ActionsError(
                "GitHub Actions needs a token: set LOOP_HARNESS_GITHUB_TOKEN "
                "(or GITHUB_TOKEN)"
            )
        if self.transport is None:
            self.transport = _default_transport(self.token)
        # Workflow run ids already consumed by find_run: never re-found,
        # so the skew margin below cannot mistake an earlier attempt's
        # run for the one just dispatched.
        self._seen_run_ids: set[int] = set()

    @classmethod
    def from_env(cls, env: dict | None = None) -> "ActionsClient":
        """Build from the environment. Names the variable when it is missing."""
        env = os.environ if env is None else env
        token = env.get("LOOP_HARNESS_GITHUB_TOKEN") or env.get("GITHUB_TOKEN")
        if not token:
            raise ActionsError(
                "GitHub Actions needs a token: set LOOP_HARNESS_GITHUB_TOKEN "
                "(or GITHUB_TOKEN)"
            )
        return cls(token=token,
                   repo=env.get("LOOP_HARNESS_REPO", DEFAULT_REPO))

    # -- low level --------------------------------------------------------
    def _api(self, method: str, path: str, payload: dict | None = None) -> dict:
        status, body, _headers = self.transport(method, API_BASE + path, payload)
        try:
            parsed = json.loads(body or b"{}")
        except json.JSONDecodeError:
            parsed = {}
        if status >= 400:
            message = parsed.get("message", f"HTTP {status}") if isinstance(parsed, dict) else f"HTTP {status}"
            raise ActionsError(f"GitHub API {method} {path} failed: {status}: {message}")
        if not isinstance(parsed, dict):
            raise ActionsError(f"GitHub API {method} {path} returned unexpected JSON")
        return parsed

    def _api_bytes(self, path: str) -> bytes:
        status, body, _headers = self.transport("GET", API_BASE + path, None)
        if status >= 400:
            try:
                message = json.loads(body or b"{}").get("message", f"HTTP {status}")
            except json.JSONDecodeError:
                message = f"HTTP {status}"
            raise ActionsError(f"GitHub API GET {path} failed: {status}: {message}")
        return body

    # -- the flow ---------------------------------------------------------
    def dispatch(self, task_id: str, run_id: str, attempt_no: int,
                 repro_code: str | None = None) -> None:
        """Dispatch the workflow for one task attempt. 204 means accepted.

        ``repro_code`` is the model actor's generated reproduction script,
        base64-carried as a workflow input; without it the workflow runs
        the task's recorded reproduction (the placeholder path). The code
        executes only inside the workflow's Docker confinement.
        """
        inputs = {
            "task_id": task_id,
            "run_id": run_id,
            "attempt_no": str(attempt_no),
            "task_set": self.task_set,
        }
        if repro_code is not None:
            import base64
            inputs["repro_code_b64"] = base64.b64encode(
                repro_code.encode()).decode()
        status, body, _headers = self.transport(
            "POST",
            API_BASE + f"/repos/{self.repo}/actions/workflows/{self.workflow}/dispatches",
            {"ref": self.ref, "inputs": inputs},
        )
        if status != 204:
            try:
                message = json.loads(body or b"{}").get("message", f"HTTP {status}")
            except json.JSONDecodeError:
                message = f"HTTP {status}"
            raise ActionsError(
                f"workflow dispatch failed: {status}: {message} "
                f"(workflow {self.workflow} on {self.ref})"
            )

    def find_run(self, since: datetime,
                 poll_interval_s: int = FIND_RUN_POLL_INTERVAL_S,
                 timeout_s: int = FIND_RUN_TIMEOUT_S) -> dict:
        """Newest workflow_dispatch run of this workflow, not already consumed.

        Retries the list until the run appears: GitHub can take seconds to
        list a run it just created, and its clock can stamp the run slightly
        before `since` (measured ~2s behind this machine), so the search
        looks back past `since` by the skew margin. Runs this client already
        consumed are excluded, so the margin can never re-find an earlier
        attempt's run. Raises after `timeout_s` with no candidate.
        """
        from datetime import timedelta

        earliest = since - timedelta(seconds=FIND_RUN_SKEW_MARGIN_S)
        earliest_s = earliest.strftime("%Y-%m-%dT%H:%M:%SZ")
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                data = self._api(
                    "GET",
                    f"/repos/{self.repo}/actions/workflows/{self.workflow}/runs?per_page=20",
                )
            except _TRANSIENT:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(poll_interval_s)
                continue
            runs = [r for r in data.get("workflow_runs", [])
                    if r.get("event") == "workflow_dispatch"
                    and r.get("created_at", "") >= earliest_s
                    and r.get("id") not in self._seen_run_ids]
            if runs:
                run = max(runs, key=lambda r: r.get("created_at", ""))
                self._seen_run_ids.add(run["id"])
                return run
            if time.monotonic() >= deadline:
                raise ActionsError(
                    f"no {self.workflow} run appeared after dispatch; "
                    "check the workflow exists on the dispatched ref"
                )
            time.sleep(poll_interval_s)

    def wait(self, run_id: int, poll_interval_s: int = POLL_INTERVAL_S,
             timeout_s: int = POLL_TIMEOUT_S) -> dict:
        """Poll one workflow run until completed; returns the run record."""
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                run = self._api("GET", f"/repos/{self.repo}/actions/runs/{run_id}")
            except _TRANSIENT:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(poll_interval_s)
                continue
            if run.get("status") == "completed":
                return run
            if time.monotonic() >= deadline:
                raise ActionsError(
                    f"workflow run {run_id} did not complete within {timeout_s}s"
                )
            time.sleep(poll_interval_s)

    def download_artifact(self, run_id: int, name: str, dest_dir: str | Path) -> Path:
        """Download and unzip one artifact into dest_dir. Returns the dir.

        Transient network failures (disconnect, timeout, truncated zip)
        retry the idempotent GETs with exponential backoff, up to
        DOWNLOAD_ATTEMPTS tries; each retry re-lists, so the zip endpoint
        issues a fresh signed redirect. ActionsError (HTTP status,
        missing artifact) propagates immediately.
        """
        dest = Path(dest_dir)
        last_exc: Exception | None = None
        for attempt in range(DOWNLOAD_ATTEMPTS):
            try:
                data = self._api(
                    "GET", f"/repos/{self.repo}/actions/runs/{run_id}/artifacts")
                artifact = next(
                    (a for a in data.get("artifacts", [])
                     if a.get("name") == name), None)
                if artifact is None:
                    raise ActionsError(
                        f"artifact {name!r} not found on workflow run {run_id}")
                blob = self._api_bytes(
                    f"/repos/{self.repo}/actions/artifacts/{artifact['id']}/zip")
                dest.mkdir(parents=True, exist_ok=True)
                tmp_zip = dest / "_artifact.zip"
                tmp_zip.write_bytes(blob)
                try:
                    with zipfile.ZipFile(tmp_zip) as zf:
                        zf.extractall(dest)
                finally:
                    tmp_zip.unlink(missing_ok=True)
                return dest
            except (*_TRANSIENT, zipfile.BadZipFile) as exc:
                last_exc = exc
                if attempt + 1 < DOWNLOAD_ATTEMPTS:
                    # Cap backoff: blob-host stalls lasted minutes in
                    # v2 pilot round 3 (three rounds lost 2026-12-18);
                    # more attempts at capped spacing outlasts a stall
                    # without sleeping exponentially forever.
                    time.sleep(min(60, DOWNLOAD_BACKOFF_S * 2 ** attempt))
        raise ActionsError(
            f"artifact {name!r} download failed after {DOWNLOAD_ATTEMPTS} "
            f"attempts: {type(last_exc).__name__}: {last_exc}") from last_exc

    def execute_task(self, task, run_id: str, attempt_no: int,
                     memory_view=(), poll_interval_s: int = POLL_INTERVAL_S,
                     timeout_s: int = POLL_TIMEOUT_S,
                     repro_code: str | None = None) -> Attempt:
        """Dispatch one attempt on Actions and return it as an Attempt.

        The attempt passes exactly when the downloaded result.json says
        the bug reproduced; the evaluator re-checks the signature in the
        log, so a bad artifact can never fake a pass.
        """
        started = time.monotonic()
        since = datetime.now(timezone.utc)
        self.dispatch(task.id, run_id, attempt_no, repro_code=repro_code)
        run = self.find_run(since)
        finished = self.wait(run["id"], poll_interval_s, timeout_s)
        name = artifact_name(run_id, task.id, attempt_no)
        with TemporaryDirectory(prefix="loop-harness-actions-") as tmp:
            artifact_dir = self.download_artifact(run["id"], name, tmp)
            result_file = artifact_dir / "result.json"
            log_file = artifact_dir / "repro.log"
            if not result_file.exists():
                raise ActionsError(
                    f"artifact {name!r} has no result.json; "
                    "the workflow step may have failed before the check ran")
            result = json.loads(result_file.read_text())
            log = log_file.read_text() if log_file.exists() else ""
        reproduced = bool(result.get("reproduced"))
        view = list(memory_view)
        if attempt_no == 1 or not view:
            statement = (f"attempt {attempt_no}: dispatched GitHub Actions run "
                         f"{run['id']} for {task.id}")
        else:
            last = view[-1]
            statement = (
                f"attempt {attempt_no}: retry after "
                f"{last.failure_signature or 'no failure recorded'}; "
                f"dispatched GitHub Actions run {run['id']} for {task.id}"
            )
        created = finished.get("created_at") or ""
        updated = finished.get("updated_at") or ""
        try:
            wall = (datetime.fromisoformat(updated.replace("Z", "+00:00"))
                    - datetime.fromisoformat(created.replace("Z", "+00:00"))).total_seconds()
        except ValueError:
            wall = time.monotonic() - started
        return Attempt(
            task_id=task.id,
            attempt_no=attempt_no,
            exit_code=0 if reproduced else 1,
            stdout=_truncate_log(log),
            stderr="",
            wall_time_s=max(wall, 0.0),
            statement=statement,
            memory_seen=len(view),
        )
