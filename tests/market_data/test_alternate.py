from urllib.parse import parse_qs, urlsplit

import pytest

from market_data import alternate


@pytest.mark.parametrize("ticker", ["bj920047", "sh600519", "sz002594"])
def test_prices_uses_unadjusted_traded_closes(monkeypatch, ticker):
    def daily(url, **params):
        assert params["symbol"] == ticker
        assert params["scale"] == 240
        assert params["datalen"] > 150  # A past cut-off needs more than today's 150 bars.
        return [
            {"day": "2024-12-18", "close": "10.000", "volume": "200"},
            {"day": "2024-12-19", "close": "12.000", "volume": "300"},
            {"day": "2024-12-20", "close": "12.000", "volume": "0"},
            {"day": "2024-12-23", "close": "15.000", "volume": "400"},
            {"day": "2024-12-24", "close": "16.000", "volume": "500"},
        ]

    monkeypatch.setattr(alternate, "request_json", daily)
    monkeypatch.setattr(alternate, "search", lambda code: [{"code": code, "name": "测试证券"}])
    result = alternate.prices(ticker[2:], "2024-12-23", sessions=2)
    assert result["name"] == "测试证券"
    assert result["as_of"] == "2024-12-23"
    assert [p["value"] for p in result["series"]] == [10, 12, 15]
    assert "+25.00%" in result["summary"] and "+50.00%" in result["summary"]
    url = urlsplit(result["sources"][0]["url"])
    assert url.hostname == "money.finance.sina.com.cn"
    assert parse_qs(url.query)["symbol"] == [ticker]


@pytest.mark.parametrize(
    "data", [None, [], [{"day": "bad"}], [{"day": "2024-12-20", "close": "nan", "volume": "10"}]]
)
def test_prices_rejects_empty_or_invalid_responses(monkeypatch, data):
    monkeypatch.setattr(alternate, "request_json", lambda *args, **kwargs: data)
    monkeypatch.setattr(alternate, "search", lambda code: [{"code": code, "name": "测试证券"}])
    with pytest.raises(ValueError):
        alternate.prices("920047")


def test_prices_never_borrows_a_different_name(monkeypatch):
    monkeypatch.setattr(alternate, "search", lambda code: [{"code": "920048", "name": "其他"}])
    monkeypatch.setattr(
        alternate,
        "request_json",
        lambda *args, **kwargs: [
            {"day": "2024-12-20", "close": "12.000", "volume": "100"},
        ],
    )
    with pytest.raises(ValueError):
        alternate.prices("920047")
