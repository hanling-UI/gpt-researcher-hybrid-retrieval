> **Fork of [assafelovic/gpt-researcher](https://github.com/assafelovic/gpt-researcher).**
> 本仓库在其基础上重构了 RAG 检索链路：数据清洗 → BM25 + 向量双路召回 → 手写 RRF 融合 → 重排截断。
> 评测方法与结果见 [docs/EVAL.md](docs/EVAL.md)；架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)；失败案例见 [docs/FAILURES.md](docs/FAILURES.md)；限制见 [docs/LIMITS.md](docs/LIMITS.md)；**一页纸项目说明见 [docs/PROJECT.md](docs/PROJECT.md)**。

## 项目概览

- 检索：BM25 与向量双路召回，RRF 融合，qwen3-rerank 精排。
- 证据：来源落库、论断校验、报告页内嵌证据、人工标注。
- 工具：evidence_brief 由 5 个受控工具完成，带预算和 trace。
- 评测：35 条查询、5 种配置、3 个预算档，固定快照可回放。
- 实测：keyword Recall@3 0.8000，hybrid+rerank 0.7857；MRR 0.7571，nDCG 0.7752。
- 权限：访问口令、每日限额、会话隔离、日志脱敏。

## 演示

> **本仓库不提供公开演示实例**：每次研究都会调用付费模型接口，单次约 0.3 元，公开会被刷爆额度。
> 请在本地或自己的服务器上运行，使用你自己的 Key，步骤见下方「如何运行」。

完整流程：输入问题 → 实时进度 → 生成报告 → 侧边栏切换会话 → 针对报告追问 → 导出 Word / Markdown / JSON。

**1. 研究报告与导出**

左上角 ☰ 是会话侧边栏，支持新建、切换、删除和搜索；底栏有四项导出：复制、Markdown、JSON 日志和 Word。

![主界面](docs/screenshots/main-ui.png)

**2. 针对报告追问**

提问会带上该会话的报告正文与历史，支持多轮；切回旧会话可继续问，不用重复前文。

![追问](docs/screenshots/chat-followup.png)

**3. 导出 Word**

浏览器不能原生渲染 `.docx`，所以把同一份正文渲染成排版好的网页，顶部提供「下载 Word」与「打印 / 另存为 PDF」。

![Word 预览页](docs/screenshots/word-preview.png)

---

## 如何运行

```bash
git clone https://github.com/hanling-UI/gpt-researcher-hybrid-retrieval.git
cd gpt-researcher-hybrid-retrieval
pip install -r requirements.txt
cp .env.example .env      # 填入自己的 OPENAI_API_KEY / TAVILY_API_KEY
python main.py            # 打开 http://localhost:8000
# 或 Windows 一键（写演示报告 + 日志，端口 8010）
.\run_server.bat
# 或在 PyCharm 中右键 run_server.py -> Run
```

需要自己的 API Key，可使用阿里云百炼或其他 OpenAI 兼容接口；本仓库不提供公共 Key。

**报告语言**：由 `.env` 的 `LANGUAGE` 控制，默认 `english`。本机已设为 `chinese`，改完需要重启服务。

---

## 与上游的差异

