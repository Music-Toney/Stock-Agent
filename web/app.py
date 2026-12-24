"""Local-only HTTP interface. Neither secrets nor arbitrary files are served."""

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi import Query as Param
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from agent.report import markdown
from agent.research import Query, Research, make_research
from infrastructure.config import load_env, load_model
from infrastructure.model import ModelError
from market_data import byd, market

STATIC = Path(__file__).with_name("static")


def create_app(research=None):
    agent = research or make_research(use_model=False)

    def current_model():
        return research.model if research is not None else load_model(load_env())

    app = FastAPI(title="Stock Agent", version="0.1.0", redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and origin != str(request.base_url).rstrip("/"):
            return PlainTextResponse("仅支持同源访问", status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/info")
    def info():
        try:
            model = current_model()
        except ModelError:
            model = None
        return {
            "model": model.model if model else None,
            "today": datetime.now(market.CHINA).date().isoformat(),
        }

    @app.get("/api/search")
    def search(q: str = Param(min_length=1, max_length=30)):
        try:
            return market.search(q.strip())
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(502, "名称检索暂不可用，请直接输入六位代码。") from exc

    @app.post("/api/research")
    def run(query: Query):
        try:
            if query.mode == "model" and research is None:
                return Research(agent.store.path, current_model()).run(query)
            return agent.run(query)
        except (ValueError, ModelError) as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/history")
    def history():
        return agent.store.recent()

    @app.get("/api/history/{report_id}")
    def read(report_id: str):
        report = agent.store.get(report_id)
        if report is None:
            raise HTTPException(404, "没有找到这份研究。")
        return report

    @app.get("/api/history/{report_id}/report.md")
    def download(report_id: str):
        r = read(report_id)
        filename = f"{r['code']}-{r['created_at'][:10]}-{r['id'][:6]}.md"
        return PlainTextResponse(
            markdown(r),
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.get("/byd_tracker/data/{filename}", include_in_schema=False)
    def local_data(filename: str):
        if filename not in {"market.csv", "company.json", "sales.csv"}:
            raise HTTPException(404)
        return FileResponse(byd.DATA / filename, filename=filename)

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
