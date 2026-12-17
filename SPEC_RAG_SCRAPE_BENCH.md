# SPEC_RAG_SCRAPE_BENCH.md

## 1. 项目目标与定位
构建开源、可复现的 Web Scraping & RAG Data Extraction API 实测压测框架 `rag-scrape-bench`。
与市面上仅靠爬取官网价格页算账的对比站不同，本框架通过真实调用各家 API，解决以下三个行业痛点：
1. **真实扣费透明化**：直接解析各厂商 API 返回的计费响应头（如 ScraperAPI 的 `sa-credit-cost`、ZenRows 的 `X-Request-Cost`）或 Run 账单元数据（Apify `usageTotalUsd` / Firecrawl `creditsUsed`），终结“文档倍率争议”。
2. **剔除假成功与计费 404**：识别“HTTP 返回 200 但正文是 Cloudflare 质询页/空壳 SPA”以及“返回 404 但厂商照常扣费”的隐藏损耗。
3. **统一有效单价并多端分发**：计算全网可横向对比的 **`Effective Cost per 1,000 Valid Pages（每千有效页真实美元成本）`**，产物同步输出 JSON（供 Astro 计算器站消费）与 Parquet + Dataset Card（自动推送至 Hugging Face Datasets 获取高权重 AI 引用）。

---

## 2. 技术栈与目录结构

- **语言与运行环境**：Python 3.11+
- **核心依赖**：`httpx[http2]`、`pydantic>=2.0`、`pyyaml`、`beautifulsoup4`、`pyarrow`、`typer`、`python-dotenv`
- **测试依赖**：`pytest`、`pytest-asyncio`、`respx`（用于零成本模拟四家厂商响应与计费头）

```text
rag-scrape-bench/
├── config/
│   ├── targets.yaml           # 分层测试靶场 URL（含内容校验规则）
│   └── pricing.yaml           # 厂商公开套餐基准单价（用于 Credit -> USD 换算）
├── src/
│   ├── __init__.py
│   ├── models.py              # Pydantic 数据模型（单次记录、汇总指标）
│   ├── validator.py           # 假 200 / Cloudflare 软拦截 / 空壳 SPA 校验器
│   ├── metrics.py             # 有效成功率、P50/P95 延迟、每千有效页真实美元成本
│   ├── exporter.py            # 产出 benchmarks.json、CSV、Parquet 与 HF Dataset Card
│   └── adapters/
│       ├── __init__.py
│       ├── base.py            # BaseAdapter 抽象基类
│       ├── scraperapi.py      # ScraperAPI 适配器（读取 sa-credit-cost）
│       ├── zenrows.py         # ZenRows 适配器（读取 X-Request-Cost）
│       ├── firecrawl.py       # Firecrawl 适配器（解析两层状态码与 creditsUsed）
│       └── apify.py           # Apify 适配器（解析 Run usageTotalUsd & computeUnits）
├── data/
│   ├── raw_runs.jsonl         # 每次请求的原始压测流水（追加写入，支持断点续跑）
│   ├── benchmarks.json        # 供 Astro 站点与账单计算器直接读取的聚合数据
│   └── hf_export/             # 专门用于同步到 Hugging Face Datasets 的干净目录
│       ├── benchmarks.parquet
│       ├── summary.csv
│       └── README.md          # 自动生成的 Hugging Face Dataset Card
├── tests/
│   ├── test_validator.py
│   ├── test_adapters.py
│   ├── test_metrics.py
│   └── test_exporter.py
├── .github/workflows/
│   └── benchmark_and_sync.yml # 手动/定时压测并自动同步 Hugging Face Datasets
├── main.py                    # Typer CLI 入口
├── .env.example
├── pyproject.toml
└── README.md
```

## 3. 核心配置文件规范

### 3.1 `config/targets.yaml`（4 层靶场设计）
每个测试 URL 必须带有确定性的内容校验规则，杜绝仅凭 HTTP 200 判成功：

* `tier_1_static`：普通静态文档/百科页（验证基础 1x 费率基准，如 2–3 个公开技术文档页）。
* `tier_2_js_spa`：强 JS 渲染页面（不执行 JS 只返回 `<div id="root"></div>` 空壳的页面，验证 `render=true` 真实渲染能力）。
* `tier_3_cloudflare`：开启 Cloudflare 防护 / Turnstile 的公开测试页与真实站点（验证高倍率扣费与绕过率）。
* `tier_4_ecommerce`：典型高反爬电商/列表页（如公开商品或价格展示页，验证生产级稳定性）。