| 模块 | 上游 | 本仓库 |
|---|---|---|
| 抓取后清洗 | 简单去噪 | `scraper/cleaning.py`：模板行过滤、跨页重复检测、元信息块裁剪、分块去重 |
| 召回 | 单一向量或 keyword | **BM25 与向量**双路召回，使用 jieba 分词，`context/hybrid.py` |
| 融合 | 无 | **手写 RRF `1/(60+rank)`**，不做分数归一化 |
| 重排 | 无 | `context/rerank.py`：Top20 → qwen3-rerank → **Top3** 送入模型 |
| 证据存储 | 无 | `gpt_researcher/evidence/`：SQLite sources 记录 URL 去重、内容哈希和抓取状态，chunk 对应 source，另有 research_runs、claims、annotations 与 tool traces |
| 论断校验 | 无 | 报告按句拆论断 → `supported / unsupported / unverifiable`；报告页内嵌证据面板，另有 `/evidence/{id}` 页面；人工标注支持、矛盾、无关，追加审计 |
| 工具模式 | 无 | 新增报告类型 **evidence_brief**：search_sources → fetch_source → extract_evidence → verify_claim → export_brief，带 Pydantic 入参、URL 限制、预算和 trace |
| 评测 | 无 | **35 条查询 × 5 配置 × 3 预算档**固定快照回放；Recall@K/MRR/nDCG + 稳定性；`eval_replay.py` + `/eval-report` |
| 前端 | 英文静态页 + Next.js | 中文静态页 + 会话侧边栏 + 报告页内嵌论断证据面板 + 评测回放页链接 |
| 权限/隐私 | 访问口令 | 访问口令、每日限额、按浏览器会话 owner 隔离报告、会话、导出和证据，日志脱敏 |
| 部署 | 需自行配置 | Render 一键部署 + 精简 Dockerfile；`run_server.bat/py` 本地一键启动 |

## 检索链路

![检索链路](docs/diagrams/retrieval-pipeline.png)

设计要点：

- **为什么用 RRF 而不是加权分数**：BM25 分数无上界，余弦相似度在 [-1,1]，量纲不同、分布不同，直接加权需要归一化和调参，跨查询不稳定；RRF 只用名次，天然免疫量纲问题。
- **k=60 的含义**：抑制头部权重，让第 1 名和第 2 名的差距不至于压倒长尾，是业界常用默认值。
- **为什么不引入 faiss / chroma 做持久索引**：单次研究的候选块只有几十到几百，内存里算 BM25 与余弦足够；引入向量库会增加部署体积和延迟，收益在这个量级下不明显。

## 证据工作台与工具模式

![架构](docs/diagrams/architecture.png)

- **来源可追溯**：研究完成后把 sources 和 chunks 写入 SQLite 数据库 `data/research.db`。chunk 使用稳定 ID，URL 去重并记录抓取状态和内容哈希，同一 URL 不会被当作多个证据。
- **论断可校验**：报告按句拆论断，对照来源文本做**词级重叠**判定。这是匹配判断，不是语义蕴含，也不是模型评审；结果为 `supported / unsupported / unverifiable`。报告页内嵌面板可展开来源与原文片段。
- **人工可改判**：`/evidence/{id}` 与报告页支持人工标注「支持/矛盾/无关」，追加审计记录不覆盖历史；可导出为评测集；
- **工具模式**：报告类型选择「证据简报 · 工具模式」，流程为 `search_sources → fetch_source → extract_evidence → verify_claim → export_brief`。每次调用都有预算和 trace，写入 `research_tool_calls`；网页内容按不可信数据处理。
- **评测回放**：`/eval-report` 展示各配置分数、预算档覆盖率、低覆盖/失败 query 与证据/检索轨迹。

## 评测结果

口径、原始结果和限制见 docs/EVAL.md。

评测采用 K=3 的 Recall@K、MRR 和 nDCG@K，按块是否包含必需事实计算；同时比较截断到 1000、2000、4000 字符后的上下文事实覆盖率。成本只统计上下文字符和调用次数，不含真实 API 费用。

| 配置 | Recall@3 | MRR | nDCG@3 | 平均延迟 |
|---|---|---|---|---|
| upstream_direct 不排序 | 1.0000 | 0.7714 | 0.8223 | 0.7ms |
| keyword | 0.8000 | 0.7381 | 0.7439 | 95.4ms |
| embeddings | 0.8143 | 0.6429 | 0.6351 | 1881ms |
| hybrid | 0.7429 | 0.6095 | 0.6512 | 913ms |
| hybrid+rerank | 0.7857 | **0.7571** | **0.7752** | 1601ms |

