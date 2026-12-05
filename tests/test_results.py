import json

from loop_harness.results import ResultRow, append_result, new_run_id, read_results, write_summary


def sample_row(run_id):
    return ResultRow(
        run_id=run_id,
        task_set_version="test-v1",
        config={"experiment": 1},
        task_id="t1",
        attempt_no=1,
        passed=True,
        exit_code=0,
        wall_time_s=0.5,
        timed_out=False,
    )


def test_append_and_read_back(tmp_path):
    run_id = new_run_id()
    append_result(tmp_path, run_id, sample_row(run_id))
    append_result(tmp_path, run_id, sample_row(run_id))
    rows = read_results(tmp_path, run_id)
    assert len(rows) == 2
    assert rows[0]["task_id"] == "t1"
    assert rows[0]["passed"] is True


def test_summary_counts_passes(tmp_path):
    run_id = new_run_id()
    rows = [sample_row(run_id), sample_row(run_id)]
    rows[1].task_id = "t2"  # two distinct tasks; score is per task, not per row
    rows[1].passed = False
    path = write_summary(tmp_path, run_id, "test-v1", {"experiment": 1}, rows)
    summary = json.loads(path.read_text())
    assert summary["score"] == "1/2"
    assert summary["tasks"] == 2
    assert summary["total_tokens"] is None  # no model calls, no invented numbers
    assert summary["total_cost_estimated"] is None


def test_summary_scores_per_task_not_per_row(tmp_path):
    # One task, two attempts, one pass: the task passed, so the score is 1/1
    # even though only one of the two rows passed.
    run_id = new_run_id()
    rows = [sample_row(run_id), sample_row(run_id)]
    rows[1].attempt_no = 2
    rows[1].passed = False
    path = write_summary(tmp_path, run_id, "test-v1", {"experiment": 2}, rows)
    summary = json.loads(path.read_text())
    assert summary["score"] == "1/1"
    assert summary["tasks"] == 1
    assert summary["attempts"] == 2


def test_read_missing_run_is_empty(tmp_path):
    assert read_results(tmp_path, "nope") == []
