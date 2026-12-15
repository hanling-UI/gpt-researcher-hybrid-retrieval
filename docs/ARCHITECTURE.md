# 架构与流程（项目二，改造后）

日期：2026-12-15　分支：`feat/engineering-upgrade`

> 图已按改造后的实现重画：
> - 系统架构：[docs/images/architecture.png](images/architecture.png)
> - 检索与证据链路：[docs/images/retrieval-pipeline.png](images/retrieval-pipeline.png)
>
> 图覆盖：研究/工具模式、SQLite 证据库、报告页内嵌证据面板、`/evidence/{id}`、`/eval-report`、检索配置与固定快照评测；不是改造前的旧图。

## 组件与职责

| 层 | 位置 | 职责 |
|---|---|---|
| 前端 | `frontend/` | 中文研究主界面、会话侧栏、报告渲染、内嵌论断证据面板、人工标注按钮、`/eval-report` 链接 |
| 接入 | `backend/server/app.py`、`websocket_manager.py` | 访问口令 gate、每日限额、owner 隔离、HTTP 与 WS、证据/标注 API、页面路由 |
| 研究执行 | GPTResearcher 原流程 | 规划问题 → 检索/抓取 → 清洗 → 混合召回/重排 → 报告 |
| 工具模式 | `backend/server/evidence_research.py` | 报告类型 `evidence_brief`：search_sources → fetch_source → extract_evidence → verify_claim → export_brief |
| 证据落库 | `backend/server/research_evidence.py` | 普通研究完成后：sources/chunks/claims/research_run/annotations/traces 写入 SQLite；同步报告记录 |
| 证据库 | `gpt_researcher/evidence/store.py` | `data/research.db`：sources、chunks、claims、research_runs、research_sources、claim_annotations、research_tool_calls |
| 报告存储 | `backend/server/report_store.py` | `data/reports.json`：报告正文/orderedData/owner；供 `/evidence/{id}` 与可见性判断 |
| 论断校验 | `gpt_researcher/evidence/claims.py`、`research_tools.py` | 词级重叠 → supported/unsupported/unverifiable；证据片段可追溯 |
| 页面 | `evidence_page.py`、`harness_page.py` | `/evidence/{id}`；`/eval-report` 从分数跳失败 query 与 trace |
| 回放评测 | `eval_replay.py`、`eval_replay_stability.py` | 35 条固定快照（v4，用户已复核）× 5 配置 × 3 预算；写 `eval_results/replay*.json` |
| 安全/隐私 | `backend/server/proxy_env.py`、`redact.py`、`access.py`、`report_store.py` | 代理修复；日志/错误脱敏；口令/限额；owner 隔离（无 owner 历史数据兼容共享） |

## 数据流

1. **普通研究**：WebSocket `start` → GPTResearcher 生成报告与 sources → `persist_research_evidence` 落库、校验论断 → 发送 `evidence` 事件 → 前端报告页内嵌面板。
2. **工具模式**：report_type=`evidence_brief` → `run_evidence_brief` 用 5 个受控工具检索/抓取/抽证据/校验/导出，所有调用写 trace → 发送 `report` + `evidence` 事件。
3. **人工复核**：报告页或 `/evidence/{id}` 标注支持/矛盾/无关 → `claim_annotations` 追加审计 → 可导出。
4. **评测回放**：读取 5 份固定快照 → 5 种检索配置 → 3 个字符预算 → 指标与 trace 写入 `replay.json` → `/eval-report` 展示。

## 已知边界

- 归属基于浏览器会话 cookie；无 owner 历史/演示数据兼容共享；
- 论断校验为字面重叠，不是语义蕴含或模型评审；
- 检索效果当前未证明 hybrid 优于 keyword（见 `docs/EVAL.md`）；
- 详细限制见 `docs/LIMITS.md`，失败案例见 `docs/FAILURES.md`。
