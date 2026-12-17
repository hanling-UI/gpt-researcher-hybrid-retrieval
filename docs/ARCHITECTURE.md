# 系统架构

> 系统架构图：[docs/diagrams/architecture.png](diagrams/architecture.png)
>
> 检索与证据链路图：[docs/diagrams/retrieval-pipeline.png](diagrams/retrieval-pipeline.png)

## 组件与职责

| 层 | 位置 | 职责 |
|---|---|---|
| 前端 | `frontend/` | 中文研究界面、会话侧栏、报告渲染、论断证据面板、人工标注按钮和 `/eval-report` 入口 |
| 接入 | `backend/server/app.py`、`websocket_manager.py` | 访问口令、每日限额、owner 隔离、HTTP 与 WebSocket、证据与标注 API、页面路由 |
| 研究执行 | GPTResearcher 流程 | 问题规划、检索与抓取、清洗、混合召回与重排、报告生成 |
| 工具模式 | `backend/server/evidence_research.py` | `evidence_brief` 报告类型，通过受控工具完成检索、抓取、证据提取、校验和导出 |
| 证据落库 | `backend/server/research_evidence.py` | 研究完成后写入来源、文本块、论断、运行记录、标注和工具调用 |
| 证据库 | `gpt_researcher/evidence/store.py` | SQLite 数据库 `data/research.db` |
| 报告存储 | `backend/server/report_store.py` | `data/reports.json`，保存报告正文、有序数据和 owner |
| 论断校验 | `gpt_researcher/evidence/claims.py`、`research_tools.py` | 按句匹配并记录复核原因，状态为 `needs_review`、`supported`、`unsupported` 或 `unverifiable` |
| 页面 | `evidence_page.py`、`harness_page.py` | `/evidence/{id}` 与 `/eval-report` |
| 评测回放 | `eval_replay.py`、`eval_replay_stability.py` | 固定快照、多检索配置对比、逐查询结果与阶段 trace |
| 安全与隐私 | `backend/server/proxy_env.py`、`redact.py`、`access.py`、`report_store.py` | 代理修复、日志脱敏、访问口令、每日限额和 owner 隔离 |

## 数据流

1. 普通研究：WebSocket 请求进入研究流程，生成报告和 sources，随后写入证据库并校验论断；前端报告页展示证据面板。
2. 工具模式：`evidence_brief` 报告类型按顺序调用 `search_sources`、`fetch_source`、`extract_evidence`、`verify_claim` 和 `export_brief`，所有调用写入 trace。
3. 人工复核：报告页或 `/evidence/{id}` 支持标注支持、矛盾或无关；标注以追加记录保存，不覆盖历史。
4. 评测回放：读取固定快照，运行多种检索配置，生成指标和检索 trace，结果写入 `eval_results/` 并在 `/eval-report` 展示。

## 边界

- 报告、会话、导出和标注的归属基于浏览器会话 cookie；没有 owner 的历史数据按共享数据处理。
- 校验按句比较词项，数字、日期、否定表述差异及弱匹配进入复核。规则无法判断复杂语义。详见[论断回放](../evals/CLAIM_REPLAY.md)。
- 检索效果以固定快照上的证据级指标为准；完整结果和复现方式见 README 的评测部分和 `eval_results/`。
