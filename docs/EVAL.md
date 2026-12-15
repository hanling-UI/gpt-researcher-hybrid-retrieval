# 评测报告（项目一：研究证据工作台）

日期：2026-12-15　分支：`feat/engineering-upgrade`

## 1. 口径与数据集

- 数据集：`evals/datasets/queries_v1.json`，**5 条查询**（沿用 `eval_context.py` 的 must_have 标注）。
- 必需事实：每条查询 2–3 个必须出现在检索结果里的要点（如 RRF 的 `1/(k+rank)`、`k=60`）。
- 快照：`eval_runs/*.json`（固定语料页，不再重新联网搜索）。
- 指标（`gpt_researcher/evidence/metrics.py`）：
  - **Recall@K（事实覆盖）** = 前 K 块中出现的必需事实 / 全部必需事实
  - **MRR** = 第一个含任一事实的块的排名倒数
  - **nDCG@K** = 以「块含事实」为二值相关性的折损累计增益 / 理想 DCG
- 本报告 K=5。

## 2. 实测（2026-12-15，本机，同一批快照）

| 模式 | 查询数 | Recall@5 | MRR | nDCG@5 | 平均耗时 |
|---|---|---|---|---|---|
| keyword | 5 | 0.8667 | 1.0000 | 0.8744 | 0.216s |
| hybrid（带 embedding） | 5 | 0.6667 | 1.0000 | 1.0000 | 0.907s |

**观察（只对这份快照成立）**：
- 关键词模式覆盖更多必需事实（0.87 vs 0.67）；hybrid 的排序更靠前（nDCG 1.0），但 5 条里它的 top-5 块漏掉了部分事实。
- 未带 embedding 时 hybrid 会退化为纯 BM25（同一脚本可复现），结果与带 embedding 不同——报告必须注明是否带 embedding。
- 与旧报告（Top-1 最大余弦 0.712→0.764）不可直接比较：那是**自建余弦指标**，不是证据覆盖。

命令：

```bash
python eval_retrieval_v2.py                  # keyword + hybrid（无 embedding）
python eval_retrieval_v2.py --with-embeddings
```

原始结果：`eval_results/retrieval_metrics.json`（含每条查询的 top-5 块与事实覆盖明细）。

## 3. 限制（必须一起报告）

- **样本只有 5 条**，且快照只覆盖 RRF/BM25/rerank/chunk/中文分词 5 个主题；**不能得出“hybrid 更好/更差”的结论**，只能作为口径验证与回归 smoke。
- 计划要求 30–50 条人工标注查询（含引文、时间范围、易混淆概念、无答案问题）；扩展需要新增语料采集（Tavily/抓网页）与人工标注，尚未完成。
- 事实覆盖是字符串级判定，不识别同义改写；`accept_synonyms` 字段已预留但未使用。
- 尚无论断级证据校验的可视化与人工标注界面（`claims` 表与 `verify_claim` 已实现并有单测）。

## 4. 已实现的证据链（阶段 A）

- `gpt_researcher/evidence/store.py`：SQLite 存 sources（URL 去重、标题、抓取时间、内容哈希、状态）、chunks（chunk_id → source_id）、claims；
- `gpt_researcher/evidence/claims.py`：把报告拆成原子论断，按词级重叠判定 `supported / unsupported / unverifiable`；
- 定向单测：`python -m pytest tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py -q` → 21 passed。
- **完整上游测试集**：本机 `python -m pytest tests -q` → 476 passed / 99 failed / 20 errors。已确认这些失败在改造前的保护分支
  （`wip/pre-upgrade-20261215`）同样存在（例：`tests/chat/test_chat_search_sources.py` 10 项失败），属于上游测试对网络/环境/可选依赖的既有依赖，
  与本次新增代码无关；本次未修改这些测试。
