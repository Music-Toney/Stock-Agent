import httpx
import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def api(tmp_path):
    from agent.research import Research
    from web.app import create_app

    transport = httpx.ASGITransport(app=create_app(Research(tmp_path / "app.db")))
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        yield client


@pytest.mark.anyio
async def test_api_history_export_and_web_assets(api):
    page = await api.get("/")
    assert page.status_code == 200 and "Stock Agent" in page.text
    for path in ("app.js", "style.css", "chart.js"):
        assert (await api.get("/static/" + path)).status_code == 200
    assert (await api.get("/api/info")).json()["model"] is None
    data = (
        await api.post(
            "/api/research", json={"offline": True, "code": "002594", "question": "A/H 价差和销量"}
        )
    ).json()
    assert data["status"] == "ok"
    url = "/api/history/" + data["id"]
    assert (await api.get(url)).json() == data and (await api.get("/api/history")).json()[0][
        "id"
    ] == data["id"]
    exported = await api.get(url + "/report.md")
    assert (
        "比亚迪" in exported.text and "market.csv" in exported.text and "附件" not in exported.text
    )
    assert "attachment" in exported.headers["content-disposition"]
    assert (await api.get("/api/history/notfound")).status_code == 404


@pytest.mark.anyio
async def test_scope_and_private_files(api):
    assert (await api.post("/api/research", json={"code": "123"})).status_code == 422
    assert (
        await api.post("/api/research", json={"code": "600519", "mode": "model"})
    ).status_code == 400
    assert (
        await api.post(
            "/api/research",
            json={"code": "002594"},
            headers={"origin": "https://untrusted.example"},
        )
    ).status_code == 403
    assert (await api.get("/api/info", headers={"host": "untrusted.example"})).status_code == 400
    assert (await api.get("/byd_tracker/data/market.csv")).text.startswith("date,a,h")
    for url in (
        "/expenditure/",
        "/.env",
        "/reports/2026-12-22/report.html",
        "/byd_tracker/update_byd.py",
    ):
        assert (await api.get(url)).status_code == 404


def test_cli_and_config(tmp_path, monkeypatch, capsys):
    from agent.research import make_research
    from main import main

    monkeypatch.setenv("STOCK_AGENT_DB", str(tmp_path / "cli.db"))
    monkeypatch.setenv("STOCK_AGENT_MODEL", "demo")
    monkeypatch.setenv("STOCK_AGENT_BASE_URL", "https://example.org/v1/")
    monkeypatch.setenv("STOCK_AGENT_API_KEY", "test-secret")
    assert make_research().model.endpoint == "https://example.org/v1/chat/completions"
    assert main(["ask", "002594", "溢价", "--offline"]) == 0
    result = capsys.readouterr().out
    assert "溢价" in result and "test-secret" not in result


@pytest.mark.anyio
async def test_model_config_changes_without_restart(tmp_path, monkeypatch):
    from infrastructure import config
    from web.app import create_app

    monkeypatch.setattr(config, "ROOT", tmp_path)
    for option in ("BASE_URL", "MODEL", "API_KEY", "DB"):
        monkeypatch.delenv("STOCK_AGENT_" + option, raising=False)
    transport = httpx.ASGITransport(app=create_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        assert (await client.get("/api/info")).json()["model"] is None
        (tmp_path / ".env").write_text(
            "STOCK_AGENT_BASE_URL=https://example.org/v1\nSTOCK_AGENT_MODEL=test-model\nSTOCK_AGENT_API_KEY=fake-key\n"
        )
        info = await client.get("/api/info")
        assert info.json()["model"] == "test-model"
        assert "fake-key" not in info.text
        (tmp_path / ".env").write_text(
            "STOCK_AGENT_BASE_URL=http://example.org\nSTOCK_AGENT_MODEL=broken\n"
        )
        assert (await client.get("/api/info")).json()["model"] is None
        assert (
            await client.post("/api/research", json={"code": "002594", "offline": True})
        ).status_code == 200
