"""Shared research service for the CLI and the web application."""

from datetime import datetime
from uuid import uuid4

from infrastructure import config
from infrastructure.model import ChatModel, ModelError
from infrastructure.store import Store
from market_data import market

from . import workflow
from .query import Query
from .session import Session


class Research:
    def __init__(self, db, model: ChatModel | None = None):
        self.store = Store(db)
        self.model = model

    def run(self, query: Query):
        report = {
            **query.model_dump(),
            "id": uuid4().hex,
            "created_at": datetime.now(market.CHINA).isoformat(timespec="seconds"),
            "name": "比亚迪" if query.code == "002594" else query.code,
            "model_name": getattr(self.model, "model", None) if query.mode == "model" else None,
            "analysis": None,
            "cards": [],
            "trace": [],
            "warnings": [],
        }
        session = Session(self.store, query, report)
        if query.mode == "model" and self.model is None:
            raise ValueError("请先配置模型地址与名称，或使用本地模式。")
        try:
            if query.mode == "model":
                workflow.run_model(session, self.model)
            else:
                workflow.run_local(session)
        except ModelError as exc:
            report["warnings"].append(str(exc))
        if query.mode == "model" and not report["analysis"]:
            report["warnings"].append("没有取得带有效引用的模型解读。已保留成功查询的证据。")
        report["status"] = (
            "unavailable" if not report["cards"] else "partial" if report["warnings"] else "ok"
        )
        self.store.save(report)
        return report


def make_research(use_model=True):
    env = config.load_env()
    return Research(config.database_path(env), config.load_model(env) if use_model else None)
