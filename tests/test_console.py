"""Tests for the test console: HTTP surface, input validation, live runs.

The server is started on an ephemeral loopback port against tmp dirs; the
trivial task set is copied in so a real run can be launched and watched.
"""

import http.client
import json
import shutil
import threading
import time
from pathlib import Path

import pytest

from loop_harness.console import check_host, make_server, validate_config

TRIVIAL = Path(__file__).parent.parent / "task_sets" / "trivial-v1.json"


@pytest.fixture()
def console(tmp_path):
    task_sets_dir = tmp_path / "task_sets"
    task_sets_dir.mkdir()
    shutil.copy(TRIVIAL, task_sets_dir / "trivial-v1.json")
    server = make_server("127.0.0.1", 0, tmp_path / "runs", task_sets_dir)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, tmp_path
    server.shutdown()
    server.server_close()


def request(server, method, path, body=None):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    headers = {}
    payload = None
    if body is not None:
        payload = body if isinstance(body, str) else json.dumps(body)
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"_raw": raw.decode(errors="replace")}
    return resp.status, data, raw


def test_index_serves_console_page(console):
    server, _ = console
    status, _, raw = request(server, "GET", "/")
    assert status == 200
    text = raw.decode()
    assert "Loop Harness" in text
    assert 'id="run-form"' in text
    assert 'id="compare"' in text


def test_task_sets_lists_trivial(console):
    server, _ = console
    status, data, _ = request(server, "GET", "/api/task-sets")
    assert status == 200
    sets = data["task_sets"]
    assert len(sets) == 1
    assert sets[0]["name"] == "trivial-v1"
    assert sets[0]["version"] == "trivial-v1"
    assert [t["id"] for t in sets[0]["tasks"]] == ["trivial-echo", "trivial-fail"]


def test_unknown_route_404(console):
    server, _ = console
    status, data, _ = request(server, "GET", "/nope")
    assert status == 404
    assert "error" in data


def test_launch_run_and_watch_it_live(console):
    server, tmp_path = console
    status, data, _ = request(server, "POST", "/api/runs", {
        "task_set": "trivial-v1",
        "config": {"experiment": 1},
    })
    assert status == 202
    run_id = data["run_id"]
    assert len(run_id) == 12

    # Poll the detail endpoint until the run finishes; rows must appear.
    detail = None
    for _ in range(50):
        status, detail, _ = request(server, "GET", f"/api/runs/{run_id}")
        assert status == 200
        if detail["status"] == "finished":
            break
        time.sleep(0.1)
    assert detail["status"] == "finished"
    assert detail["score"] == "1/2"
    assert len(detail["rows"]) == 2
    by_task = {r["task_id"]: r for r in detail["rows"]}
    assert by_task["trivial-echo"]["passed"] is True
    assert by_task["trivial-fail"]["passed"] is False
    assert by_task["trivial-fail"]["failure_signature"] == "exit_1:no-output"
    assert by_task["trivial-fail"]["judged"] is False

    # The run list and compare data agree with the detail.
    status, listing, _ = request(server, "GET", "/api/runs")
    assert status == 200
    assert len(listing["runs"]) == 1
    assert listing["runs"][0]["run_id"] == run_id
    assert listing["runs"][0]["score"] == "1/2"
    assert listing["runs"][0]["config"]["experiment"] == 1

    # The run landed on disk, same as the CLI path.
    summary = json.loads((tmp_path / "runs" / run_id / "summary.json").read_text())
    assert summary["score"] == "1/2"


def test_launch_rejects_unknown_task_set(console):
    server, _ = console
    status, data, _ = request(server, "POST", "/api/runs", {"task_set": "nope"})
    assert status == 400


def test_launch_rejects_path_traversal_task_set(console):
    server, _ = console
    for bad in ("../trivial-v1", "../../etc/passwd", "trivial-v1/../../etc/passwd"):
        status, _, _ = request(server, "POST", "/api/runs", {"task_set": bad})
        assert status == 400


def test_launch_rejects_bad_config(console):
    server, _ = console
    bad_configs = [
        {"experiment": 9},            # out of range
        {"experiment": 1.5},          # not an int
        {"experiment": True},         # bool is not an int here
        {"governor": "yes"},          # not a bool
        {"max_attempts_per_task": 0},  # below range
        {"max_attempts_per_task": 11},
        {"model": 42},                # not a string
        {"unknown_key": 1},           # unknown key
    ]
    for config in bad_configs:
        status, data, _ = request(server, "POST", "/api/runs",
                                  {"task_set": "trivial-v1", "config": config})
        assert status == 400, f"config {config} was accepted"
        assert "error" in data


def test_launch_rejects_malformed_json(console):
    server, _ = console
    status, data, _ = request(server, "POST", "/api/runs", "{not json")
    assert status == 400


def test_run_detail_rejects_bad_ids(console):
    server, _ = console
    status, _, _ = request(server, "GET", "/api/runs/not-a-run-id")
    assert status == 400  # malformed id
    status, _, _ = request(server, "GET", "/api/runs/0123456789ab")
    assert status == 404  # well-formed but absent
    status, _, _ = request(server, "GET", "/api/runs/..%2F..%2Fetc%2Fpasswd")
    assert status in (400, 404)


def test_validate_config_accepts_valid_and_normalizes_model():
    assert validate_config({"experiment": 3, "governor": True}) == {
        "experiment": 3, "governor": True}
    assert validate_config({"model": "  "}) == {"model": None}
    assert validate_config({}) == {}


def test_console_refuses_non_loopback_host(tmp_path):
    with pytest.raises(ValueError, match="loopback only"):
        make_server("0.0.0.0", 0, tmp_path / "runs", tmp_path / "task_sets")
    with pytest.raises(ValueError, match="loopback only"):
        check_host("192.168.1.1")


def test_validate_config_executor():
    assert validate_config({"executor": "actions"}) == {"executor": "actions"}
    with pytest.raises(ValueError, match="executor"):
        validate_config({"executor": "ec2"})
    with pytest.raises(ValueError, match="executor"):
        validate_config({"executor": 1})


def test_validate_config_actor_tier_and_meter():
    assert validate_config({"actor_tier": "strong"}) == {"actor_tier": "strong"}
    assert validate_config({"meter_visible": True}) == {"meter_visible": True}
    with pytest.raises(ValueError, match="actor_tier"):
        validate_config({"actor_tier": "frontier"})
    with pytest.raises(ValueError, match="meter_visible"):
        validate_config({"meter_visible": "yes"})
