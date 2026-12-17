# GPT Researcher · 证据工作台（含混合检索评测）

基于 [assafelovic/gpt-researcher](https://github.com/assafelovic/gpt-researcher) 的扩展版本。上游的研究规划、网页检索、报告生成、导出和多轮追问能力保持可用；本仓库在此基础上增加了证据工作台、证据简报工具、固定快照评测和混合检索。

项目的主要价值是**证据回链、受控工具和可复现评测**：让报告结论回到来源片段、让证据读取/校验/导出成为可审计的工具调用、让检索配置在固定快照上可比较。混合检索是其中一个被评测的实现选择；当前评测中 `upstream_direct` 的排名指标高于新增配置，因此不把“混合检索全面领先”当作项目结论。

## 核心能力

- **证据工作台**：研究结果中的来源、文本块和论断写入 SQLite，报告页可查看每条论断对应的来源片段。
- **证据简报工具**：`evidence_brief` 报告模式依次执行来源搜索、网页抓取、证据提取、论断校验和报告导出，所有工具调用都有参数校验、预算和 trace。
- **人工复核**：支持在报告页和 `/evidence/{id}` 中标注支持、矛盾或无关，审计记录不覆盖历史。
- **评测与回放**：在固定语料快照上比较多种检索配置，保存配置、逐查询结果和阶段 trace，并在 `/eval-report` 页面中查看失败 query 与证据轨迹。
- **访问与隐私**：访问口令、每日研究次数限制、按浏览器会话隔离报告和会话、日志脱敏。
- **检索配置（被评测对象）**：BM25 与向量双路召回，RRF 融合，qwen3-rerank 重排后交给报告写作。

## 改造范围与接入点

上游的研究规划、网页抓取、报告生成和导出主流程保持可用；本仓库的扩展模块与接入位置如下：

- `backend/server/evidence_research.py`：新增 `evidence_brief` 报告类型，通过受控工具串联检索、抓取、证据提取、论断校验和导出。
- `backend/server/research_evidence.py`：接入研究完成后的证据落库、证据/标注/工具调用 API。
- `gpt_researcher/evidence/`：`store.py` 保存 sources/chunks/claims，`claims.py` 与 `research_tools.py` 做词级证据校验，`metrics.py` 计算检索指标。
- `frontend/`、`backend/server/evidence_page.py`、`harness_page.py`：报告页证据回链、人工标注和 `/eval-report` 页面。
- `backend/server/access.py`、`redact.py`、`proxy_env.py`、`report_store.py`：访问口令、会话隔离、日志脱敏和代理环境变量处理。

更完整的数据流见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 架构

![系统架构](docs/diagrams/architecture.png)

组件职责和数据流见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 检索与证据链路

![检索与证据链路](docs/diagrams/retrieval-pipeline.png)

研究报告生成后，系统会把来源和文本块写入本地证据库，并按句校验报告中的论断。每条论断的状态为 `supported`、`unsupported` 或 `unverifiable`，可在报告页展开查看来源片段。

## 快速开始

```bash
git clone https://github.com/hanling-UI/gpt-researcher-hybrid-retrieval.git
cd gpt-researcher-hybrid-retrieval
pip install -r requirements.txt
cp .env.example .env
python main.py
```

`.env` 至少需要设置 `OPENAI_API_KEY` 和 `TAVILY_API_KEY`。在 Windows 上也可以运行 `run_server.bat`，或在 PyCharm 中运行 `run_server.py`。服务默认监听 8000 端口，本地启动脚本使用 8010 端口。

常用配置：

| 变量 | 说明 |
|---|---|
| `LANGUAGE` | 报告语言，默认 `english`；设置为 `chinese` 输出中文 |
| `CONTEXT_FILTER` | 上下文过滤方式：`keyword`、`embeddings`、`hybrid` |
| `EMBEDDING` | 向量模型，例如 `custom:text-embedding-v4` |
| `RERANK_BACKEND` | 重排后端，可选 `dashscope` 或 `none` |
| `RERANK_TOP_K` | 重排后送入模型的片段数 |
| `ACCESS_PASSWORD` | 访问口令，留空则关闭访问控制 |
| `DAILY_RESEARCH_LIMIT` | 每日研究次数上限 |
| `REPORT_STORE_PATH` | 报告存储路径 |
| `EVIDENCE_DB_PATH` | 证据库路径 |

## 使用

启动服务后访问 `http://localhost:8000`。输入问题即可生成研究报告；报告生成后，页面的证据面板会显示论断及来源。独立证据页面位于 `/evidence/{research_id}`。

在报告类型中选择「证据简报 · 工具模式」可以使用 `evidence_brief`。该模式由五个受控工具组成：`search_sources`、`fetch_source`、`extract_evidence`、`verify_claim`、`export_brief`。

评测页面位于 `/eval-report`，展示各检索配置的结果，并可查看低覆盖查询和检索 trace。数据来自本地固定快照，不需要重新联网检索。

## 评测

当前评测集包含 35 条查询，覆盖 5 份固定快照。指标在 K=3 时计算。`upstream_direct` 是 `CONTEXT_FILTER=none`、`RERANK_BACKEND=none` 的上游直连基线；另外四个是新增的检索配置：

| 配置 | Recall@3 | MRR | nDCG@3 |
|---|---|---|---|
| upstream_direct | 1.0000 | 0.7714 | 0.8223 |
| keyword | 0.8000 | 0.7381 | 0.7439 |
| embeddings | 0.8143 | 0.6429 | 0.6351 |
| hybrid | 0.7429 | 0.6095 | 0.6512 |
| hybrid+rerank | 0.7857 | 0.7571 | 0.7752 |

在本次评测中，`hybrid+rerank` 的 MRR 和 nDCG 高于 `keyword`，Recall@3 仍低于 `keyword` 和 `embeddings`；`upstream_direct` 的三项指标均高于新增配置。因此项目把价值放在证据回链、受控工具和可复现评测上，不宣称混合检索在所有指标上胜出。评测脚本位于 `eval_replay.py` 与 `eval_replay_stability.py`，固定快照结果写入 `eval_results/`。

运行评测：

```bash
python eval_replay.py
python eval_replay_stability.py
```

## 测试

```bash
python -m pytest tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py \
  tests/test_evidence_tools.py tests/test_evidence_service.py tests/test_owner_isolation.py tests/test_redact.py \
  tests/test_proxy_env.py tests/test_research_evidence.py tests/test_research_tools.py tests/test_dataset_contract.py -q
```

## 项目结构

```
backend/server/       FastAPI、WebSocket 与页面路由
gpt_researcher/       研究流程与检索、证据、评测模块
frontend/             静态研究界面与报告证据面板
evals/datasets/       标注查询与快照元数据
eval_results/         回放和评测原始结果
docs/                 架构文档、上游文档与静态资源
tests/                回归测试
```

## 已知限制

- 评测集基于 35 条查询和 5 份固定快照，规模有限，不代表通用检索基准。
- 论断校验采用词级重叠，不做语义蕴含或矛盾判断，也不调用模型评审。
- 研究和工具模式依赖外部搜索与模型 API，结果受服务可用性、配额和检索结果影响。
- 报告和会话的可见性基于浏览器会话 cookie，不是账号体系。

## 上游与许可证

本项目基于 [assafelovic/gpt-researcher](https://github.com/assafelovic/gpt-researcher)。上游原有功能和使用说明以其仓库为准。许可证见 [LICENSE](LICENSE)。

## 文档

- [架构与数据流](docs/ARCHITECTURE.md)
