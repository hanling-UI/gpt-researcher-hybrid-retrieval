# 评测报告（项目二：研究证据工作台）

日期：2026-12-15　分支：`feat/engineering-upgrade`

> 本报告区分三类证据：**检索回放**（有固定快照与指标）、**证据/工具链联调观察**（单次运行）、**回归测试**（定向 46 项）。它们不是同一类结论，不能互相替代。

## 1. 检索评测口径与数据集

- 数据集：`evals/datasets/queries_v1.json`，**35 条查询（v4）**，来自 5 份既有固定快照（RRF、BM25、rerank、chunk、中文分词）；2026-12-15 由 assistant 初标、开发者复核确认：**16 条按复核建议修改、19 条保留**。
- 每条查询包含：`query_id/query/topic/time_range/gold_source_ids/required_facts/acceptable_synonyms/wrong_conclusions/annotator/labeled_at/snapshot/snapshot_version`，以及复核字段 `reviewed_by/reviewed_at/review_action`；
  - `gold_source_ids` 由快照中包含必需事实的页面 URL 派生；每条 `required_facts` 逐条校验为快照原文子串；
  - `time_range` 目前统一为“不限（固定快照）”，**没有做时间过滤实验**；
  - `acceptable_synonyms` 与 `wrong_conclusions` 已写入数据文件，**尚未进入自动指标**（词级事实覆盖不使用同义/反例）；
  - 标注人：assistant（初标）；复核人：开发者（16 条修改、19 条保留）；仍是合作复核，不是独立第三方盲标。
- 指标（`gpt_researcher/evidence/metrics.py`）：
  - **Recall@K（事实覆盖）** = 前 K 块中出现的必需事实 / 全部必需事实；
  - **MRR** = 第一个含任一事实的块的排名倒数；
  - **nDCG@K** = 以“块含事实”为二值相关性的折损累计增益 / 理想 DCG；
  - **上下文截断覆盖率** = 将检索结果截断到 B 字符后的事实覆盖率。B 是离线诊断参数，不是线上上下文窗口或模型 token 上限；线上片段数由 `RERANK_TOP_K` 控制。另记重复块比例、字符数与时延。
- 本报告 **K=3**（与 rerank 的 Top-3 对齐）。

## 2. 检索回放实测（5 配置 × 3 个上下文截断档，`eval_replay.py`）

> 下文的“截断档”是评测时对选中片段做的字符截断，用于观察覆盖率随上下文长度的变化，不代表线上上下文上限。

同一 35 条固定快照，结果 `eval_results/replay.json`：

| 配置 | Recall@3 | MRR | nDCG@3 | 平均延迟 | 1000/2000/4000 字符事实覆盖 |
|---|---|---|---|---|---|
| upstream_direct（不排序） | 1.0000 | 0.7714 | 0.8223 | 0.7ms | 24.3% / 47.6% / 68.6% |
| keyword | 0.8000 | 0.7381 | 0.7439 | 95.4ms | 53.3% / 75.7% / 81.4% |
| embeddings | 0.8143 | 0.6429 | 0.6351 | 1881ms | 37.6% / 78.6% / 81.4% |
| hybrid | 0.7429 | 0.6095 | 0.6512 | 913ms | 70.5% / 74.3% / 74.3% |
| hybrid+rerank | 0.7857 | **0.7571** | **0.7752** | 1601ms | 68.6% / 78.6% / 78.6% |

> v4 复核修改了 16 条标签（15 条改为完整原句、`chunk_cost` 改为 `chunk_strategy_impact`）；相比 v3，指标发生变化（例如 keyword Recall@3 0.8429→0.8000、hybrid+rerank 0.7714→0.7857）。v3 数字只作历史，不再引用。

- **观察**：rerank 在 hybrid 内部提升排序（MRR 0.6095→0.7571、nDCG 0.6512→0.7752），且 hybrid+rerank 的 MRR/nDCG 高于 keyword；但 **hybrid+rerank 的 Recall@3（0.7857）仍低于 keyword（0.8000），embeddings 更高（0.8143）**，**不能宣称“混合检索提升召回”**；
- `upstream_direct` 的 Recall@3=1.0 是因为直接把整页文档作为块（无排序、上下文极长），到 1000 字符预算时覆盖率只有 24.3%，与压缩后配置不可直接比“谁更好”；
- 预算档结果：更大的预算提高覆盖率但代价是上下文变长；hybrid/rerank 最多返回 3 块，因此 2000→4000 无增益；
- **稳定性**：两次固定快照运行（`replay_run1.json` vs `replay.json`）rank/预算指标最大绝对差 **0.0**（`eval_results/replay_stability.json`）；延迟受机器/网络影响，不作稳定性结论；
- 程序错误 0 条；低覆盖（1000 字符下覆盖率=0）80 条，记录在 `replay.json.low_coverage_cases`；
- 成本口径：仅记录上下文预算/字符、调用配置与耗时，**未计真实 API 费用**。