- 预算覆盖按 1000、2000、4000 字符统计：keyword 53.3%、75.7%、81.4%；embeddings 37.6%、78.6%、81.4%；hybrid 70.5%、74.3%、74.3%；hybrid+rerank 68.6%、78.6%、78.6%。
- 两次固定快照运行的 rank 与预算指标最大绝对差为 **0.0**；程序错误 0 条；1000 字符预算下覆盖为 0 的查询 80 条。
- **结论**：rerank 改善了 hybrid 内部的排序，MRR 从 0.6095 升到 0.7571，nDCG 从 0.6512 升到 0.7752；hybrid+rerank 的 MRR 和 nDCG 也高于 keyword。但 hybrid+rerank 的 Recall@3 为 0.7857，仍低于 keyword 的 0.8000 和 embeddings 的 0.8143，因此不能宣称混合检索提升召回。
- 旧 5 条查询的 Top-1 最大余弦和压缩 93% 只保留为历史基线，详见 `docs/EVAL.md`，不再作为效果结论。数据集 35 条由 assistant 初标、开发者复核确认，其中 16 条按复核建议修改、19 条保留；版本 v4，不是独立第三方盲标。

## 部署

以下配置用于本地或自有服务器部署，本项目不提供公开演示实例。

- Runtime：Docker（根目录 `Dockerfile`，含 pango / CJK 字体，去掉浏览器）
- 环境变量：

```
ACCESS_PASSWORD=自己设一个口令        # 必填，否则站点公开（本地开发可不设）
DAILY_RESEARCH_LIMIT=10              # 每天最多几次研究，<=0 表示不限制
OPENAI_API_KEY=...
OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
FAST_LLM=openai:qwen-flash
SMART_LLM=openai:qwen-flash     # 演示用便宜模型；追求质量可换 qwen-plus
STRATEGIC_LLM=openai:qwen-flash # 原 qwen-max 单次成本高一个数量级
TAVILY_API_KEY=...
RETRIEVER=tavily
EMBEDDING=custom:text-embedding-v4
CONTEXT_FILTER=hybrid
RERANK_BACKEND=dashscope
RERANK_TOP_K=3
LANGUAGE=chinese
```

> ⚠️ **不要设置 `WEB_PROXY`**：云端容器访问不到你本机的代理，设了会导致所有抓取失败。

### 访问控制

后端已内置两道闸，**不设 `ACCESS_PASSWORD` 时自动关闭**，本地开发不受影响：

| 变量 | 作用 | 默认 |
|---|---|---|
| `ACCESS_PASSWORD` | 进站口令；未设置则站点公开 | 空（关闭门禁） |
| `DAILY_RESEARCH_LIMIT` | 每日研究次数上限，超出直接拦下且**不会触发任何 API 调用** | 10 |

- 口令校验走 cookie（HttpOnly、SHA-256 令牌，不存明文）
- WebSocket 与 HTTP 接口都会校验，绕过网页直接连接口同样被拒
- 访问 `/logout` 可清除口令 cookie

## 成本说明

- 每次研究约调用 4 类计费接口：`text-embedding-v4` 用于向量化，`qwen3-rerank` 用于重排，`qwen-flash/plus/max` 用于规划与写作，Tavily 用于搜索。
- 用 `qwen-flash` 跑一次完整报告约 **0.05~0.1 元**；用 `qwen-max` 会高一个数量级。
- 有了口令与每日上限，最坏情况：`DAILY_RESEARCH_LIMIT × 0.1` 元/天。
- 想进一步省钱，可以把 `CONTEXT_FILTER` 设为 `keyword`，不调用 embedding；把 `RERANK_BACKEND` 设为 `none`，不调用重排；也可以把 `max_search_results` 调小。

## 已知限制

