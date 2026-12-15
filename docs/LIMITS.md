# 已知限制与未完成项（项目一，2026-12-15）

## 已实现并验证

| 部分 | 说明 | 验证 |
|---|---|---|
| 检索基线 | BM25(jieba) + text-embedding-v4 + RRF + qwen3-rerank | 既有 12 项测试 |
| 来源/chunk 追溯 | SQLite `sources`（URL 去重/哈希/状态）、`chunks`、`claims` | 4 项测试 |
| 证据级检索评测 | 35 条标注查询、Recall@K/MRR/nDCG@K，三模式 | `eval_retrieval_v2.py` + 结果 JSON |
| 论断-证据校验 | 词级重叠 → supported/unsupported/unverifiable；API + 独立页面 | 2 项测试 + HTTP 验证 |
| 受控工具 | search_evidence/read_chunk/verify_claim，Pydantic 入参、预算、trace | 6 项测试 |
| 归属隔离 | 报告/会话/导出任务按浏览器会话 owner 隔离（启用访问口令时） | 3 项测试 + 两个会话 HTTP 验证 |
| 脱敏 | 日志 Filter、错误响应、环境变量打印脱敏 | 2 项测试 |

定向测试：34 passed（见 docs/EVAL.md）。

## 未完成 / 未验证

1. **混合检索没有被证明优于关键词**：35 条自标注查询、K=3 下 keyword Recall 0.843 > hybrid+rerank 0.771。
   在获得更好结果前，README/简历**不得写“混合检索提升召回”**；只能写“实现了 BM25+向量+RRF，并完成了证据级评测，发现了当前融合效果不及关键词支路”。
2. **数据集是本人标注**（35 条，全部来自既有 5 份快照），不是独立第三方标注，也没覆盖时间范围/无答案/易混淆类型；
3. **论断校验是字面重叠**，不做语义蕴含/矛盾判定，也不调用模型；
4. **证据页面是独立页面** `/evidence/{research_id}`，未嵌入现有 Next.js 报告页；
5. **工具层未接入生产研究循环**：`evidence/tools.py` 是模块 + 测试，尚未改造 WebSocket 研究流程走这些工具；
6. **归属是浏览器会话 cookie**，不是账号体系：清除 cookie 后会看不到自己创建的带 owner 报告；没有 owner 的历史/演示数据对所有已登录会话共享可见（保持改造前行为）；
7. 完整上游测试集的 99 failed/20 errors 是改造前既有问题（已在保护分支复现），本次未修；
8. 旧的 `eval_context.py` 数字（Top-1 余弦）保留为历史基线，不能与新指标直接比较。

## 下一步（按投入排序）

1. 排查 hybrid 召回偏低：chunk 粒度（500 字/80 重叠）对事实切散的影响、BM25 分数归一、RRF 权重与 Top-K；先做对照实验再决定是否改默认；
2. 扩充查询集（采集新语料 + 人工标注），覆盖无答案、时间范围、易混淆概念；
3. 把 `evidence/tools.py` 接入研究会话（模型只能通过工具读证据、工具调用写 trace）；
4. 在报告页嵌入“论断证据”面板；
5. 把浏览器 owner 升级为真正账号（或至少登录后绑定 owner），并迁移历史数据。
