# 评测报告（项目一：研究证据工作台）

日期：2026-12-15　分支：`feat/engineering-upgrade`

## 1. 口径与数据集

- 数据集：`evals/datasets/queries_v1.json`，**35 条查询**（v2；从 5 份既有快照标注，必需事实逐条校验为快照原文子串）。
- 必需事实：每条查询 2–3 个必须出现在检索结果里的要点（如 RRF 的 `1/(k+rank)`、`k=60`）。
- 快照：`eval_runs/*.json`（固定语料页，不再重新联网搜索）。
- 指标（`gpt_researcher/evidence/metrics.py`）：
  - **Recall@K（事实覆盖）** = 前 K 块中出现的必需事实 / 全部必需事实
  - **MRR** = 第一个含任一事实的块的排名倒数
  - **nDCG@K** = 以「块含事实」为二值相关性的折损累计增益 / 理想 DCG
- 本报告 **K=3**：hybrid 支路默认 rerank 返回 Top-3，K=3 才是两种模式的同口径比较。

## 2. 实测（2026-12-15，本机，同一批快照）

| 模式（35 条，相同快照，带 embedding） | Recall@3 | MRR | nDCG@3 | 平均耗时 |
|---|---|---|---|---|
| keyword | **0.8429** | 0.7667 | 0.7725 | 0.090s |
| hybrid（无 rerank） | 0.7286 | 0.6381 | 0.6741 | 0.923s |
| hybrid + rerank（dashscope） | 0.7714 | **0.7952** | **0.8014** | 1.521s |

**观察（只对这份快照与这套事实标签成立）**：
- rerank 对 hybrid 有明显帮助：MRR 0.638→0.795、nDCG 0.674→0.801；
- 但 **hybrid+rerank 的 Recall@3（0.771）仍低于 keyword（0.843）**：在这份以「字面事实」标注的基准上，混合检索没有被证明优于关键词支路；
- 未带 embedding 时 hybrid 会退化为纯 BM25（同一脚本可复现），结果不同——报告必须注明是否带 embedding；
- 与旧报告（Top-1 最大余弦 0.712→0.764）不可直接比较：那是**自建余弦指标**，不是证据覆盖。
- 结论：**不得宣称“混合检索提升召回”**；目前只能说 rerank 在 hybrid 内部改善了排序。

命令：

```bash
python eval_retrieval_v2.py                  # keyword + hybrid + hybrid+rerank（无 embedding）
python eval_retrieval_v2.py --with-embeddings
```

原始结果：`eval_results/retrieval_metrics.json`（含每条查询的 top-3 块、事实覆盖明细与耗时）。

## 3. 限制（必须一起报告）

- 样本 35 条，但**查询与事实由改造者本人从快照中标注**，不是独立第三方标注；仍有选择偏差，只能作为工程回归与方向性信号。
- 快照只覆盖 RRF/BM25/rerank/chunk/中文分词 5 个主题；计划要求的「含时间范围、易混淆概念、无答案问题」等类型尚未覆盖，需新增语料采集。
- 「事实覆盖率」按字面子串判定，不识别同义改写；hybrid 的召回偏低也可能来自 chunk 粒度（500 字）与事实被切散，需单独实验确认。
- 事实覆盖是字符串级判定，不识别同义改写；`accept_synonyms` 字段已预留但未使用。
- 尚无论断级证据校验的可视化与人工标注界面（`claims` 表与 `verify_claim` 已实现并有单测）。

## 4. 已实现的证据链与安全/受控部分

### 阶段 A（证据链）


- `gpt_researcher/evidence/store.py`：SQLite 存 sources（URL 去重、标题、抓取时间、内容哈希、状态）、chunks（chunk_id → source_id）、claims；
- `gpt_researcher/evidence/claims.py`：把报告拆成原子论断，按词级重叠判定 `supported / unsupported / unverifiable`；
- 定向单测：`python -m pytest tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py -q` → 21 passed。
- **完整上游测试集**：本机 `python -m pytest tests -q` → 476 passed / 99 failed / 20 errors。已确认这些失败在改造前的保护分支
  （`wip/pre-upgrade-20261215`）同样存在（例：`tests/chat/test_chat_search_sources.py` 10 项失败），属于上游测试对网络/环境/可选依赖的既有依赖，
  与本次新增代码无关；本次未修改这些测试。


### 阶段 C/D/F（本次新增）
- 断言-证据校验：`backend/server/evidence_service.py` + `GET /api/reports/{id}/evidence` + 页面 `/evidence/{id}`（按论断给出 supported/unsupported/unverifiable 与来源链接）；
- 受控工具：`gpt_researcher/evidence/tools.py`（search_evidence / read_chunk / verify_claim；Pydantic 入参、调用预算、trace 记录），单测 6 项；
- 归属隔离：报告/会话/导出任务按浏览器会话 owner 隔离（启用访问口令时），HTTP 与 WebSocket 均检查；旧数据仅在未启用口令的单用户（local）下可见；
- 密钥与日志：`backend/server/redact.py`（`redact_secrets` / 环境变量脱敏 / 日志 Filter），错误响应不返回原始密钥；
- 定向测试：`tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py tests/test_evidence_tools.py tests/test_evidence_service.py tests/test_owner_isolation.py tests/test_redact.py` → 34 passed。