- **PDF 慢**：WeasyPrint 在 0.1 核免费实例上渲染中文长报告需 1~3 分钟；已改为「点击时按需生成 + 轮询进度」，不会阻塞界面。
- **会话持久化**：主存浏览器 `localStorage`，另存服务端 `data/sessions.json`；免费层无持久磁盘，重新部署会清空服务端那份，浏览器里的不受影响。
- **评测规模与结论**：35 条查询由 assistant 初标、开发者复核确认，其中 16 条按建议修改、19 条保留，不是独立第三方盲标。K=3 时 hybrid+rerank 的 Recall@3 为 0.7857，仍低于 keyword 的 0.8000 和 embeddings 的 0.8143，因此不能宣称混合检索提升召回。检索回放覆盖 5 种配置、3 个预算档，并做了两次运行的稳定性对比，但依然不是显著性结论。
- **论断校验是字面重叠**，不是语义蕴含/模型评审；`unsupported` 不等于事实错误；同义/反例字段尚未进入指标。
- **工具模式样本小**：证据简报流程的真实运行是 3 个来源/10 条论断/19 次 trace 的单次验证，含 1 次抓取失败；不是规模化效果评测。
- **归属基于浏览器会话 cookie**，不是账号体系；无 owner 的历史/演示数据对所有已登录会话共享可见。
- **成本**只记录上下文预算/字符与调用次数，未按 token/真实 API 费用计量。
- 上游完整测试集在本机仍有 99 failed/20 errors，属于上游原有问题，已在保护分支复现。
- **上游 CI 的 `imports` 作业**：`gpt_researcher/utils/logger.py` 顶层 `import click`，但上游 `requirements.txt` 未声明，`setup.py` 又排除了 `uvicorn`；本机依靠它顺带安装 click，属于上游遗留问题，与本仓库无关。

---

<div align="center" id="top">

<img src="https://github.com/assafelovic/gpt-researcher/assets/13554167/20af8286-b386-44a5-9a83-3be1365139c3" alt="Logo" width="80">

####

