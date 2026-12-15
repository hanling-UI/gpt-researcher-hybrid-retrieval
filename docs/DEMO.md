# 演示与复现（项目二，5–8 分钟版）

## 启动（Windows 一键）

```powershell
cd D:\项目\gpt-researcher-hybrid-retrieval
.\run_server.bat
```

脚本会先写入一条带真实来源的演示报告（`data/reports.json`，research_id=`demo_evidence`），再在 **8010** 端口启动服务。打开：

- 主界面：`http://127.0.0.1:8010`
- 报告页（报告生成后，内嵌论断证据面板）：`http://127.0.0.1:8010/`
- 论断-证据检查页：`http://127.0.0.1:8010/evidence/demo_evidence`
- 评测回放页：`http://127.0.0.1:8010/eval-report`（首页 footer 也有“评测回放”入口）

> 用 PyCharm：打开项目目录，右键 **`run_server.py` → Run** 即可（等价于 `run_server.bat`，会自动写演示报告并启动 8010；日志在底部 Run 窗口，同时写 `logs/app.log`）。

### 启用访问口令与归属隔离

```powershell
$env:ACCESS_PASSWORD='testpw'
python run_server.py
```

启用后：报告/会话/导出/证据/标注按浏览器会话 owner 校验；同一浏览器登录后可看自己的数据；
**无 owner 的历史/演示数据（如 demo_evidence）对所有已登录会话兼容可见**，方便演示；带 owner 的报告对其他会话返回 404。
（用两个浏览器/两个 cookie jar 分别登录可验证隔离。）

## 复现评测（不重新联网）

```bash
python eval_replay.py             # 35 条 × 5 配置 × 3 预算档，写 eval_results/replay.json
python eval_replay_stability.py   # 两次回放对比 → replay_stability.json
python -m pytest tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py \
  tests/test_evidence_tools.py tests/test_evidence_service.py tests/test_owner_isolation.py tests/test_redact.py \
  tests/test_proxy_env.py tests/test_research_evidence.py tests/test_research_tools.py tests/test_dataset_contract.py -q
```

结果：`eval_results/replay.json`、`eval_results/replay_run1.json`、`eval_results/replay_stability.json`；定向测试 **46 passed**。
也可运行 `python eval_replay.py --no-rerank` 跳过 rerank API（更快，但少一个配置）。

## 演示脚本（建议 6 分钟）

1. **固定快照评测（1.5 分钟）**：打开 `/eval-report`。先看 5 个配置的 Recall@3/MRR/nDCG 表，再讲预算档覆盖率；
   点一个低覆盖 query 跳到明细，展开“证据/轨迹”看 top 块与 trace。
   如实说明：rerank 改善 hybrid 内部排序，但 hybrid+rerank 的证据召回仍低于 keyword（不宣称提升）；两次运行指标差 0.0。
2. **报告页内嵌证据（1.5 分钟）**：在主界面生成/载入 `demo_evidence` 或真实研究结果；报告下方出现证据面板：
   每条论断显示 supported/unsupported/unverifiable、来源链接、可展开的原文片段；点“标为支持/矛盾/无关”会追加人工标注（审计保留）。
   再打开 `/evidence/demo_evidence` 展示同一批来源与片段的独立页面。
3. **工具模式 evidence_brief（1.5 分钟）**：在报告类型选“证据简报 · 工具模式”提交问题；
   日志/响应里展示 5 个工具调用、19 次 trace（3 源/10 论断，1 次抓取失败被记录并继续）、trace 落库；打开结果页看证据面板。
   （需要可用模型/搜索 API；没有 API 时该模式会生成证据摘要并保留来源，但不会调用模型。）
4. **归属与隐私（1 分钟）**：口令会话下，新开无痕窗口登录后访问另一会话的带 owner 报告 → 404；A 自己可见。
   查看日志脱敏与 `.env.example`（无真实 key）；`.env` 不入库。
5. **测试与限制（0.5 分钟）**：`46 passed`；上游 99 failed/20 errors 为改造前既有问题；
   论断校验是词级重叠不是语义蕴含；数据集为 assistant 初标、韩玲复核（v4，16 条修改/19 条保留）。

## 后台日志：研究卡住时怎么看

- 用 PyCharm 运行 `run_server.py`：看底部 **Run** 窗口（不是 Terminal）；日志同步写到项目根 `logs/app.log`。
- 用 `run_server.bat`：看那个黑色命令行窗口；同样写入 `logs/app.log`。
- 实时看日志（PowerShell）：

```powershell
Get-Content D:\项目\gpt-researcher-hybrid-retrieval\logs\app.log -Wait -Tail 50
```

- 卡在 "Gathering information and analyzing your research topic..." 时：
  - 出现 `InvalidURL: Invalid port ':1]'` / `httpx` 异常 → `NO_PROXY` 里有 `[::1]`；`backend/server/app.py` 启动时会规范化 NO_PROXY（去掉方括号、保留 HTTP(S)_PROXY，仅本进程），**重启服务**后再试；
  - `401` / `rate limit` → 检查 `.env` 的 API Key 与配额；
  - 只有 HTTP 记录没有报错 → 可能只是模型/搜索慢。
- 浏览器 F12 → Network → WS → `/ws` 可看 WebSocket 事件与错误。

## 报告语言

报告语言由 `.env` 的 `LANGUAGE` 控制（默认 `english`）。本机 `.env` 已加 `LANGUAGE=chinese` 并重启验证；`.env` 不入库。改完只影响新生成的报告，旧报告不会自动翻译。

## 当前环境注意事项

- 本机可能有异常代理变量；启动脚本会清掉它们，应用自身也会修复/剥离异常 `NO_PROXY`；
- 测试临时库在 `tests/_tmp/`，运行数据在 `data/`（`data/research.db`、`data/reports*.json` 等均不入库）；不要把运行数据当成交付文件提交。
