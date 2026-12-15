# 上游与本人贡献边界

日期：2026-12-15

## 1. 来源

- 上游：`gpt-researcher`（assafelovic/gpt-researcher），许可证见仓库 `LICENSE`（二次分发保留原许可证）。
- 本仓库为 fork + 个人二次开发。**fork 时的上游 commit 仍需用 `git merge-base` 精确记录**（见文末命令；当前未完成，不得在简历里写“基于某 commit”）。

## 2. 本人改动的模块（按现有代码整理）

| 范围 | 内容 |
|---|---|
| `gpt_researcher/context/hybrid.py`、`rerank.py`、`tokenize.py`、`select.py` | BM25(jieba)+向量、手写 RRF(k=60)、qwen3-rerank（失败降级）、混合检索接入 |
| `gpt_researcher/evidence/store.py` | SQLite sources/chunks/claims/research_runs/research_sources/annotations/tool_calls 存储与查询 |
| `gpt_researcher/evidence/claims.py`、`metrics.py` | 论断拆分/词级校验；Recall@K/MRR/nDCG 与事实覆盖 |
| `gpt_researcher/evidence/tools.py`、`research_tools.py` | 本地证据工具；服务研究流程的 5 个受控工具（search_sources/fetch_source/extract_evidence/verify_claim/export_brief） |
| `backend/server/research_evidence.py`、`evidence_research.py` | 普通研究证据落库；工具模式 `evidence_brief` 流程 |
| `backend/server/evidence_page.py`、`harness_page.py` | `/evidence/{id}` 证据页；`/eval-report` 回放页 |
| `backend/server/report_store.py`、`stores.py` | 报告存储 owner 支持与共享实例 |
| `backend/server/proxy_env.py`、`redact.py` | 异常 NO_PROXY 修复；密钥/日志脱敏 |
| `backend/server/app.py`、`server_utils.py`、`websocket_manager.py` | 证据/标注 API、报告接入、owner、WS 证据事件、页面路由 |
| `frontend/index.html`、`scripts.js`、`styles.css` | 中文界面、报告页内嵌证据面板、人工标注、工具模式选项、评测回放入口 |
| `eval_retrieval_v2.py`、`eval_replay.py`、`eval_replay_stability.py`、`evals/datasets/queries_v1.json` | 证据级检索评测（三模式）；5 配置×3 预算固定快照回放與稳定性；35 条标注数据 v4（用户已复核） |
| `run_server.py/.ps1/.bat`、`demo_evidence.py`、`.env.example` | 本地一键启动、真实来源演示报告、运行配置示例 |
| 测试（`tests/test_evidence_*`、`test_owner_isolation`、`test_redact`、`test_proxy_env`、`test_research_evidence`、`test_research_tools`、`test_dataset_contract`） | 新增证据/工具/权限/数据契约测试 |

## 3. 上游自带、**不是本人贡献**（面试/文档不得声称）

- `multi_agents/`（多 Agent 编排，LangGraph/AG2 版本）；
- `gpt_researcher/mcp/`、`gpt_researcher/retrievers/mcp/`（MCP client/retriever）；
- `deep_agents/`（deep agents 基准与示例）；
- 其余上游 provider、scraper、prompt 模板、Next.js 前端等。

## 4. 待办（准确边界）

```bash
git remote add upstream https://github.com/assafelovic/gpt-researcher.git
git fetch upstream
git merge-base HEAD upstream/master     # 记录 fork 基线 commit 到本文件
```

- 补 fork 基线 commit 后再在 README 中声称“基于上游某 commit”；
- 当前 README 已有仓库说明与上游边界链接；未确认的内容不要写入简历。
