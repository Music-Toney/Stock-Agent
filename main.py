"""Run with python main.py serve or python main.py ask CODE QUESTION."""

import argparse
import json
import sys

from agent.report import markdown
from agent.research import Query, make_research
from infrastructure.model import ModelError


def main(argv=None):
    parser = argparse.ArgumentParser(prog="stock-agent", description="沪深京 A 股个股研究")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="启动本地工作台")
    serve.add_argument("--port", type=int, default=8765)
    ask = sub.add_parser("ask", help="研究一只股票")
    ask.add_argument("code")
    ask.add_argument("question", nargs="?", default="综合研究")
    ask.add_argument("--as-of", help="截止日 YYYY-MM-DD")
    group = ask.add_mutually_exclusive_group()
    group.add_argument("--offline", action="store_true", help="只读取本地数据")
    group.add_argument("--model", action="store_true", help="使用已配置的模型，可能产生费用")
    ask.add_argument("--json", action="store_true", help="输出结构化报告")
    opts = parser.parse_args(argv)
    try:
        if opts.command == "serve":
            import uvicorn

            from web.app import create_app

            uvicorn.run(create_app(), host="127.0.0.1", port=opts.port, proxy_headers=False)
            return 0
        app = make_research(use_model=opts.model)
        result = app.run(
            Query(
                code=opts.code,
                question=opts.question,
                as_of=opts.as_of,
                mode="model" if opts.model else "local",
                offline=opts.offline,
            )
        )
        print(json.dumps(result, ensure_ascii=False) if opts.json else markdown(result))
        return {"ok": 0, "partial": 1, "unavailable": 2}[result["status"]]
    except (ValueError, ModelError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
