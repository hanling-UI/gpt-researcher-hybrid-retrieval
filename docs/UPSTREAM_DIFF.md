# 上游与本人贡献边界

日期：2026-12-15

## 1. 来源

- 上游：`gpt-researcher`（assafelovic/gpt-researcher），许可证见仓库 `LICENSE`（二次分发保留原许可证）。
- 本仓库：fork + 个人二次开发。fork 时的上游 commit 尚未用 `git merge-base` 与 upstream 精确对齐
  （当前仓库只有 `origin` remote，没有 `upstream` remote）。**待补**：

```bash
git remote add upstream https://github.com/assafelovic/gpt-researcher.git
git fetch upstream
git merge-base HEAD upstream/master     # 记录 fork 基线 commit 到这里
```

## 2. 本人改动的模块（按现有代码/提交记录整理）

| 范围 | 内容 |
|---|---|
| `gpt_researcher/context/hybrid.py` | BM25（jieba）+ 向量双路召回、手写 RRF（k=60） |
| `gpt_researcher/context/rerank.py` | qwen3-rerank 精排（DashScope 原生接口，失败降级） |
| `gpt_researcher/context/select.py` | 接入 hybrid 分支（内容少时的捷径例外） |
| `gpt_researcher/context/tokenize.py` | 中文 jieba 分词 + 降级 bigram |
| `eval_context.py` | 固定语料回放评测（5 查询 × 3 要点） |
| `gpt_researcher/evidence/*` | sources/chunks 存储、论断校验、检索指标（本次改造新增） |
| `eval_retrieval_v2.py`、`evals/datasets/queries_v1.json` | 证据级检索评测（本次改造新增） |
| `backend/server/access.py` | 访问口令 + 每日限额 |
| 前端（中文静态版、会话侧栏） | 个人改动（具体文件以 diff 为准） |
| 部署相关（Dockerfile、Render 配置说明） | 个人改动 |

## 3. 上游自带、**不是本人贡献**（面试/文档不得声称）

- `multi_agents/`（多 Agent 编排，LangGraph/AG2 版本）
- `gpt_researcher/mcp/`、`gpt_researcher/retrievers/mcp/`（MCP client/retriever）
- `deep_agents/`（deep agents 基准与示例）
- 其余上游 provider、scraper、prompt 模板等

## 4. 待办

- 完成 `docs/EVAL.md` 第 3 节提到的 30–50 条标注查询；
- 给 README 增加「上游/本人边界」一节的链接（当前 README 已有二创说明，但未精确到 commit）。