单条 Target 结构：

```yaml
targets:
  - id: cf_sample_01
    url: https://example-protected-site.com/page
    tier: tier_3_cloudflare
    requires_js: true
    requires_antibot: true
    min_text_chars: 500
    must_contain_any: ["keyword_a", "keyword_b", "keyword_c"]   # 3 items
    must_not_contain: ["captcha", "access denied"]              # 2 items
```

### 3.2 `config/pricing.yaml`（公开套餐基准换算表）
将各家厂商的 Credit / CU 换算为标准美元单价（默认锚定最接近 $100–$300/月的中档生产套餐，并在报告中透明披露锚定套餐名与日期）：

```yaml
pricing_snapshot_date: "2026-12-17"
vendors:
  scraperapi:
    reference_plan: "Business ($299 / 3,000,000 credits)"
    usd_per_credit: 0.00009967
    billing_unit: credit
    bills_on_status: [404, 410]            # 2 items
  zenrows:
    reference_plan: "Growth ($279 / 2,000,000 credits)"
    usd_per_credit: 0.0001395
    billing_unit: credit
    bills_on_status: [403, 404, 410]       # 3 items
  firecrawl:
    reference_plan: "Standard ($99 / 100,000 credits)"
    usd_per_credit: 0.00099
    billing_unit: credit
    bills_on_status: [403, 404, 410]       # 3 items
  apify:
    reference_plan: "Starter ($19+ Pay-as-you-go / $0.30 per CU)"
    usd_per_credit: 1
    billing_unit: usd
    bills_on_status: [403, 404]            # 2 items
```

## 4. 首批 4 家厂商 Adapter 设计（`src/adapters/`）

所有 Adapter 继承 `BaseAdapter`，使用 `httpx.AsyncClient`（自动尊重环境变量 `HTTP_PROXY`/`HTTPS_PROXY`，超时默认 `60.0s`），统一返回 `RawFetchResult`：

* `vendor`: 厂商标识
* `profile`: 请求配置档位（`basic` | `js_render` | `stealth_js`）
* `api_http_status`: 厂商 API 自身返回的 HTTP 状态码
* `target_http_status`: 目标网站实际返回的状态码（若厂商提供）
* `latency_ms`: 端到端耗时（毫秒）
* `raw_body`: 返回的 HTML 或 Markdown 正文
* `billed_credits`: 从响应头或响应体提取的真实消耗额度（浮点，未知时为 `None`）
* `billed_usd_direct`: 若厂商直接返回美元成本（如 Apify `usageTotalUsd`）则填入，否则为 `None`
* `cost_source`: 计费来源标记（`"header"` | `"body_meta"` | `"estimated_fallback"`）
* `raw_billing_headers`: 原始计费相关响应头字典（留证溯源）
* `error`: 异常信息（超时/连接失败等）

### 各厂商提取细节

1. **ScraperAPI** (`scraperapi.py`)
   * 端点：`GET https://api.scraperapi.com/`
   * 参数映射：`basic`（仅 `api_key`, `url`）；`js_render`（加 `render=true`）；`stealth_js`（加 `render=true`, `premium=true`）。
   * 真实计费提取：读取响应头 `sa-credit-cost`（大小写不敏感）转为 `float`，标记 `cost_source="header"`。
   * 目标状态码：优先取 `sa-statuscode`（若无则回退到 `api_http_status`）。
2. **ZenRows** (`zenrows.py`)
   * 端点：`GET https://api.zenrows.com/v1/`
   * 参数映射：`basic`（仅 `apikey`, `url`）；`js_render`（加 `js_render=true`）；`stealth_js`（加 `js_render=true`, `premium_proxy=true`）。
   * 真实计费提取：读取响应头 `X-Request-Cost` 转为 `float`，同时记录 `X-Request-Id` 与 `Zr-Final-Url` 放入 `raw_billing_headers`。
3. **Firecrawl** (`firecrawl.py`)
   * 端点：`POST https://api.firecrawl.dev/v2/scrape`（Header: `Authorization: Bearer <key>`）
   * 请求体：`{"url": target_url, "formats": ["markdown", "html"]}`。
   * 两层状态码分离：`api_http_status` 记录外层 HTTP 状态；`target_http_status` 取 `response.json()["data"]["metadata"]["statusCode"]`。
   * 真实计费提取：优先取响应体 `data.metadata.creditsUsed`（或顶层 `creditsUsed`），缺失且 `success=true` 时按文档基础值 `1.0` 回退并标记 `cost_source="estimated_fallback"`。
