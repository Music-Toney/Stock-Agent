import os
from pathlib import Path

from dotenv import dotenv_values

from .model import ChatModel

ROOT = Path(__file__).resolve().parents[1]


def load_env():
    return {**dotenv_values(ROOT / ".env", interpolate=False), **os.environ}


def load_model(env):
    base = (env.get("STOCK_AGENT_BASE_URL") or "").strip().rstrip("/")
    name = (env.get("STOCK_AGENT_MODEL") or "").strip()
    key = (env.get("STOCK_AGENT_API_KEY") or "").strip()
    model = None
    if base and name:
        endpoint = base if base.endswith("/chat/completions") else base + "/chat/completions"
        model = ChatModel(endpoint, name, key)
    return model


def database_path(env):
    return Path(env.get("STOCK_AGENT_DB") or ROOT / "var" / "research.sqlite3")
