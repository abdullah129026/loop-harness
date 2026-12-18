"""Tests for the GitHub Actions backend. No network: the transport is
stubbed with canned responses, and every request it receives is recorded.
"""

import io
import json
import urllib.request
import zipfile

import pytest

from loop_harness.actions import ActionsClient as Client
from loop_harness.actions import ActionsError, artifact_name
from loop_harness.actor import Attempt
from loop_harness.tasks import Task


def make_zip_bytes(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


class FakeTransport:
    """Canned GitHub API: records requests, answers from a script."""

    def __init__(self):
        self.requests = []
        self.runs_list = []
        self.run_detail = {"id": 42, "status": "completed",
                           "conclusion": "failure",
                           "created_at": "2026-12-07T10:00:00Z",
                           "updated_at": "2026-12-07T10:04:00Z"}
        self.artifacts = []
        self.artifact_zip = b""
        self.dispatch_status = 204

    def __call__(self, method, url, payload):
        self.requests.append((method, url, payload))
        if url.endswith("/dispatches"):
            return self.dispatch_status, b"{}", {}
        if "/workflow_runs" in url or url.endswith("/runs?per_page=20"):
            return 200, json.dumps({"workflow_runs": self.runs_list}).encode(), {}
        if url.endswith("/actions/runs/42"):
            return 200, json.dumps(self.run_detail).encode(), {}
        if url.endswith("/artifacts"):
            return 200, json.dumps({"artifacts": self.artifacts}).encode(), {}
        if url.endswith("/zip"):
            return 200, self.artifact_zip, {}
        return 404, json.dumps({"message": "not found"}).encode(), {}


def make_client(transport=None):
    return Client(token="token-never-logged", transport=transport or FakeTransport())


def make_task():
    return Task("pyflakes-744", "d", ["x"], meta={
        "error_signature": "AttributeError: 'Name' object has no attribute '_pyflakes_parent'",
    })


# -- client construction ----------------------------------------------------

def test_from_env_missing_token_names_the_variable():
    with pytest.raises(ActionsError, match="LOOP_HARNESS_GITHUB_TOKEN"):
        Client.from_env(env={})
    client = Client.from_env(env={"GITHUB_TOKEN": "t"})
    assert client.repo == "abdullah129026/loop-harness"


def test_empty_token_rejected():
    with pytest.raises(ActionsError, match="LOOP_HARNESS_GITHUB_TOKEN"):
        Client(token="")


# -- dispatch / find / wait ---------------------------------------------------

def test_dispatch_posts_workflow_dispatch_with_inputs():
    transport = FakeTransport()
    client = make_client(transport)
    client.dispatch("pyflakes-744", "run123", 2)
    method, url, payload = transport.requests[0]
    assert method == "POST"
    assert url.endswith("/repos/abdullah129026/loop-harness/actions/workflows/patchpilot-task.yml/dispatches")
    assert payload["ref"] == "main"
    assert payload["inputs"] == {
        "task_id": "pyflakes-744", "run_id": "run123", "attempt_no": "2",
        "task_set": "task_sets/patchpilot-v1.json"}


def test_dispatch_carries_configured_task_set():
    transport = FakeTransport()
    client = make_client(transport)
    client.task_set = "task_sets/patchpilot-v2-pyupgrade-pyflakes.json"
    client.dispatch("pyflakes-401", "run9", 1)
    _method, _url, payload = transport.requests[0]
    assert payload["inputs"]["task_set"] == \
        "task_sets/patchpilot-v2-pyupgrade-pyflakes.json"


def test_dispatch_failure_names_status_not_token():
    transport = FakeTransport()
    transport.dispatch_status = 403
    client = make_client(transport)
    with pytest.raises(ActionsError, match="403"):
        client.dispatch("pyflakes-744", "run123", 1)
    # The error text must never carry the token.
    try:
        client.dispatch("pyflakes-744", "run123", 1)
    except ActionsError as exc:
        assert "token-never-logged" not in str(exc)


def test_find_run_picks_newest_dispatch_after_since():
    from datetime import datetime, timezone
    transport = FakeTransport()
    transport.runs_list = [
        {"id": 1, "event": "workflow_dispatch", "created_at": "2026-12-07T09:00:00Z"},
        {"id": 2, "event": "push", "created_at": "2026-12-07T10:30:00Z"},
        {"id": 3, "event": "workflow_dispatch", "created_at": "2026-12-07T10:01:00Z"},
    ]
    client = make_client(transport)
    run = client.find_run(datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc))
    assert run["id"] == 3  # newest dispatch after 10:00, not the push run


def test_find_run_none_after_dispatch_is_an_error():
    from datetime import datetime, timezone
    client = make_client()
    with pytest.raises(ActionsError, match="no .* run appeared"):
        client.find_run(datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc),
                        timeout_s=0)


