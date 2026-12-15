# 演示与复现（项目一，5–8 分钟版）

## 启动（Windows 一键）

```powershell
cd D:\项目\gpt-researcher-hybrid-retrieval
.\run_server.bat
```

脚本会先写入一条带来源的演示报告（`data/reports.json`），再在 8010 端口启动服务。打开：

- 主界面：`http://127.0.0.1:8010`
- 论断-证据检查页：`http://127.0.0.1:8010/evidence/demo_evidence`

需要启用访问口令/会话归属隔离时（PowerShell）：

```powershell
$env:ACCESS_PASSWORD='testpw'
python -m uvicorn backend.server.app:app --host 127.0.0.1 --port 8010
```

> 用 PyCharm：打开项目目录，右键 **`run_server.py` → Run** 即可（等价于 `run_server.bat`，会自动写演示报告并启动 8010）。

注意：启用口令后，按会话隔离；命令行直接写进 `data/reports.json`、无 owner 的演示报告不会显示在口令会话里
（归属隔离演示请用两个浏览器/两个 cookie jar 分别登录）。

## 复现评测（离线，不需要启动服务）

```bash
python eval_retrieval_v2.py --with-embeddings
python -m pytest tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py \
  tests/test_evidence_tools.py tests/test_evidence_service.py tests/test_owner_isolation.py tests/test_redact.py -q
```

结果：`eval_results/retrieval_metrics.json`；定向测试 34 passed。

## 演示脚本

1. **证据级评测**：打开 `eval_results/retrieval_metrics.json`，看 35 条查询在 keyword / hybrid / hybrid+rerank 下的
   Recall@3、MRR、nDCG@3。讲清两个发现：rerank 在 hybrid 内部提升排序；**hybrid+rerank 的证据召回仍低于 keyword**
   （不宣称提升）。
2. **来源/chunk 追溯**：`gpt_researcher/evidence/store.py` 用 URL 去重，chunk 有稳定 ID，可回答“这句上下文来自哪个来源”。
3. **论断校验**：保存一份带 `orderedData` 的报告后打开 `http://127.0.0.1:8010/evidence/{research_id}`
   或调用 `GET /api/reports/{research_id}/evidence`；展示 supported / unsupported / unverifiable 与来源链接。
4. **受控工具**：`gpt_researcher/evidence/tools.py`，展示 Pydantic 校验、预算（`ToolBudget`）与 trace（每次调用的 ok/耗时/摘要）。
5. **归属隔离**：两个浏览器会话（或 curl 两个 cookie jar）分别登录；A 创建报告后 B 看不到（404），A 可见。
6. **脱敏**：`backend/server/redact.py`，日志 Filter 与错误响应会隐藏 Bearer/token/password。

## 限制（演示时主动说明）

- 数据集是本人标注、只有既有 5 个主题；hybrid 未被证明更好；
- 论断校验只做字面重叠，不做语义蕴含；
- 证据页是独立页面；归属是浏览器会话 cookie，不是账号。

## 后台日志：研究卡住时怎么看

- 用 PyCharm 运行 `run_server.py`：看底部 **Run** 窗口（不是 Terminal）；日志同步写到项目根 `logs/app.log`。
- 用 `run_server.bat`：看那个黑色命令行窗口；同样写入 `logs/app.log`。
- 实时看日志（PowerShell）：

```powershell
Get-Content D:\项目\gpt-researcher-hybrid-retrieval\logs\app.log -Wait -Tail 50
```

- 卡在 "Gathering information and analyzing your research topic..." 时，先看最后几十行：
  - 出现 `InvalidURL: Invalid port ':1]'` 或 `httpx` 相关异常 → 代理环境变量里有 `NO_PROXY=[::1]` 这类值。
    现在的 `backend/server/app.py` 会在启动时检测并修正 `NO_PROXY`（去掉 `[::1]` 的方括号，保留 HTTP(S)_PROXY；仅本进程），**重启服务**后即可；
    或手动把 NO_PROXY 改成 `localhost,127.0.0.1,::1` 再启动。
  - 出现 `401` / `Unauthorized` / `rate limit` → 检查 `.env` 里的 `TAVILY_API_KEY`、`OPENAI_API_KEY`、配额；
  - 只有 HTTP 请求记录、没有报错 → 可能只是模型/搜索较慢（详细报告要多轮）。
- 浏览器端也可按 F12 → Network → WS → `/ws`，看有没有断开（如 1008）或错误事件。

## 报告语言

报告语言由项目配置 `LANGUAGE` 决定（默认 `english`，见 `gpt_researcher/config/variables/default.py`）。
要生成中文报告，在 `.env` 里加一行并重启服务：

```
LANGUAGE=chinese
```

（本机 `.env` 已加；`.env` 不入库。）重启后只影响新生成的报告，已经生成的那篇英文报告不会自动翻译。
