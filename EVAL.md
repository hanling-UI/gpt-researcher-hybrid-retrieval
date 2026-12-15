# 检索与证据评测（入口说明）

> 当前有效报告已迁移到 [docs/EVAL.md](docs/EVAL.md)。
>
> 早期本文件记录的“5 条查询、Top-1 最大余弦 0.712→0.764、压缩 93%”是历史自建指标，
> 样本过小且不能代表证据覆盖，**不再作为当前效果结论**（仅保留在开发记录中）。
>
> 当前口径：35 条固定快照查询（v4，用户已复核）× 5 种检索配置 × 3 个上下文预算档，
> 指标为 Recall@K / MRR / nDCG@K + 事实覆盖率 + 稳定性；结果在 `eval_results/replay.json`，
> 页面 `/eval-report`，脚本 `eval_replay.py`。当前结论：**hybrid+rerank 的证据召回仍低于 keyword，
> 不能宣称混合检索提升召回**；当前 keyword Recall@3 0.8000，hybrid+rerank 0.7857。