def test_find_run_retries_until_the_run_appears(monkeypatch):
    """GitHub can take seconds to list a run it just created; find_run
    waits instead of failing the dispatch (Day 7: this killed the first
    matrix run on its tenth task)."""
    from datetime import datetime, timezone
    transport = FakeTransport()
    transport.runs_list = [
        {"id": 9, "event": "workflow_dispatch", "created_at": "2026-12-07T10:01:00Z"},
    ]
    calls = {"n": 0}
    orig = transport

    def listing(method, url, payload):
        if url.endswith("/runs?per_page=20"):
            calls["n"] += 1
            if calls["n"] == 1:
                return 200, json.dumps({"workflow_runs": []}).encode(), {}
        return orig(method, url, payload)

    monkeypatch.setattr("time.sleep", lambda s: None)
    client = make_client(listing)
    run = client.find_run(datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc),
                          timeout_s=60)
    assert run["id"] == 9
    assert calls["n"] == 2


def test_find_run_tolerates_clock_skew():
    """GitHub's clock runs ~2s behind this machine's; a run stamped just
    before `since` is still the dispatch's own run."""
    from datetime import datetime, timezone
    transport = FakeTransport()
    transport.runs_list = [
        {"id": 5, "event": "workflow_dispatch", "created_at": "2026-12-07T09:59:50Z"},
    ]
    client = make_client(transport)
    run = client.find_run(datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc))
    assert run["id"] == 5


def test_find_run_skips_runs_already_consumed():
    """The skew margin looks back past `since`, so runs this client already
    found are tracked and never returned twice."""
    from datetime import datetime, timezone
    transport = FakeTransport()
    transport.runs_list = [
        {"id": 8, "event": "workflow_dispatch", "created_at": "2026-12-07T10:01:00Z"},
        {"id": 7, "event": "workflow_dispatch", "created_at": "2026-12-07T10:00:30Z"},
    ]
    client = make_client(transport)
    since = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    assert client.find_run(since)["id"] == 8
    assert client.find_run(since)["id"] == 7


def test_wait_polls_until_completed(monkeypatch):
    transport = FakeTransport()
    calls = {"n": 0}
    orig = transport

    def counting(method, url, payload):
        if url.endswith("/actions/runs/42"):
            calls["n"] += 1
            if calls["n"] < 3:
                return 200, json.dumps({"id": 42, "status": "in_progress"}).encode(), {}
        return orig(method, url, payload)

    monkeypatch.setattr("time.sleep", lambda s: None)
    client = make_client(counting)
    run = client.wait(42, poll_interval_s=0, timeout_s=60)
    assert run["status"] == "completed"
    assert calls["n"] == 3


# -- artifacts and the full attempt ------------------------------------------