4. **Apify** (`apify.py`)
   * 端点：调用官方 `apify~website-content-crawler`（或轻量 `apify~web-scraper`）异步启动并轮询 Run 状态（`GET /v2/actor-runs/{runId}`）后拉取 Dataset 首条结果。
   * 真实计费提取：直接从 Run 对象的 `usageTotalUsd` 读取真实美元消耗，同时在 `raw_billing_headers` 记录 `stats.computeUnits`，彻底解决 CU 换算黑盒问题。

## 5. 内容校验器：识别假 200 与软拦截（`src/validator.py`）
每次请求必须经过确定性校验，输出 `validation_status`（`VALID` | `BLOCKED_SOFT` | `EMPTY_SPA_SHELL` | `HTTP_ERROR` | `NETWORK_ERROR`）：

1. 网络与硬错误：`error` 非空判 `NETWORK_ERROR`；`target_http_status` 不在 `[200, 299]` 判 `HTTP_ERROR`（特别标注 `is_billable_failure=True` 如果该状态码属于厂商的 `bills_on_status` 如 404/403）。
2. 反爬软拦截特征检测（假 200 杀手）：对正文（忽略大小写）匹配以下特征，命中即判 `BLOCKED_SOFT`：
   * Cloudflare：`Just a moment...`、`cf-browser-verification`、`Attention Required! | Cloudflare`、`challenges.cloudflare.com/turnstile`
   * DataDome / PerimeterX / Akamai：`geo.captcha-delivery.com`、`px-captcha`、`Access Denied` + `Reference #`
   * 通用拦截页：正文长度小于 2,000 字符且包含 `enable javascript and cookies to continue`、`verify you are human`、`pardon our interruption`
   * 以及 `targets.yaml` 中该 URL 自定义的 `must_not_contain`。
3. 空壳 SPA 检测：使用 `BeautifulSoup` 剔除 `<script>`、`<style>`、`<noscript>` 后提取纯文本；若纯文本长度小于 `target.min_text_chars`（或正文明显包含 `You need to enable JavaScript to run this app`），判为 `EMPTY_SPA_SHELL`。
4. 目标关键词命中：若配置了 `must_contain_any`，纯文本必须至少命中其中一个词，否则判 `EMPTY_SPA_SHELL`。
5. RAG 洁净度辅助指标（可选加分项）：记录 `clean_text_chars` 与 `html_to_text_ratio`（纯文本字数 / 原始响应字节数），衡量正文信噪比。

## 6. 核心指标与有效千页成本公式（`src/metrics.py`）
按 `(vendor, tier, profile)` 维度聚合计算以下指标：

* `total_attempts`：总尝试次数
* `http_200_rate`：表面 HTTP 200 占比（展示“宣传视角”）
* `valid_success_rate`：`validation_status == "VALID"` 的占比（展示“真实可用率”）
* `fake_200_rate`：HTTP 200 但被判为 `BLOCKED_SOFT` 或 `EMPTY_SPA_SHELL` 的占比
* `billable_failure_rate`：未产出 `VALID` 内容但依然产生扣费（`billed_usd > 0`）的请求占比
* `avg_credits_per_attempt`：单次请求平均实际扣费额度（基于响应头/账单实测）
* `total_billed_usd`：该组所有请求累计真实花费美元（`billed_usd_direct` 优先，否则 `billed_credits * usd_per_credit`）
* `effective_cost_per_1k_valid_usd`（核心杀手锏指标）：

```text
if valid_count > 0:  total_billed_usd / valid_count * 1000
if valid_count == 0: null
```

(此公式自动将失败重试、计费 404 和假 200 的隐藏成本全部摊入有效页面单价。)
* `p50_latency_ms` / `p95_latency_ms`：延迟中位数与 P95。

## 7. CLI 命令与零成本 Mock 模式（`main.py`）
提供 3 个子命令，默认支持 `--mock` 模式（无需真实 API Key 即可端到端跑通全链路）：

1. `python main.py run`
   * 参数：`--vendors scraperapi,zenrows,firecrawl,apify`、`--tier all|tier_3_cloudflare`、`--profile auto|basic|js_render|stealth_js`、`--limit N`、`--concurrency 3`、`--mock`
   * 功能：并发执行压测，每完成一条立即追加写入 `data/raw_runs.jsonl`（包含 `run_id`、`timestamp_utc`）。
