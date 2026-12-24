import json

import pytest

from market_data import byd


def test_premium_matches_tracker_reference_week():
    friday = byd.get_premium("2026-12-11")
    assert friday["as_of"] == "2026-12-11"
    assert "52.53%" in friday["summary"] and "98.63%" in friday["summary"]
    assert "505/512" in "".join(friday["notes"])
    assert len(friday["series"]) == 120
    assert friday["series"][-1]["value"] == pytest.approx(100 * (73.36 / (56.15 * 0.85653) - 1))
    assert byd.get_premium("2026-12-13")["as_of"] == "2026-12-11"
    monday = byd.get_premium("2026-12-14")
    assert monday["as_of"] == "2026-12-14"
    assert "2026-12-11" in "".join(monday["notes"])


def test_premium_adjusts_only_mismatched_split_dates():
    points = {p["date"]: p["value"] for p in byd.get_premium("2025-07-29")["series"]}
    for day, a, h, fx in [
        ("2025-06-09", 348.14, 396.6, 0.91566),
        ("2025-06-10", 353.13 / 3, 135.6, 0.91537),
        ("2025-07-28", 337 / 3, 128.1, 0.91051),
        ("2025-07-29", 111.42, 128.3, 0.91102),
    ]:
        assert points[day] == pytest.approx(100 * (a / (h * fx) - 1))


def test_sales_observes_disclosure_day_and_uses_monthly_comparisons():
    assert byd.get_sales("2026-12-01")["as_of"] == "2026-10"
    result = byd.get_sales("2026-12-02")
    assert result["as_of"] == "2026-11"
    assert len(result["series"]) == 24
    assert result["series"][-1] == {"date": "2026-11", "value": 500170}
    assert all(x in result["summary"] for x in ("500,170", "+4.16%", "+2.04%"))
    assert {"label": "出口新能源汽车", "value": "172,834 辆"} in result["metrics"]
    assert any("1225701659.PDF" in s["url"] for s in result["sources"])
    assert byd.get_sales("2026-11-02")["as_of"] == "2026-10"


def test_sales_with_no_timestamp_discloses_uncertainty():
    assert byd.get_sales("2026-08-01")["as_of"] == "2026-06"
    result = byd.get_sales("2026-08-02")
    assert result["as_of"] == "2026-07"
    assert "文件名" in "".join(result["notes"])
    assert "海外销售新能源汽车" in str(byd.get_sales("2025-07-01")["metrics"])


def test_financial_uses_only_published_report():
    with pytest.raises(ValueError):
        byd.get_financial("2026-10-29")
    report = byd.get_financial("2026-10-30")
    assert report["as_of"] == "2026-10-30"
    assert "100.20" in report["summary"] and "223.45" in report["summary"]
    assert report["series"] == []


def test_tools_return_serializable_results_and_reject_invalid_cutoffs():
    for tool in (byd.get_premium, byd.get_sales, byd.get_financial):
        result = tool()
        json.dumps(result, allow_nan=False)
        for key in ("title", "summary", "as_of", "series_label", "unit"):
            assert isinstance(result[key], str)
        assert result["metrics"] and result["sources"]
        assert all(isinstance(note, str) for note in result["notes"])
        days = [p["date"] for p in result["series"]]
        assert days == sorted(set(days))
        for invalid in ("2000-01-01", "2026-02-29", "20260115", "", "2026-01-01T10:00"):
            with pytest.raises(ValueError):
                tool(invalid)


def test_partial_cache_errors_are_value_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(byd, "DATA", tmp_path)
    (tmp_path / "company.json").write_text("{}", encoding="utf-8")
    (tmp_path / "sales.csv").write_text("month,total\n2025-10,7\n", encoding="utf-8")
    for tool in (byd.get_premium, byd.get_sales, byd.get_financial):
        with pytest.raises(ValueError):
            tool()