def _ready_transport(reproduced=True, attempt_no=1):
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    # The run appears just after the dispatch, so its created_at is just
    # after the `since` timestamp execute_task records at dispatch time.
    created = (now + timedelta(seconds=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    transport = FakeTransport()
    transport.runs_list = [
        {"id": 42, "event": "workflow_dispatch", "created_at": created},
    ]
    transport.artifacts = [{"id": 7, "name": artifact_name("run123", "pyflakes-744", attempt_no)}]
    result = {"task_id": "pyflakes-744", "reproduced": reproduced, "exit_code": 1}
    log = ("Traceback...\nAttributeError: 'Name' object has no attribute "
           "'_pyflakes_parent'\n" if reproduced else "clean\n")
    transport.artifact_zip = make_zip_bytes({
        "result.json": json.dumps(result),
        "repro.log": log,
    })
    return transport


def test_execute_task_reproduced_is_exit_0_with_log(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    client = make_client(_ready_transport(reproduced=True))
    attempt = client.execute_task(make_task(), "run123", 1,
                                  poll_interval_s=0, timeout_s=60)
    assert isinstance(attempt, Attempt)
    assert attempt.exit_code == 0
    assert "AttributeError" in attempt.stdout
    assert attempt.wall_time_s == 240.0  # from run created/updated timestamps
    assert "GitHub Actions run 42" in attempt.statement
    assert attempt.memory_seen == 0


def test_execute_task_not_reproduced_is_exit_1(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    client = make_client(_ready_transport(reproduced=False))
    attempt = client.execute_task(make_task(), "run123", 1,
                                  poll_interval_s=0, timeout_s=60)
    assert attempt.exit_code == 1
    assert attempt.stdout == "clean\n"


def test_execute_task_retry_statement_names_last_failure(monkeypatch):
    from loop_harness.memory import MemoryEntry
    monkeypatch.setattr("time.sleep", lambda s: None)
    client = make_client(_ready_transport(reproduced=True, attempt_no=2))
    view = [MemoryEntry(run_id="r", task_id="pyflakes-744", attempt_no=1,
                        tried="x", evidence="e",
                        failure_signature="exit_1:repro-not-observed",
                        tokens=None, wall_time_s=1.0, cost_estimated=None,
                        seq=1, prev_hash="0" * 64, entry_hash="1" * 64)]
    attempt = client.execute_task(make_task(), "run123", 2, memory_view=view,
                                  poll_interval_s=0, timeout_s=60)
    assert attempt.memory_seen == 1
    assert "retry after exit_1:repro-not-observed" in attempt.statement


def test_execute_task_missing_result_json_is_an_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    transport = _ready_transport(reproduced=True)
    transport.artifact_zip = make_zip_bytes({"repro.log": "x\n"})
    client = make_client(transport)
    with pytest.raises(ActionsError, match="no result.json"):
        client.execute_task(make_task(), "run123", 1,
                            poll_interval_s=0, timeout_s=60)


def test_download_artifact_missing_name_is_an_error():
    transport = FakeTransport()
    transport.artifacts = [{"id": 7, "name": "something-else"}]
    client = make_client(transport)
    with pytest.raises(ActionsError, match="not found"):
        client.download_artifact(42, "repro-run123-pyflakes-744-1", "/tmp/x")


def test_download_artifact_retries_disconnects_then_succeeds(monkeypatch, tmp_path):
    """2026-12-18: RemoteDisconnected on the artifact zip GET killed whole
    runs after model tokens were spent. The GET is idempotent, so the
    download retries with backoff instead of crashing the experiment."""
    import http.client
    monkeypatch.setattr("time.sleep", lambda s: None)
    transport = _ready_transport(reproduced=True)
    orig = transport
    zip_calls = {"n": 0}

    def flaky(method, url, payload):
        if url.endswith("/zip"):
            zip_calls["n"] += 1
            if zip_calls["n"] < 3:
                raise http.client.RemoteDisconnected(
                    "Remote end closed connection without response")
        return orig(method, url, payload)

    client = make_client(flaky)
    dest = client.download_artifact(
        42, artifact_name("run123", "pyflakes-744", 1), tmp_path)
    assert zip_calls["n"] == 3
    assert (dest / "result.json").exists()


def test_download_artifact_persistent_disconnect_is_actions_error(monkeypatch, tmp_path):
    import http.client
    from loop_harness.actions import DOWNLOAD_ATTEMPTS
    monkeypatch.setattr("time.sleep", lambda s: None)
    transport = _ready_transport(reproduced=True)
    orig = transport
    zip_calls = {"n": 0}

    def dead(method, url, payload):
        if url.endswith("/zip"):
            zip_calls["n"] += 1
            raise http.client.RemoteDisconnected("closed")
        return orig(method, url, payload)

    client = make_client(dead)
    with pytest.raises(ActionsError, match="download failed after"):
        client.download_artifact(
            42, artifact_name("run123", "pyflakes-744", 1), tmp_path)
    assert zip_calls["n"] == DOWNLOAD_ATTEMPTS


def test_wait_tolerates_transient_poll_disconnect(monkeypatch):
    """A disconnect mid-poll is not a failed workflow run; wait keeps
    polling until its deadline instead of crashing the experiment."""
    import http.client
    monkeypatch.setattr("time.sleep", lambda s: None)
    transport = FakeTransport()
    orig = transport
    calls = {"n": 0}

    def flaky(method, url, payload):
        if url.endswith("/actions/runs/42"):
            calls["n"] += 1
            if calls["n"] == 1:
                raise http.client.RemoteDisconnected("closed")
        return orig(method, url, payload)

    client = make_client(flaky)
    run = client.wait(42, poll_interval_s=0, timeout_s=60)
    assert run["status"] == "completed"
    assert calls["n"] == 2


def test_default_transport_sets_socket_timeout(monkeypatch):
    """No timeout = a dead proxy connection hangs forever and no retry
    or poll deadline fires (batch 6 run 2, 2026-12-18)."""
    from loop_harness import actions
    seen = {}

    class FakeResp:
        status = 200
        headers = {}
        def read(self):
            return b"{}"
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    class FakeOpener:
        def open(self, req, timeout=None):
            seen["timeout"] = timeout
            return FakeResp()

    monkeypatch.setattr(urllib.request, "build_opener",
                        lambda *a, **k: FakeOpener())
    transport = actions._default_transport("t")
    status, _body, _headers = transport("GET", "https://api.github.com/x", None)
    assert status == 200
    assert seen["timeout"] == actions.TRANSPORT_TIMEOUT_S


def test_redirect_strips_authorization_cross_host_only():
    """Day 12 repair: artifact zip redirects api.github.com -> Azure blob;
    forwarding Authorization there earns a 401 from Azure."""
    from loop_harness.actions import StripAuthOnCrossHostRedirect
    handler = StripAuthOnCrossHostRedirect()
    req = urllib.request.Request("https://api.github.com/x.zip")
    req.add_header("Authorization", "Bearer secret")
    cross = handler.redirect_request(
        req, None, 302, "Found", {},
        "https://productionresultssa0.blob.core.windows.net/x.zip?sig=abc")
    assert not cross.has_header("Authorization")
    same = handler.redirect_request(
        req, None, 302, "Found", {}, "https://api.github.com/y.zip")
    assert same.has_header("Authorization")
