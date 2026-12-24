"""Check the public entry point and the adapter boundaries after moving the modules."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_entrypoint_runs_from_another_directory(tmp_path):
    entry = ROOT / "main.py"
    assert entry.is_file()
    result = subprocess.run(
        [sys.executable, str(entry), "ask", "002594", "A/H 溢价和销量", "--offline", "--json"],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
        env={**os.environ, "STOCK_AGENT_DB": str(tmp_path / "test.sqlite3")},
    )
    data = json.loads(result.stdout)
    assert data["status"] == "ok"
    assert [row["tool"] for row in data["cards"]] == ["premium", "sales"]


def test_snapshot_is_independent_of_archived_code():
    root = ROOT / "market_data" / "snapshots" / "byd"
    for name in ("market.csv", "sales.csv", "company.json"):
        assert (root / name).is_file()
    from market_data import byd

    assert byd.DATA == root


def test_default_db_path(tmp_path, monkeypatch):
    from agent.research import make_research
    from infrastructure import config

    monkeypatch.delenv("STOCK_AGENT_DB", raising=False)
    monkeypatch.setattr(config, "ROOT", tmp_path)
    assert make_research(use_model=False).store.path == tmp_path / "var" / "research.sqlite3"
