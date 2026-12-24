# Stock Agent · A 股个股研究

本机运行的 Python 研究工作台，支持沪深京 A 股单只股票。网页与命令行共用同一套工具、引用校验和报告存储。普通研究不需要密钥，选用智能体时接入支持多轮工具调用的 Chat Completions 服务。

## 先运行一次

当前仓库已有虚拟环境。从项目根目录执行以下命令，打开 [研究台](http://127.0.0.1:8765) 或 [API 文档](http://127.0.0.1:8765/docs)。已有服务运行时可直接打开，或者指定其他端口。

```sh
.venv/bin/python main.py serve --port 8765
```

首次打开空的研究记录时，页面用比亚迪存档生成一个离线示例。左侧可以选名称、输入六位股票代码或设置截止日期。试试把证券改成「600519」，选择「规则分析」，输入「近60日行情和最新财报」。点击摘要旁的 E1、E2 查看原始依据。展开工具调用记录，检查参数、延迟和错误。

如需在另一台机器重建环境，使用 Python 3.11 以上版本和源码仓库。先执行 `python3.11 -m venv .venv`，再执行 `.venv/bin/python -m pip install -e '.[dev]'`。可编辑安装确保比亚迪数据文件与源码保持相对位置。已有环境不必重建。

## 项目结构

`Stock-Agent/` 是项目根目录。从根目录运行 `main.py`，可编辑安装后也可使用 `stock-agent` 命令。

| 路径 | 职责 |
| --- | --- |
| `main.py` | 命令行入口和本地服务启动 |
| `agent/` | 研究请求、工具调用、证据校验和报告生成 |
| `market_data/` | 行情、财报、公告数据源与比亚迪快照 |
| `infrastructure/` | 模型接口、配置和 SQLite |
| `web/` | FastAPI 路由与网页静态资源 |
| `tests/` | 按模块组织的测试 |
| `legacy/` | 旧更新脚本、报告、说明与支出工具 |
| `var/` | 本机数据库，包含历史报告和查询缓存 |

## 动手观察 Agent

```sh
.venv/bin/python -m pytest -qs tests/agent/test_agent_roundtrip.py
```

这个练习只替换了模型 HTTP 响应。它用真实本地文件计算 A/H 溢价和月销量，故意提交不存在的 E9，再带着工具错误修正。打开 `tests/agent/test_agent_roundtrip.py`，把最后一次的引用改成 E99，观察失败，然后恢复。它检验应用能否处理这种过程，无法衡量真实模型判断的好坏。

**第一项开发任务**　在 `tests/market_data/test_market.py` 先用一小组模拟收盘数据写一个失败用例，再给 `market_data/market.py` 的 `price_card` 增加「区间最大回撤」。从每个收盘点回看截至该点的最高价，求相对下跌幅度的最低值。只用本次请求的区间，处理单点、持续上涨和先跌后涨。将结果附到 metrics，注明价格未复权。运行测试和网页，确认改动能同时出现在报告与送给模型的工具结果中。

## 三种使用方式

```sh
# 完全离线，用本地比亚迪数据
.venv/bin/python main.py ask 002594 'A/H 溢价和月度销量' --offline

# 联网查询公开数据，固定规则选择工具，无模型费用
.venv/bin/python main.py ask 600519 '综合研究' --as-of 2025-04-02
.venv/bin/python main.py ask 300750 '近60日行情和财报' --json

# 手动开启真实模型，模型会收到问题与证据摘要，可能产生费用
.venv/bin/python main.py ask 002594 '为什么不能直接用本月销量解释 A/H 溢价？请列出数据日期和证据。' --model
```

- **规则分析**按关键词选择工具。行情区间支持 5、10、20、30、60、120 个交易期间隔。财报取已披露的最新一期。公告取标题和原文链接。对于指定历史日期，请用截止日字段。
- **完全离线**只使用已缓存的完全匹配的查询，或`market_data/snapshots/byd/` 中的比亚迪数据。默认空截止日和显式截止日使用不同缓存键。新股票先联网查询一次。
- **智能体**通过工具调用自主选择顺序，工具参数由后端复核。单次最多 6 轮模型请求、每轮 6 个工具请求、总共 12 次不同的取证。每轮或工具启动前检查 60 秒预算，已发出的网络调用可能晚于预算结束。无有效引用的解读不会进入报告。引用检查无法证明文字、数字或因果结论无误，请对照证据核验。

### 接入国内模型或本机模型

在根目录将 `.env.example` 复制为 `.env`，用编辑器填入同一家模型服务的三个配置。真实密钥只放在本机。终端环境变量优先于文件。网页刷新后会读取更新的模型配置，切换到「智能体」才会调用模型。

```dotenv
STOCK_AGENT_BASE_URL=https://你的服务地址/兼容接口版本路径
STOCK_AGENT_MODEL=已开通的模型ID
STOCK_AGENT_API_KEY=本机密钥
```

程序会追加 `/chat/completions`，也接受完整路径。远程地址要求 HTTPS。本机服务可用 `http://127.0.0.1:11434/v1`，若无认证可留空密钥。核对供应商提供的地域、工作空间、模型名称和计费。模型需支持非流式 Chat Completions、多轮 function tools、tool_call_id 回传。仅支持 Responses API 或要求专用参数的服务需要单独适配。参考[百炼兼容接口](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope)与[工具调用说明](https://help.aliyun.com/zh/model-studio/qwen-function-calling)。

## 请求与执行

```sh
curl -s http://127.0.0.1:8765/api/research \
  -H 'Content-Type: application/json' \
  -d '{"code":"002594","question":"A/H 溢价和销量","offline":true}'
```

- `GET /api/search?q=贵州茅台` 查询公开证券名称。只把检索关键词发给数据源。
- `POST /api/research` 接收 code、question、as_of、offline、mode。研究状态为 ok、partial 或 unavailable，对应命令行退出码 0、1、2。数据缺失时保留成功项及错误说明。
- `GET /api/history` 返回最近 40 条研究。按 ID 获取完整快照或下载 `/api/history/{id}/report.md`。
- `agent/workflow.py` 编排规则和模型流程。`agent/session.py` 执行工具、记录结果并校验引用，研究标的与截止日由后端固定。
- `agent/tools.py` 限定可用工具、参数和数据源。添加新工具时同步添加参数校验、规则路由、模型说明、界面标签和用例。

## 数据边界

| 工具 | 数据与限制 |
| --- | --- |
| market | [腾讯财经](https://gu.qq.com/)和[新浪财经](https://finance.sina.com.cn/)未复权日线，北交所优先新浪。北京时间 15:20 前排除当日，过滤零成交，使用交易日收盘差。分红送转可能造成价格跳变。 |
| financial | [东方财富业绩报表](https://data.eastmoney.com/bbsj/)按公告日筛选，金额从年初累计，历年同期比较。数据可能被后续重述，无法保证历史首次披露版本。 |
| announcements | [东方财富公告](https://data.eastmoney.com/notices/)按公告日筛选，只提供标题和原文链接，未自动读取 PDF。 |
| premium、sales | 仅 002594。读取已有比亚迪历史行情、股本调整与销量档案。溢价按共同交易日和当日汇率对齐，历史周分位不代表预测概率。早期销量缺少披露时间时会提示。 |

行情源依赖公开接口，上市初期、停牌、代码变更或数据源改版时可能缺数。离线比亚迪行情使用 A/H 共同交易日，可能与完整 A 股交易日不同。旧更新脚本可从根目录运行 `sh legacy/byd_tracker/update_byd.sh`。它会更新共用的比亚迪快照，并将报告写入 `legacy/reports/`。原有支出工具、报告、压缩包和更新说明均归档到 `legacy/`。

仅监听 127.0.0.1。本地问题、结果、行情缓存及调用记录以明文保存在 `var/research.sqlite3`，不记录密钥和原始模型消息。切勿将个人敏感信息写入问题。没有多用户鉴权，请勿把端口暴露到公网。系统没有交易能力。输出仅供研究。

## 回归验证

```sh
.venv/bin/python -m pytest -q
.venv/bin/ruff check main.py agent market_data infrastructure web tests
.venv/bin/ruff format --check main.py agent market_data infrastructure web tests
node --test tests/web/chart.test.mjs
```

测试默认不使用外部模型。Node 仅用于图表测试，网页本身不需要 Node 服务或前端构建。
