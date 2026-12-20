# 系统架构

> 系统架构图：[docs/diagrams/architecture.png](diagrams/architecture.png)
>
> 检索与证据链路图：[docs/diagrams/retrieval-pipeline.png](diagrams/retrieval-pipeline.png)

## 组件与职责

| 层 | 位置 | 职责 |
|---|---|---|
| 前端 | `frontend/` | 中文研究界面、会话侧栏、报告渲染、论断证据面板、人工标注按钮和 `/eval-report` 入口 |
| 接入 | `backend/server/app.py`、`evidence_routes.py`、`websocket_manager.py` | 访问口令、每日限额、owner 隔离、HTTP 与 WebSocket、证据与标注 API、页面路由 |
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
2. 工具模式：`evidence_brief` 报告类型按顺序调用 `search_sources`、`fetch_source`、`extract_evidence`、`verify_claim` 和 `export_brief`，执行阶段记录工具耗时与错误，参数校验或预算拒绝可能在执行前返回。
3. 人工复核：报告页或 `/evidence/{id}` 支持标注支持、矛盾或无关；标注以追加记录保存，不覆盖历史。
4. 评测回放：读取固定快照，运行多种检索配置，生成指标和检索 trace，结果写入 `eval_results/` 并在 `/eval-report` 展示。

## 证据归属与版本

研究完成后，普通报告与证据简报共用 `snapshot_pages`。本次研究内按网址去重，重复时保留较完整的正文。页面元数据和分块分别写入 `research_pages` 与 `research_chunks`，查询时用研究编号和来源编号关联。同一页面后续改版不会改写旧研究的片段。旧版数据库仍按原关联读取，已经丢失的旧正文无法逆向恢复。

前端用 localStorage 保存会话列表，通过 FastAPI 同步到 `data/sessions.json`，按会话编号和更新时间合并。WebSocket 分别推送进度、正文和证据。切换会话时关闭旧连接，按请求序号和当前会话过滤迟到的证据响应。

侧栏保存会话编号和研究编号。重新打开会话时先核对报告，再向 `/api/reports/{research_id}/evidence` 请求最新标注。共用路由在 `backend/server/evidence_routes.py`。提交标注前要确认报告可见、数据库归属与正文匹配、论断属于本次研究。缺少对应记录时仅能预览。旧会话的缓存不作为标注依据。

正常启动不写演示数据。`demo_evidence.py` 只在本机开启示例页面与证据接口，单独使用 `data/offline_demo/`，无需调用外部模型。`tests/test_review_flow.py` 用固定研究输出测试 WebSocket、HTTP、SQLite、历史恢复与离线重启。

## 边界

- 启用访问口令时按浏览器会话区分归属。本地未启用口令时统一按 local 处理。没有 owner 的旧报告共享可读，不能直接标注。
- 校验按句比较词项，数字、日期、否定表述差异及弱匹配进入复核。规则无法判断复杂语义。详见[论断回放](../evals/CLAIM_REPLAY.md)。
- 检索效果以固定快照上的证据级指标为准；完整结果和复现方式见 README 的评测部分和 `eval_results/`。
