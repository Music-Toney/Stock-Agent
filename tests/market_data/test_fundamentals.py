"""Offline regression checks using fields captured from Eastmoney RPT_LICO_FN_CPD."""

import httpx
import pytest

from market_data.fundamentals import get_fundamentals

# https://data.eastmoney.com/bbsj/002594.html
# Actual quarterly and annual figures, in yuan. Deliberately out of order.
REPORTS = [
    {
        "SECURITY_CODE": "002594",
        "SECUCODE": "002594.SZ",
        "SECURITY_NAME_ABBR": "比亚迪",
        "REPORTDATE": "2024-12-31 00:00:00",
        "NOTICE_DATE": "2025-03-25 00:00:00",
        "TOTAL_OPERATE_INCOME": 777102455000,
        "PARENT_NETPROFIT": 40254346000,
        "YSTZ": 29.0192006296,
        "SJLTZ": 34,
    },
    {
        "SECURITY_CODE": "002594",
        "SECUCODE": "002594.SZ",
        "SECURITY_NAME_ABBR": "比亚迪",
        "REPORTDATE": "2025-03-31 00:00:00",
        "NOTICE_DATE": "2025-04-26 00:00:00",
        "TOTAL_OPERATE_INCOME": 170360448000,
        "PARENT_NETPROFIT": 9154985000,
        "YSTZ": 36.3490097119,
        "SJLTZ": 100.38,
    },
    {
        "SECURITY_CODE": "002594",
        "SECUCODE": "002594.SZ",
        "SECURITY_NAME_ABBR": "比亚迪",
        "REPORTDATE": "2024-03-31 00:00:00",
        "NOTICE_DATE": "2024-04-30 00:00:00",
        "TOTAL_OPERATE_INCOME": 124944397000,
        "PARENT_NETPROFIT": 4568793000,
        "YSTZ": 3.969914093,
        "SJLTZ": 10.62,
    },
]


def respond(monkeypatch, rows):
    def fetch(url, *, params, timeout):
        assert params["reportName"] == "RPT_LICO_FN_CPD"
        assert "NOTICE_DATE" in params["filter"]
        assert 0 < timeout <= 6
        request = httpx.Request("GET", url, params=params)
        return httpx.Response(
            200, json={"success": True, "result": {"data": rows}}, request=request
        )

    monkeypatch.setattr(httpx, "get", fetch)


def test_observes_disclosure_day_and_compares_only_matching_periods(monkeypatch):
    respond(monkeypatch, REPORTS)
    previous = get_fundamentals("002594", "2025-04-25")
    assert previous["as_of"] == "2024-12-31"
    assert "2025-03-25" in previous["summary"]
    assert "2025-03-31" not in str(previous["series"])

    result = get_fundamentals("002594", "2025-04-26")
    assert result["name"] == "比亚迪"
    assert result["as_of"] == "2025-03-31"
    for text in ("2025-04-26", "1703.60亿元", "91.55亿元", "36.35%", "100.38%"):
        assert text in result["summary"]
    assert result["unit"] == "亿元"
    assert "归母净利润" in result["series_label"]
    assert [p["date"] for p in result["series"]] == ["2024-03-31", "2025-03-31"]
    assert [p["value"] for p in result["series"]] == pytest.approx([45.68793, 91.54985])
    assert any("重述" in note for note in result["notes"])
    assert result["sources"][0]["url"] == "https://data.eastmoney.com/bbsj/002594.html"


def test_missing_growth_is_not_reported_as_zero(monkeypatch):
    row = REPORTS[1].copy()
    del row["SJLTZ"]
    respond(monkeypatch, [row])
    result = get_fundamentals("002594", "2025-04-26")
    assert "暂无" in result["summary"]
    assert "0.00%" not in result["summary"]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [REPORTS[1]],
        [dict(REPORTS[0], PARENT_NETPROFIT=None)],
        [dict(REPORTS[0], TOTAL_OPERATE_INCOME="NaN")],
        [dict(REPORTS[0], NOTICE_DATE=None)],
    ],
)
def test_missing_or_unreleased_financials_fail(monkeypatch, rows):
    respond(monkeypatch, rows)
    with pytest.raises(ValueError):
        get_fundamentals("002594", "2025-04-25")


def test_wrong_security_is_never_used(monkeypatch):
    respond(monkeypatch, REPORTS)
    with pytest.raises(ValueError):
        get_fundamentals("600519", "2025-04-26")


def test_invalid_inputs_are_rejected_offline(monkeypatch):
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: pytest.fail("unexpected request"))
    for code, cutoff in [("600519.SH", None), ("600519", "2025-02-29"), ("600519", "2099-01-01")]:
        with pytest.raises(ValueError):
            get_fundamentals(code, cutoff)


def test_unavailable_source_raises_value_error(monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx, "get", timeout)
    with pytest.raises(ValueError, match="东方财富"):
        get_fundamentals("920047")


def test_beijing_small_negative_profit_uses_ten_thousand_yuan(monkeypatch):
    # https://data.eastmoney.com/bbsj/920047.html
    respond(
        monkeypatch,
        [
            {
                "SECURITY_CODE": "920047",
                "SECUCODE": "920047.BJ",
                "SECURITY_NAME_ABBR": "诺思兰德",
                "REPORTDATE": "2025-03-31 00:00:00",
                "NOTICE_DATE": "2025-04-23 00:00:00",
                "TOTAL_OPERATE_INCOME": 16420451.13,
                "PARENT_NETPROFIT": -7716806.44,
                "YSTZ": 1.8541956952,
                "SJLTZ": 37.0072408528,
            }
        ],
    )
    result = get_fundamentals("920047", "2025-04-23")
    assert result["name"] == "诺思兰德"
    assert "归母净利润-771.68万元，同比+37.01%" in result["summary"]
    assert result["series"] == []
