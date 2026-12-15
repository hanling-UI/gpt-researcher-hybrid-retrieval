# 项目说明（一页纸）

> 基于 [gpt-researcher](https://github.com/assafelovic/gpt-researcher) 的二次开发。
> 目标：在不砍掉原有研究能力的前提下，把检索链路做成可评测的四段式（清洗 → BM25+向量混合召回 → RRF → 精排），
> 并在报告之后补上**可追溯证据、论断校验、人工标注与可回放评测**。

仓库：https://github.com/hanling-UI/gpt-researcher-hybrid-retrieval （不提供公开演示实例，按 README 本地运行）

## 1. 要解决的问题

上游默认把抓回来的网页整段塞进上下文，或只用单一检索通道；结果是 token 消耗高、关键词与向量各有所短、
精排输入超长会被静默截断。报告虽然引用来源，但缺证据级的来源/论断校验与可复核的标注。

## 2. 主要改动

| # | 改动 | 落点 |
|---|---|---|
| 1 | 数据清洗增强 | `gpt_researcher/scraper/cleaning.py` |
| 2 | 混合检索 | `context/tokenize.py` + `context/hybrid.py` |
| 3 | 手写 RRF（只看名次） | `context/hybrid.py::rrf_fuse` |
| 4 | Rerank 精排（Top20 → Top3，失败降级） | `context/rerank.py` |
| 5 | 来源/块存储与 URL 去重 | `gpt_researcher/evidence/store.py` |
| 6 | 论断校验（supported/unsupported/unverifiable）+ 人工标注 | `gpt_researcher/evidence/claims.py`、报告页面板、`/evidence/{id}` |
| 7 | 工具模式证据简报 | `evidence_brief`：search_sources → fetch_source → extract_evidence → verify_claim → export_brief |
| 8 | 固定快照回放 harness | `eval_replay.py`、`/eval-report`（5 配置 × 3 预算档 + trace） |

## 3. 关键决策

- **为什么 RRF 而不是加权分数**：BM25 分数无上界、余弦在 [-1,1]，量纲不同；RRF 只用排名，零训练、跨查询稳定。k=60 是常用平滑项。
- **为什么 chunk 500 / 重叠 80**：精排输入上限约 512 token，中文近似 1 字≈1 token；重叠减少切点丢失。
- **为什么不用 faiss/chroma**：单次候选块仅几十到几百，内存 BM25/余弦足够；避免部署体积与冷启动成本。
- **jieba 缺失降级为二元组**：避免中文 BM25 恒为 0 的静默失效。
- **论断校验用词级重叠而不是模型评审**：可离线复现、成本低；但只能判断“来源是否提到这些词”，**不等于语义蕴含**。

## 4. 效果（固定快照，35 条查询 × 5 配置 × 3 预算档）

指标：Recall@K（K=3，块是否含必需事实）/ MRR / nDCG@K。

| 配置 | Recall@3 | MRR | nDCG@3 | 平均延迟 |
|---|---|---|---|---|
| upstream_direct | 1.0000 | 0.7714 | 0.8223 | 0.7ms |
| keyword | 0.8000 | 0.7381 | 0.7439 | 95.4ms |
| embeddings | 0.8143 | 0.6429 | 0.6351 | 1881ms |
| hybrid | 0.7429 | 0.6095 | 0.6512 | 913ms |
| hybrid+rerank | 0.7857 | **0.7571** | **0.7752** | 1601ms |

- 预算事实覆盖（1000/2000/4000 字符）：keyword 53.3/75.7/81.4%；hybrid+rerank 68.6/78.6/78.6%；两次运行指标最大差 0.0。
- **诚实结论**：rerank 在 hybrid 内部提升排序，hybrid+rerank 的 MRR/nDCG 高于 keyword；但 hybrid+rerank 的 Recall@3 0.7857 仍低于 keyword 0.8000（embeddings 0.8143 更高）；**不能宣称“混合检索提升召回”**。
- 旧 5 条查询的 Top-1 余弦/压缩 93% 只是历史基线，不再是当前效果结论。
- 详细口径与限制：[docs/EVAL.md](EVAL.md)。

## 5. 工程实现

- WebSocket 流式、25s 心跳、断线重连；无状态导出（任务 + 轮询）；Word 预览；中文会话侧栏；
- **证据工作台**：报告页内嵌论断面板；`/evidence/{id}`；人工标注支持/矛盾/无关（追加审计）；研究/工具结果写 SQLite（sources/chunks/claims/runs/annotations/traces）；
- **工具模式**：Pydantic 入参、URL 限制、调用预算、逐调用 trace；网页内容按不可信数据处理；
- **权限/隐私**：访问口令 + 每日限额 + 会话 owner 隔离（报告/会话/导出/证据/标注）+ 日志脱敏；无 owner 历史/演示数据兼容共享；
- **评测回放**：`eval_replay.py` 记录快照版本/配置/模型/每 query 结果与 trace；`/eval-report` 分数 → 低覆盖 query → 证据/检索轨迹；
- **测试**：定向 46 passed；完整上游测试集 99 failed/20 errors 为上游原有问题（保护分支可复现）。

## 6. 已知限制

- 35 条查询由 assistant 初标、开发者复核确认（16 条修改、19 条保留），非独立第三方盲标；没有覆盖时间范围、无答案、易混淆概念，同义/反例未进入指标；
- 论断校验是词级重叠，不是语义蕴含；工具模式是小样本单次验证；
- 归属基于浏览器会话 cookie，不是账号体系；
- 成本未按 token/费用计量；
- 旧 `eval_context.py` 仅历史基线。

## 7. 怎么验证

```bash
# 离线回放（不重新联网）
python eval_replay.py
python eval_replay_stability.py

# 本地服务（或直接 run_server.bat / PyCharm 右键 run_server.py）
cp .env.example .env    # 填自己的 API Key
python main.py          # http://localhost:8000

# 定向测试
python -m pytest tests/test_hybrid_retrieval.py tests/test_evidence_store.py tests/test_evidence_metrics.py \
  tests/test_evidence_tools.py tests/test_evidence_service.py tests/test_owner_isolation.py tests/test_redact.py \
  tests/test_proxy_env.py tests/test_research_evidence.py tests/test_research_tools.py tests/test_dataset_contract.py -q
```

界面走一遍：输入问题 → 进度 → 报告 → 报告页内嵌证据面板 → 人工标注 → 侧栏切会话 → 追问 → 导出；再打开 `/eval-report` 看回放。
