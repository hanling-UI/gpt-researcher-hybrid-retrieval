# 已知限制与未完成项（项目二，2026-12-15）

## 已实现并验证

| 部分 | 说明 | 验证 |
|---|---|---|
| 检索基线 | BM25(jieba) + text-embedding-v4 + RRF + qwen3-rerank | 既有 12 项测试 |
| 来源/chunk 追溯 | SQLite `sources`（URL 去重/哈希/状态）、`chunks`、`claims` | 测试 |
| 证据级检索评测 | 35 条查询 × 5 配置 × 3 预算档，Recall@K/MRR/nDCG + 稳定性 | `eval_replay.py` + 结果 JSON + `/eval-report` |
| 论断-证据校验 | 词级重叠 → supported/unsupported/unverifiable；报告页内嵌面板 + `/evidence/{id}` | 测试 + 真实 WS 运行 |
| 人工标注 | 支持/矛盾/无关，追加审计；API + 页面 | 测试/HTTP 验证 |
| 研究落库 | 普通研究 sources/chunks/claims 落 SQLite；工具模式 trace 落库 | 真实运行验证 |
| 受控工具 | evidence_brief：search_sources/fetch_source/extract_evidence/verify_claim/export_brief；Pydantic、预算、trace、URL 限制 | 4 项工具测试 + 真实运行 |
| 回放 harness | 单条失败继续、配置/快照/模型版本记录、页面跳转 | 2 次回放 + 页面 200 |
| 归属隔离 | 报告/会话/导出任务/证据/标注按浏览器会话 owner 隔离（启用访问口令时） | 测试 + 两个会话 HTTP 验证 |
| 脱敏 | 日志 Filter、错误响应、环境变量打印脱敏 | 2 项测试 |
| 部署 | `.env.example` 覆盖新增配置；`run_server.bat/py`；日志复位 | 本机运行 |

定向测试：46 passed（见 `docs/EVAL.md`）。

## 仍未完成 / 未验证（不得在 README/简历声称）

1. **混合检索没有被证明优于关键词**：35 条用户复核后的查询、K=3 下 hybrid+rerank Recall 0.7857 < keyword 0.8000 < embeddings 0.8143。rerank 的 MRR/nDCG 更高，但证据召回仍未超过 keyword；只能写“实现了 BM25+向量+RRF，并完成证据级评测，发现当前融合的 Recall 仍不及关键词支路”。
2. **数据集由 assistant 初标、韩玲复核**（16 条修改、19 条保留；v4），不是独立第三方盲标；没有覆盖时间范围、无答案、易混淆概念；同义表达/反例字段尚未进入指标。
3. **论断校验是字面重叠**，不做语义蕴含/矛盾判定，也不调用模型评审；`unsupported` 不等于事实错误。
4. **检索因果仍未定位**：hybrid 召回偏低可能来自 chunk 粒度/事实被切散/BM25 分数，需要进一步对照实验。
5. **工具模式是小样本单次验证**：3 个来源、10 条论断、19 次 trace；包含 1 次抓取失败；没有做工具模式的规模化质量评测。
6. **归属是浏览器会话 cookie**，不是账号体系：清除 cookie 后会看不到带 owner 的报告；无 owner 的历史/演示数据对所有已登录会话共享可见。
7. **完整上游测试集的 99 failed/20 errors** 是改造前既有问题（已在保护分支复现），本次未修。
8. **旧 `eval_context.py` 的 Top-1 余弦数字**只保留为历史基线，不能与新指标直接比较。
9. **成本**未按 token/API 费用计量；只有上下文预算/字符、调用配置与延迟。
10. **演示/评测对模型账户有依赖**：LLM 或搜索 API 不可用/欠费时，研究/工具模式会失败或降级；本机没有配置备用 provider。

## 下一步（按投入排序）

1. 排查 hybrid 召回偏低：chunk 粒度（500 字/80 重叠）、BM25 分数归一、RRF 权重与 Top-K；先做对照实验再决定是否改默认；
2. 扩充查询集（新语料 + 人工标注），覆盖无答案、时间范围、易混淆概念，并让同义/反例进入指标；
3. 对工具模式和论断校验做小规模人工评测（标注 supported/unsupported 是否正确）；
4. 把浏览器 owner 升级为真正账号（或登录后绑定 owner），并迁移历史数据；
5. 补成本与调用统计（token/费用）。
