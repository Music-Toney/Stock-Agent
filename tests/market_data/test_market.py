from datetime import datetime

import pytest


def test_close_cutoff_uses_china_time_and_does_not_include_intraday():
    from market_data.market import cutoff

    assert cutoff(None, datetime.fromisoformat("2026-12-24T06:49:00+00:00")) == "2026-12-23"
    assert cutoff(None, datetime.fromisoformat("2026-12-24T16:30:00+08:00")) == "2026-12-24"
    assert cutoff("2026-09-01", datetime.fromisoformat("2026-12-24T16:00:00+08:00")) == "2026-09-01"


def test_six_digit_ticker_and_exchange():
    from market_data.market import symbol

    assert [symbol(c) for c in ("600519", "000001", "300750", "688981", "920047")] == [
        "sh600519",
        "sz000001",
        "sz300750",
        "sh688981",
        "bj920047",
    ]
    for code in ("12", "00700", "399001", "510300", "600519/", "600519\n", "012345"):
        with pytest.raises(ValueError):
            symbol(code)


def test_market_prices_filter_zero_volume_and_future(monkeypatch):
    from market_data import market

    payload = {
        "code": 0,
        "data": {
            "sh600519": {
                "qt": {"sh600519": ["1", "贵州茅台", "600519"]},
                "day": [
                    ["2026-11-01", "9", "10", "11", "9", "50"],
                    ["2026-11-02", "8", "8", "8", "8", "0"],
                    ["2026-11-03", "10", "11", "11", "10", "51"],
                    ["2026-11-05", "11", "12", "13", "11", "51"],
                ],
            }
        },
    }
    monkeypatch.setattr(market, "request_json", lambda *a, **kw: payload)
    card = market.prices("600519", "2026-11-03", 5)
    assert card["as_of"] == "2026-11-03" and card["name"] == "贵州茅台"
    assert "+10.00%" in card["summary"] and len(card["series"]) == 2
    assert card["series"][-1] == {"date": "2026-11-03", "value": 11.0}
    assert "不足" in str(card["notes"])
    payload["data"]["sh600519"]["day"][0][2] = "nan"
    with pytest.raises(ValueError):
        market.prices("600519", "2026-11-03", 5)


def test_announcement_provenance_and_time(monkeypatch):
    from market_data import market

    entry = {
        "title": "测试公告",
        "notice_date": "2026-11-03 00:00:00",
        "art_code": "AN20261101123",
        "codes": [{"stock_code": "600519", "short_name": "贵州茅台"}],
    }
    data = [
        entry,
        dict(entry, notice_date="2027-01-01"),
        dict(entry, codes=[{"stock_code": "600001"}]),
        dict(entry, art_code="../123"),
    ]
    monkeypatch.setattr(market, "request_json", lambda *a, **kw: {"data": {"list": data}})
    card = market.announcements("600519", "2026-11-10")
    assert len(card["sources"]) == 1 and "AN20261101123" in card["sources"][0]["url"]
    assert card["as_of"] == "2026-11-03"
    with pytest.raises(ValueError):
        market.announcements("600519", "2026-10-01")


def test_search_filters_non_mainland_equities(monkeypatch):
    from market_data import market

    rows = [
        {"Code": "002594", "Name": "比亚迪", "SecurityTypeName": "深A"},
        {"Code": "00285", "Name": "比亚迪电子", "SecurityTypeName": "港股"},
        {"Code": "000001", "Name": "上证指数", "SecurityTypeName": "指数"},
    ]
    monkeypatch.setattr(
        market, "request_json", lambda *a, **kw: {"QuotationCodeTable": {"Data": rows}}
    )
    assert market.search("比亚迪") == [{"code": "002594", "name": "比亚迪"}]