[![Website](https://img.shields.io/badge/Official%20Website-gptr.dev-teal?style=for-the-badge&logo=world&logoColor=white&color=0891b2)](https://gptr.dev)
[![Documentation](https://img.shields.io/badge/Documentation-DOCS-f472b6?logo=googledocs&logoColor=white&style=for-the-badge)](https://docs.gptr.dev)
[![Discord](https://img.shields.io/discord/1127851779011391548?logo=discord&logoColor=white&label=Discord&color=34b76a&style=for-the-badge)](https://discord.gg/QgZXvJAccX)


[![PyPI version](https://img.shields.io/pypi/v/gpt-researcher?logo=pypi&logoColor=white&style=flat)](https://badge.fury.io/py/gpt-researcher)
![GitHub Release](https://img.shields.io/github/v/release/assafelovic/gpt-researcher?style=flat&logo=github)
[![Open In Colab](https://img.shields.io/static/v1?message=Open%20in%20Colab&logo=googlecolab&labelColor=grey&color=yellow&label=%20&style=flat&logoSize=40)](https://colab.research.google.com/github/assafelovic/gpt-researcher/blob/master/docs/docs/examples/pip-run.ipynb)
[![Docker Image Version](https://img.shields.io/docker/v/elestio/gpt-researcher/latest?arch=amd64&style=flat&logo=docker&logoColor=white&color=1D63ED)](https://hub.docker.com/r/gptresearcher/gpt-researcher)
[![Skill](https://img.shields.io/badge/Claude%20Skill-skills.sh-blueviolet?style=flat&logo=anthropic&logoColor=white)](https://skills.sh/assafelovic/gpt-researcher/gpt-researcher)
[![Twitter Follow](https://img.shields.io/twitter/follow/assaf_elovic?style=social)](https://twitter.com/assaf_elovic)

[English](README.md) | [中文](README-zh_CN.md) | [日本語](README-ja_JP.md) | [한국어](README-ko_KR.md) | [Русский](README-ru_RU.md)

</div>

# 🔎 GPT Researcher

**GPT Researcher the first open deep research agent designed for both web and local research on any given task.** 

The agent produces detailed, factual, and unbiased research reports with citations. GPT Researcher provides a full suite of customization options to create tailor made and domain specific research agents. GPT Researcher goes well beyond RAG: planner and execution agents break each task into research questions, [decision models](#-smart-context-filtering-with-jev) keep only the context that is actually useful for answering them, [multi-agent](#-multi-agent-assistant) workflows coordinate specialized agents from planning to publication, and [recursive deep research](#-deep-research) explores a topic in both breadth and depth. Research runs in parallel, which keeps it fast, stable and reliable, and reduces misinformation.

**Our mission is to empower individuals and organizations with accurate, unbiased, and factual information through AI.**

## Why GPT Researcher?

- Objective conclusions for manual research can take weeks, requiring vast resources and time.
- LLMs trained on outdated information can hallucinate, becoming irrelevant for current research tasks.
- Current LLMs have token limitations, insufficient for generating long research reports.
- Limited web sources in existing services lead to misinformation and shallow results.
- Selective web sources can introduce bias into research tasks.

## 上游演示

> 下面是**上游原项目**的演示视频，用的是英文 Next.js 界面。
> 本仓库的界面是中文静态版，带会话侧边栏；本地运行方式见上方「如何运行」。

<a href="https://www.youtube.com/watch?v=f60rlc_QCxE" target="_blank" rel="noopener">
  <img src="https://github.com/user-attachments/assets/ac2ec55f-b487-4b3f-ae6f-b8743ad296e4" alt="Demo video" width="800" target="_blank" />
</a>

## Install as Claude Skill

Extend Claude's deep research capabilities by installing GPT Researcher as a [Claude Skill](https://skills.sh/assafelovic/gpt-researcher/gpt-researcher):

```bash
npx skills add assafelovic/gpt-researcher
```

Once installed, Claude can leverage GPT Researcher's deep research capabilities directly within your conversations.

## Architecture

The core idea is to utilize 'planner' and 'execution' agents. The planner generates research questions, while the execution agents gather relevant information. The publisher then aggregates all findings into a comprehensive report.

<div align="center">
<img align="center" height="600" src="https://github.com/assafelovic/gpt-researcher/assets/13554167/4ac896fd-63ab-4b77-9688-ff62aafcc527">
</div>

Steps:
* Create a task-specific agent based on a research query.
* Generate questions that collectively form an objective opinion on the task.
* Use a crawler agent for gathering information for each question.
* Summarize and source-track each resource.
* Filter and aggregate summaries into a final research report.

## Tutorials
 - [How it Works](https://docs.gptr.dev/blog/building-gpt-researcher)
 - [How to Install](https://www.loom.com/share/04ebffb6ed2a4520a27c3e3addcdde20?sid=da1848e8-b1f1-42d1-93c3-5b0b9c3b24ea)
 - [Live Demo](https://www.loom.com/share/6a3385db4e8747a1913dd85a7834846f?sid=a740fd5b-2aa3-457e-8fb7-86976f59f9b8)

## Features

- 📝 Generate detailed research reports using web and local documents.
- 🖼️ Smart image scraping and filtering for reports.
- 🍌 **AI-generated inline images** using Google Gemini (Nano Banana) for visual illustrations.
- 📜 Generate detailed reports exceeding 2,000 words.
- 🌐 Aggregate over 20 sources for objective conclusions.
- 🎯 Smart context filtering with [Jev](#-smart-context-filtering-with-jev), with no API key or embeddings required by default.
- 🖥️ Frontend available in lightweight (HTML/CSS/JS) and production-ready (NextJS + Tailwind) versions.
- 🔍 JavaScript-enabled web scraping.
- 📂 Maintains memory and context throughout research.
- 📄 Export reports to PDF, Word, and other formats.

## 📖 Documentation

See the [Documentation](https://docs.gptr.dev/docs/gpt-researcher/getting-started) for:
- Installation and setup guides
- Configuration and customization options
- How-To examples
- Full API references

## ⚙️ Getting Started

### Installation

1. Install Python 3.12 or later. [Guide](https://www.tutorialsteacher.com/python/install-python).
2. Clone the project and navigate to the directory:

    ```bash
    git clone https://github.com/assafelovic/gpt-researcher.git
    cd gpt-researcher
    ```

3. Set up API keys by exporting them or storing them in a `.env` file.

    ```bash
    export OPENAI_API_KEY={Your OpenAI API Key here}
    export TAVILY_API_KEY={Your Tavily API Key here}
    ```

    (Optional) For enhanced tracing and observability, you can also set:
    
    ```bash
    # export LANGCHAIN_TRACING_V2=true
    # export LANGCHAIN_API_KEY={Your LangChain API Key here}
    ```

    For custom OpenAI-compatible APIs (e.g., local models, other providers), you can also set:
    
    ```bash
    export OPENAI_BASE_URL={Your custom API base URL here}
    ```

4. Install dependencies and start the server:

    ```bash
    pip install -r requirements.txt
    python -m uvicorn main:app --reload
    ```

Visit [http://localhost:8000](http://localhost:8000) to start.

For other setups (e.g., Poetry or virtual environments), check the [Getting Started page](https://docs.gptr.dev/docs/gpt-researcher/getting-started).

## Run as PIP package
```bash
pip install gpt-researcher

```
### Example Usage:
```python
...
from gpt_researcher import GPTResearcher

query = "why is Nvidia stock going up?"
researcher = GPTResearcher(query=query)
# Conduct research on the given query
research_result = await researcher.conduct_research()
# Write the report
report = await researcher.write_report()
...
```

**For more examples and configurations, please refer to the [PIP documentation](https://docs.gptr.dev/docs/gpt-researcher/gptr/pip-package) page.**

### 🔧 MCP Client
GPT Researcher supports MCP integration to connect with specialized data sources like GitHub repositories, databases, and custom APIs. This enables research from data sources alongside web search.

```bash
export RETRIEVER=tavily,mcp  # Enable hybrid web + MCP research
```

```python
from gpt_researcher import GPTResearcher
import asyncio
import os

async def mcp_research_example():
    # Enable MCP with web search
    os.environ["RETRIEVER"] = "tavily,mcp"
    
    researcher = GPTResearcher(
        query="What are the top open source web research agents?",
        mcp_configs=[
            {
                "name": "github",
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-github"],
                "env": {"GITHUB_TOKEN": os.getenv("GITHUB_TOKEN")}
            }
        ]
    )
    
    research_result = await researcher.conduct_research()
    report = await researcher.write_report()
    return report
```

> For comprehensive MCP documentation and advanced examples, visit the [MCP Integration Guide](https://docs.gptr.dev/docs/gpt-researcher/retrievers/mcp-configs).

## 🍌 Inline Image Generation

GPT Researcher can automatically generate and embed AI-created illustrations in your research reports using Google's Gemini models (Nano Banana).

```bash
# Enable in your .env file
IMAGE_GENERATION_ENABLED=true
GOOGLE_API_KEY=your_google_api_key
IMAGE_GENERATION_MODEL=models/gemini-2.5-flash-image
```

When enabled, the system will:
1. Analyze your research context to identify visualization opportunities
2. Pre-generate 2-3 relevant images during the research phase
3. Embed them inline as the report is written

Images are generated with dark-mode styling that matches the GPT Researcher UI, featuring professional infographic aesthetics with teal accents.

[Learn more about Image Generation](https://docs.gptr.dev/docs/gpt-researcher/gptr/image_generation) in our documentation.

## ✨ Deep Research

GPT Researcher now includes Deep Research - an advanced recursive research workflow that explores topics with agentic depth and breadth. This feature employs a tree-like exploration pattern, diving deeper into subtopics while maintaining a comprehensive view of the research subject.

- 🌳 Tree-like exploration with configurable depth and breadth
- ⚡️ Concurrent processing for faster results
- 🤝 Smart context management across research branches
- ⏱️ Takes ~5 minutes per deep research
- 💰 Costs ~$0.4 per research (using `o3-mini` on "high" reasoning effort)

[Learn more about Deep Research](https://docs.gptr.dev/docs/gpt-researcher/gptr/deep_research) in our documentation.

## 🎯 Smart Context Filtering with Jev

Every research run scrapes dozens of pages, and only some of each page helps answer the question. Before anything reaches the LLM, GPT Researcher decides which passages to keep. By default it uses **[Jev](https://typesafe.ai/blog/introducing-system-one-models-and-jev)** by TypeSafe, a model that scores how useful each passage is for the question, rather than how similar its words or embedding are.

**Jev's context is 59% more relevant than embeddings, at the same cost** (73% of kept passages relevant vs 46%). We benchmarked every option on 28 research tasks, replaying the same scraped sources so that only the filter changed:

| Context filter | Relevant passages kept | Head-to-head vs embeddings | Filter time | Cost per report | Needs |
|---|---|---|---|---|---|
| **Jev** (default) | **73%** | **15 wins · 10 ties · 3 losses** | 1.7s | $0.115 | `TYPESAFE_API_KEY` |
| Keyword (fallback) | 51% | 14 wins · 8 ties · 6 losses | 0.02s | $0.116 | nothing |
| Embeddings | 46% | — | 1.0s | $0.117 | an embedding provider |
| No filter | — | 13 wins · 11 ties · 4 losses | — | $0.192 | nothing |

Writing the report takes ~45s whichever filter you use, so a run's total time moves only by the filter step. Passing every page unfiltered writes the broadest reports on open-ended questions, but costs 65% more.

**Nothing is required.** With a `TYPESAFE_API_KEY`, Jev is used. Without one, or if a Jev call fails, GPT Researcher falls back to keyword (BM25) ranking, which runs locally with no API key, model or embeddings. Embeddings remain available as an option.

```bash
export TYPESAFE_API_KEY=...   # use Jev (the default when a key is set)
export CONTEXT_FILTER=auto    # auto | jev | keyword | embeddings | none
```

See the [Context Filter docs](https://docs.gptr.dev/docs/gpt-researcher/gptr/context-filter) and the [full benchmark](evals/context_filter) for method, caveats and how to reproduce it.

## Run with Docker

> **Step 1** - [Install Docker](https://docs.gptr.dev/docs/gpt-researcher/getting-started/getting-started-with-docker)

> **Step 2** - Clone the '.env.example' file, add your API Keys to the cloned file and save the file as '.env'

> **Step 3** - Within the docker-compose file comment out services that you don't want to run with Docker.

```bash
docker-compose up --build
```

If that doesn't work, try running it without the dash:
```bash
docker compose up --build
```

> **Step 4** - By default, if you haven't uncommented anything in your docker-compose file, this flow will start 2 processes:
 - the Python server running on localhost:8000<br>
 - the React app running on localhost:3000<br>

Visit localhost:3000 on any browser and enjoy researching!


## 📄 Research on Local Documents

You can instruct the GPT Researcher to run research tasks based on your local documents. Currently supported file formats are: PDF, plain text, CSV, Excel, Markdown, PowerPoint, and Word documents.

Step 1: Add the env variable `DOC_PATH` pointing to the folder where your documents are located.

```bash
export DOC_PATH="./my-docs"
```

Step 2: 
 - If you're running the frontend app on localhost:8000, simply select "My Documents" from the "Report Source" Dropdown Options.
 - If you're running GPT Researcher with the [PIP package](https://docs.tavily.com/guides/gpt-researcher/gpt-researcher#pip-package), pass the `report_source` argument as "local" when you instantiate the `GPTResearcher` class [code sample here](https://docs.gptr.dev/docs/gpt-researcher/context/tailored-research).


## 🤖 MCP Server

We've moved our MCP server to a dedicated repository: [gptr-mcp](https://github.com/assafelovic/gptr-mcp).

The GPT Researcher MCP Server enables AI applications like Claude to conduct deep research. While LLM apps can access web search tools with MCP, GPT Researcher MCP delivers deeper, more reliable research results.

Features:
- Deep research capabilities for AI assistants
- Higher quality information with optimized context usage
- Comprehensive results with better reasoning for LLMs
- Claude Desktop integration

For detailed installation and usage instructions, please visit the [official repository](https://github.com/assafelovic/gptr-mcp).


## 👪 Multi-Agent Assistant
As AI evolves from prompt engineering and RAG to multi-agent systems, we're excited to introduce multi-agent assistants built with [LangGraph](https://python.langchain.com/v0.1/docs/langgraph/) and [AG2](https://github.com/ag2ai/ag2).

By using multi-agent frameworks, the research process can be significantly improved in depth and quality by leveraging multiple agents with specialized skills. This project showcases how a team of AI agents can work together to conduct research on a given topic, from planning to publication.

An average run generates a 5-6 page research report in multiple formats such as PDF, Docx and Markdown.

Check it out [here](https://github.com/assafelovic/gpt-researcher/tree/master/multi_agents) or head over to our documentation for [LangGraph](https://docs.gptr.dev/docs/gpt-researcher/multi_agents/langgraph) and [AG2](https://docs.gptr.dev/docs/gpt-researcher/multi_agents/ag2) for more information.

## 🔍 Observability

GPT Researcher supports **LangSmith** for enhanced tracing and observability, making it easier to debug and optimize complex multi-agent workflows.

To enable tracing:
1. Set the following environment variables:
   ```bash
   export LANGCHAIN_TRACING_V2=true
   export LANGCHAIN_API_KEY=your_api_key
   export LANGCHAIN_PROJECT="gpt-researcher"
   ```
2. Run your research tasks as usual. All LangGraph-based agent interactions will be automatically traced and visualized in your LangSmith dashboard.

## 🖥️ Frontend Applications

GPT-Researcher now features an enhanced frontend to improve the user experience and streamline the research process. The frontend offers:

- An intuitive interface for inputting research queries
- Real-time progress tracking of research tasks
- Interactive display of research findings
- Customizable settings for tailored research experiences

Two deployment options are available:
1. A lightweight static frontend served by FastAPI
2. A feature-rich NextJS application for advanced functionality

For detailed setup instructions and more information about the frontend features, please visit our [documentation page](https://docs.gptr.dev/docs/gpt-researcher/frontend/introduction).

## 🚀 Contributing
We highly welcome contributions! Please check out [contributing](https://github.com/assafelovic/gpt-researcher/blob/master/CONTRIBUTING.md) if you're interested.

Please check out our [roadmap](https://trello.com/b/3O7KBePw/gpt-researcher-roadmap) page and reach out to us via our [Discord community](https://discord.gg/QgZXvJAccX) if you're interested in joining our mission.
<a href="https://github.com/assafelovic/gpt-researcher/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=assafelovic/gpt-researcher&max=1000" />
</a>
## ✉️ Support / Contact us
- [Community Discord](https://discord.gg/spBgZmm3Xe)
- Author Email: assaf.elovic@gmail.com

## 🛡 Disclaimer

This project, GPT Researcher, is an experimental application and is provided "as-is" without any warranty, express or implied. We are sharing codes for academic purposes under the Apache 2 license. Nothing herein is academic advice, and NOT a recommendation to use in academic or research papers.

Our view on unbiased research claims:
1. The main goal of GPT Researcher is to reduce incorrect and biased facts. How? We assume that the more sites we scrape the less chances of incorrect data. By scraping multiple sites per research, and choosing the most frequent information, the chances that they are all wrong is extremely low.
2. We do not aim to eliminate biases; we aim to reduce it as much as possible. **We are here as a community to figure out the most effective human/llm interactions.**
3. In research, people also tend towards biases as most have already opinions on the topics they research about. This tool scrapes many opinions and will evenly explain diverse views that a biased person would never have read.

---

<p align="center">
<a href="https://star-history.com/#assafelovic/gpt-researcher">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=assafelovic/gpt-researcher&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=assafelovic/gpt-researcher&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=assafelovic/gpt-researcher&type=Date" />
  </picture>
</a>
</p>


<p align="right">
  <a href="#top">⬆️ Back to Top</a>
</p>