2. `python main.py report`
   * 功能：读取 `data/raw_runs.jsonl`，聚合计算指标，生成 `data/benchmarks.json`（含 `generated_at`、`pricing_snapshot_date`、按厂商和分层汇总的完整结构）并在终端打印 Markdown 对比表。
3. `python main.py export-hf`
   * 功能：将流水与汇总表导出为 `data/hf_export/benchmarks.parquet` 和 `data/hf_export/summary.csv`，并自动渲染标准 Hugging Face Dataset Card 到 `data/hf_export/README.md`（包含 YAML frontmatter、实测结论摘要表格、方法论说明，以及指向我们 Astro 交互式账单计算器站的占位链接 `SITE_URL`）。

## 8. Hugging Face Datasets 自动同步（`.github/workflows/benchmark_and_sync.yml`）
编写 GitHub Actions 工作流，支持 `workflow_dispatch`（手动触发，可传 `tier` 和 `mock` 参数）和每月 1 号定时触发（`cron: "0 2 1 * *"`）：

1. Checkout 仓库并安装 Python 3.11 依赖。
2. 注入 GitHub Secrets（`SCRAPERAPI_KEY`、`ZENROWS_API_KEY`、`FIRECRAWL_API_KEY`、`APIFY_TOKEN`）运行 `run` → `report` → `export-hf`。
3. 将更新后的 `data/benchmarks.json` 与 `data/hf_export/` 提交回仓库（或保留 artifact）。
4. 使用官方 Action `huggingface/hub-sync@v0.3.0` 将 `data/hf_export` 子目录同步到指定的 Hugging Face Dataset 仓库：

```yaml
- name: Sync benchmark dataset to Hugging Face Hub
  uses: huggingface/hub-sync@v0.3.0
  with:
    github_repo_id: ${{ github.repository }}
    huggingface_repo_id: ${{ vars.HF_DATASET_REPO }}
    hf_token: ${{ secrets.HF_TOKEN }}
    repo_type: dataset
    subdirectory: data/hf_export
```

## 9. 单元测试与验收标准（`tests/`）
必须使用 `pytest` + `respx` 实现以下测试用例并全部通过：

1. 计费响应头解析测试：验证 ScraperAPI 正确读取 `sa-credit-cost: 25`、ZenRows 正确读取 `X-Request-Cost: 25`、Firecrawl 正确分离外层 200 与内层 `statusCode: 403` 且记录扣费、Apify 正确读取 `usageTotalUsd`。
2. 假 200 校验测试：构造 HTTP 200 但正文含 `Just a moment...` 的 Cloudflare 页面，断言 `validation_status == "BLOCKED_SOFT"`；构造仅含 `<div id="root"></div>` 的页面，断言 `EMPTY_SPA_SHELL`。
3. 有效千页成本数学测试：模拟 10 次请求，其中 6 次 `VALID`（各扣 25 credits）、2 次 `BLOCKED_SOFT`（各扣 25 credits）、2 次计费 `404`（各扣 10 credits），验证 `total_billed_usd` 和 `effective_cost_per_1k_valid_usd` 计算分毫不差。
4. 端到端 Mock 链路验收：运行 `python main.py run --mock --limit 4 && python main.py report && python main.py export-hf`，验证 `benchmarks.json`、`benchmarks.parquet` 和 `data/hf_export/README.md` 均正常生成且 Parquet 可被 `pyarrow.parquet.read_table` 正确读回。

---

## 附：给 Claude Code 的开工指令

> 请阅读 `SPEC_RAG_SCRAPE_BENCH.md`，完整初始化并实现 `rag-scrape-bench` 项目。实现后请运行 `pytest` 确保所有单元测试通过，并执行一次端到端零成本验收命令 `python main.py run --mock --limit 4 && python main.py report && python main.py export-hf`，确认 `data/benchmarks.json`、`data/hf_export/benchmarks.parquet` 和 `data/hf_export/README.md` 全部正常生成后向我汇报。

小提示：Phase 1 跑真实压测前，各家官网都有免费试用额度（ZenRows 免费 5,000 credits、ScraperAPI 免费 5,000 credits、Firecrawl 免费 500 credits、Apify 每月送 $5 免费额度）。