命令：

```bash
python eval_replay.py             # 5 配置 × 35 查询 × 3 预算，写 replay.json
python eval_replay_stability.py   # 两次运行对比
python eval_retrieval_v2.py --with-embeddings   # 旧脚本：keyword/hybrid/hybrid+rerank 三模式
```

页面：`/eval-report`（访问口令启用时需登录）从分数表跳到低覆盖/失败 query，并展开 top 块与每阶段 trace；首页 footer 有“评测回放”入口。

## 3. 证据/工具链联调（单次运行观察，不是效果评测）

- **普通研究**（真实 WS）：`research_id=task_1797341807_d6fb41106d`，10 个来源、20 条论断；`/api/reports/{id}/evidence` 200、`/evidence/{id}` 200；报告页含 `evidencePanel`；
- **工具模式 evidence_brief**（真实 WS）：`research_id=task_1797342246_2918f8354f`，3 个来源、10 条论断、trace 19 次调用：
  - tools：search_sources 1、fetch_source 4、extract_evidence 3、verify_claim 10、export_brief 1；
  - 论断状态：3 supported、7 unsupported（词级重叠判定）；1 次 fetch 失败（外部页面抓取失败）被记录并继续；
- 人工标注 API 已验证：对已存论断标为支持/矛盾/无关并追加审计；报告页内嵌面板与 `/evidence/{id}` 都可用；
- 这些是**链路可用性验证**，不代表论断校验准确率、报告质量或检索效果。

证据链实现位置：
- 来源/块/论断/标注/trace：`gpt_researcher/evidence/store.py`；
- 普通研究落库：`backend/server/research_evidence.py`；
- 工具：`gpt_researcher/evidence/research_tools.py` + 流程 `backend/server/evidence_research.py`（报告类型 `evidence_brief`）；
- 页面：报告页内嵌面板（`frontend/scripts.js`）、`/evidence/{id}`（`backend/server/evidence_page.py`）、`/eval-report`（`backend/server/harness_page.py`）。

## 4. 回归测试

- 定向测试（2026-12-15）：`python -m pytest tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py tests/test_evidence_tools.py tests/test_evidence_service.py tests/test_owner_isolation.py tests/test_redact.py tests/test_proxy_env.py tests/test_research_evidence.py tests/test_research_tools.py tests/test_dataset_contract.py -q` → **46 passed**；
- 覆盖：检索融合/重排降级、来源与 chunk 追溯、论断校验、指标、受控工具（校验/预算/trace）、owner 隔离、脱敏、代理修复、工具模式落库、数据契约；
- **完整上游测试集**：本机 `python -m pytest tests -q` → 476 passed / 99 failed / 20 errors；已在保护分支 `wip/pre-upgrade-20261215` 复现同类失败（如 `tests/chat/test_chat_search_sources.py` 10 项），属于上游测试对网络/环境/可选依赖的既有依赖，本次未修改这些测试；
- 测试用临时库在 `tests/_tmp/`（已 gitignore），不提交运行数据。

## 5. 限制（必须一起报告）

- 35 条查询/事实由 assistant 初标、开发者复核（16 条修改、19 条保留），但不是独立第三方盲标；仍有选择偏差；
- 事实覆盖按字面子串判定，不识别同义改写；`acceptable_synonyms` 尚未进入指标；
- 没有做时间范围、无答案、易混淆概念、反例结论（`wrong_conclusions`）的实验；
- 论断校验是词级重叠，**不做语义蕴含/矛盾判定，也不调用模型评审**；unsupported 不等于“事实错误”；
- 工具模式只验证了小样本单次流程；抓取失败、来源不足时只用已有证据生成；证据不足以判定时会保留 unsupported/unverifiable；
- 报告页/证据页的归属基于浏览器会话 cookie，不是账号体系；
- 旧的 `eval_context.py` Top-1 余弦指标（5 查询）只保留为历史基线，不能与本报告的新指标混用。

## 6. 历史口径

本仓库早期文档中的“5 条查询、Top-1 最大余弦 0.712→0.764、压缩 93%”是旧版/早期版本的自建指标，样本过小且不能代表证据覆盖；新文档不再用它证明检索效果，仅保留在 `docs/EVAL.md` 历史说明与开发记录中。
