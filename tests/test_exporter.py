import json

import pyarrow.parquet as pq
from typer.testing import CliRunner

from main import app

runner = CliRunner()


def test_end_to_end_mock_pipeline(tmp_path, monkeypatch):
    monkeypatch.setenv("RSB_DATA_DIR", str(tmp_path))
    for args in (["run", "--mock", "--limit", "4"], ["report"], ["export-hf"]):
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output

    # 4 targets x 4 vendors
    lines = (tmp_path / "raw_runs.jsonl").read_text().splitlines()
    assert len(lines) == 16
    first = json.loads(lines[0])
    assert first["run_id"] and first["timestamp_utc"] and first["is_mock"] is True

    bench = json.loads((tmp_path / "benchmarks.json").read_text())
    assert bench["contains_mock_data"] is True
    assert bench["pricing_snapshot_date"] == "2026-12-17"
    assert set(bench["vendors"]) == {"scraperapi", "zenrows", "firecrawl", "apify"}

    hf = tmp_path / "hf_export"
    table = pq.read_table(hf / "benchmarks.parquet")
    assert table.num_rows == 16
    assert {"vendor", "validation_status", "billed_usd"} <= set(table.column_names)
    assert "body_excerpt" not in table.column_names
    assert (hf / "summary.csv").read_text().startswith("vendor,tier,profile")
    card = (hf / "README.md").read_text()
    assert card.startswith("---\n") and "https://scrape-bench-site.oakbytelabs.workers.dev" in card and "synthetic mock data" in card


def test_mock_run_exercises_fake_200_and_billed_failures(tmp_path, monkeypatch):
    monkeypatch.setenv("RSB_DATA_DIR", str(tmp_path))
    assert runner.invoke(app, ["run", "--mock", "--tier", "tier_3_cloudflare", "--profile", "basic"]).exit_code == 0
    recs = [json.loads(l) for l in (tmp_path / "raw_runs.jsonl").read_text().splitlines()]
    statuses = {r["validation_status"] for r in recs}
    assert "HTTP_ERROR" in statuses  # mock CF basic -> 403 + billed
    assert all(r["billed_credits"] is not None or r["billed_usd_direct"] is not None for r in recs)


def test_resume_skips_finished_combos(tmp_path, monkeypatch):
    monkeypatch.setenv("RSB_DATA_DIR", str(tmp_path))
    runner.invoke(app, ["run", "--mock", "--limit", "2"])
    runner.invoke(app, ["run", "--mock", "--limit", "2", "--resume"])
    assert len((tmp_path / "raw_runs.jsonl").read_text().splitlines()) == 8


def test_report_without_data_fails_cleanly(tmp_path, monkeypatch):
    monkeypatch.setenv("RSB_DATA_DIR", str(tmp_path))
    assert runner.invoke(app, ["report"]).exit_code == 1
