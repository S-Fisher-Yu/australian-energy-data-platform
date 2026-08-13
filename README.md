[English](#english) | [中文](#中文)

<a id="english"></a>

# Australian Energy Data Platform

An end-to-end data platform for Australian business, emissions, power-station,
and electricity-market analysis. It combines tested batch pipelines, a
PostgreSQL/PostGIS warehouse, bounded MQTT streaming, and an interactive
facility map while keeping source revisions, runtime limits, and analytical
limitations explicit.

![Verified interactive energy dashboard](docs/images/interactive_energy_dashboard.png)

## Contents

- [Project Overview](#project-overview)
- [Key Results](#key-results)
- [Platform Capabilities](#platform-capabilities)
- [Architecture](#architecture)
- [Data Sources](#data-sources)
- [Repository Structure](#repository-structure)
- [Local Setup](#local-setup)
- [Batch Pipeline](#batch-pipeline)
- [Streaming Pipeline](#streaming-pipeline)
- [Interactive Dashboard](#interactive-dashboard)
- [Validation](#validation)
- [Limitations](#limitations)
- [Licensing](#licensing)
- [Project Background](#project-background)

## Project Overview

Australian energy analysis must reconcile sources with different grains,
formats, and release cycles. This project connects annual regional context,
facility-level production and emissions, power-station metadata, and five-minute
electricity records through one auditable workflow.

The repository focuses on four engineering goals:

1. make batch transformations reproducible and testable;
2. protect credentials and restrict database mutations;
3. keep network and streaming actions explicit and finite; and
4. present results through traceable validation evidence and an interactive map.

Raw downloads, generated datasets, private historical evidence, database dumps,
execution logs, and credentials remain outside version control. See
[the local data storage rules](data/README.md) for the ignored directory layout.

## Key Results

The reconstructed platform reproduces the verified batch and spatial baseline.
OpenElectricity counts differ only where the provider's mutable operating roster
changed between the historical run and later verification.

| Checkpoint | Baseline | Verified | Status |
| --- | ---: | ---: | --- |
| ABS Table 1 | 29,090 × 127 | 29,090 × 127 | Match |
| ABS Table 2 | 5,470 × 115 | 5,470 × 115 | Match |
| NGER augmented snapshot | 4,877 × 16 | 4,877 × 16 | Match |
| Power-station augmented snapshot | 36 × 8 | 36 × 8 | Match |
| Exact / fallback facility matches | 0 / 0 | 0 / 0 | Match |
| Final spatial table | 4,913 × 155 | 4,913 × 155 | Match |
| Non-null PostGIS geometry | 4,913 | 4,913 | Match |
| Facility metadata view | 874 rows | 874 rows | Match |
| OpenElectricity facilities | 353 | 340 | Explained source revision |
| OpenElectricity publishing rows | 710,406 | 684,884 | Explained source revision |
| Bounded MQTT/dashboard smoke | 3 messages / 3 markers | 3 / 3 | Match |
| Automated tests | All finite tests pass | 101 passed | Match |

The OpenElectricity workflow selects facilities marked `operating` at run time.
Because that roster is mutable, the platform reports the later source revision
instead of fabricating rows to force an older count.

## Platform Capabilities

The platform implements five connected components:

1. **Source acquisition and data quality** — discovers official files, validates
   responses, caches bounded API results, and checks required columns and shapes.
2. **Batch data foundation** — cleans ABS, NGER, and power-station data while
   preserving the verified analytical baseline.
3. **Spatial energy warehouse** — materializes seven allowlisted analytical
   layers in PostgreSQL and adds PostGIS point geometry with SRID 4326.
4. **Bounded energy streaming** — orders facility-time records and publishes
   explicitly limited MQTT messages with secret-free state and logs.
5. **Interactive monitoring** — validates public payloads and renders facility
   markers, filters, market values, status boxes, and metric controls.

Machine-readable and reader-facing validation reports connect these components.
The repository does not redistribute private augmented snapshots or full locally
generated datasets.

## Architecture

The batch and streaming paths meet in the interactive dashboard. PostgreSQL
supplies facility metadata; MQTT supplies the latest facility readings.

```mermaid
flowchart LR
    ABS["ABS regional data"] --> BATCH["Batch cleaning and validation"]
    NGER["NGER emissions data"] --> BATCH
    PS["Power-station data"] --> BATCH
    BATCH --> PG["PostgreSQL and PostGIS\nenergy_core"]
    PG --> MV["Facility metadata view"]

    OE["OpenElectricity API"] --> STREAM["Facility-time materialization"]
    STREAM --> MQTT["Bounded MQTT publisher"]
    MQTT --> BROKER["Public broker\nunique smoke topic"]
    BROKER --> DASH["Interactive dashboard"]
    MV --> DASH
```

[Architecture details](docs/architecture.md) explain component boundaries,
data flow, and runtime safety. [The data dictionary](docs/data_dictionary.md)
defines grains, fields, geometry, and payload contracts.

## Data Sources

| Source | Platform role | Public source |
| --- | --- | --- |
| Australian Bureau of Statistics (ABS) Data by Region 2011–24 | Business, employment, building, and regional context | [ABS methodology and downloads](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24) |
| Clean Energy Regulator (CER) NGER publications | Facility production, energy use, and scope 1/2 emissions | [CER reports and data](https://cer.gov.au/markets/reports-and-data) |
| CER accredited power stations | Location, state, capacity, and renewable fuel source | [Historical renewable energy data](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data) |
| OpenElectricity API v4 | Five-minute facility power, emissions, market price, and demand | [OpenElectricity API overview](https://docs.openelectricity.org.au/api-reference/overview/) |
| OpenStreetMap | Interactive map tiles | [OpenStreetMap copyright and licence](https://www.openstreetmap.org/copyright) |

## Repository Structure

```text
.
├── src/australian_energy/
│   ├── batch/                  # ABS, facility, integration, and database logic
│   └── streaming/              # OpenElectricity, MQTT, and dashboard logic
├── notebooks/
│   ├── batch/                  # Batch foundation and spatial warehouse
│   └── streaming/              # MQTT stream and interactive dashboard
├── sql/                        # energy_core schema, PostGIS, metadata view
├── scripts/                    # Database setup, Notebook builders, validation
├── tests/                      # Unit, database, safety, and regression tests
├── docs/                       # Architecture, dictionary, evidence, images
└── data/                       # Ignored local artifacts and storage guidance
```

Reusable modules hold the tested logic; the Notebooks provide reader-facing,
ordered workflows. Streaming Notebooks are generated deterministically from
their builder scripts so code and documentation stay synchronized.

## Local Setup

Use Python 3.12, PostgreSQL 16, and PostGIS 3.6. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit only the ignored local `.env`. Never place real credentials in
`.env.example`, Notebooks, terminal transcripts, screenshots, or chat.

```dotenv
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=australian_energy_portfolio
POSTGRES_USER=postgres
POSTGRES_PASSWORD=your_local_password_here
OPENELECTRICITY_API_KEY=your_openelectricity_api_key_here
MQTT_BROKER=broker.hivemq.com
MQTT_PORT=1883
MQTT_TOPIC=australian-energy/facility
```

Create the dedicated database and project schema:

```powershell
.\.venv\Scripts\python.exe scripts\create_project_database.py
```

The safety layer rejects every database except `australian_energy_portfolio`.
DataFrame replacement is restricted to seven named tables inside `energy_core`.

## Batch Pipeline

Strict baseline execution requires two ignored private snapshots:

```text
data/processed/batch/NGER_FINAL.csv
data/processed/batch/PS_FINAL.csv
```

The original persistent geocoding cache is unavailable. Fresh geocoding cannot
prove coordinate equivalence, so these augmented outputs remain private baseline
evidence rather than public datasets.

Run the first two batch Notebooks:

```powershell
New-Item -ItemType Directory -Force logs/notebooks | Out-Null
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/01_abs_business_data.ipynb --output 01_abs_business_data.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/02_emissions_and_power_stations.ipynb --output 02_emissions_and_power_stations.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

The spatial warehouse Notebook replaces only the seven allowlisted project
tables. Enable it only after confirming the dedicated database target:

```powershell
$env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/03_spatial_energy_warehouse.ipynb --output 03_spatial_energy_warehouse.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT -ErrorAction SilentlyContinue
}
```

The migration creates and refreshes `energy_core` without dropping the database.

## Streaming Pipeline

Normal execution validates sanitized fixtures without requesting historical data
or publishing MQTT messages:

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_openelectricity_stream.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

Use a unique topic for a bounded three-message smoke run:

```powershell
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = "australian-energy/facility/smoke/$runId"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_mqtt_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC -ErrorAction SilentlyContinue
}
```

Historical retrieval requires
`ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL=1` and a local API key. Replay requires
`ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1` plus explicit positive message and
round limits. Normal execution cannot start an unbounded loop.

## Interactive Dashboard

Use two PowerShell windows with the same unique topic. Start the subscriber:

```powershell
$env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER = "1"
$env:MQTT_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
.\.venv\Scripts\python.exe -m jupyter notebook notebooks/streaming/05_interactive_energy_dashboard.ipynb
```

Run the bounded publisher in the second window:

```powershell
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_dashboard_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC -ErrorAction SilentlyContinue
}
```

Check message count, unique facilities, marker count, Power/Emissions switching,
region and fuel filters, market values, and popup content. Select
**Stop Subscription** before closing the Notebook to release MQTT and database
resources.

## Validation

Run the full finite test suite and the evidence reconciler:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\run_validation.py
```

The default validation command does not enable network smoke, execute Notebooks,
or permit table replacement. Optional live actions remain behind explicit flags.
[The validation report](docs/validation_report.md) records commands, checkpoints,
Notebook results, and explained source differences.

## Limitations

- NGER and power-station matching produced zero exact and zero fallback matches;
  the 4,913-row result is a concatenation, not successful entity resolution.
- The final wide table mixes annual NGER rows with undated power-station rows and
  repeats state-year ABS context.
- ABS Table 2 percentages use an unweighted state mean, and nearest-year
  enrichment may select future context.
- Dashboard database matching checks normalized station-name membership but does
  not enrich MQTT records.
- Fuel filtering preserves substring behaviour.
- The public MQTT demonstration uses plaintext port 1883 and QoS 0.
- Jupyter Notebook 7 and jupyter-leaflet compatibility warnings appeared during
  the verified browser run even though map interactions worked.

[The evidence and reconstruction log](docs/reconstruction_log.md) records strict
baseline treatment and later correction candidates. Improvements remain separate
from baseline claims.

## Licensing

Third-party data and repository code have separate terms:

- ABS website material is generally available under Creative Commons
  Attribution 4.0, subject to exclusions on the
  [ABS copyright page](https://www.abs.gov.au/website-privacy-copyright-and-disclaimer).
- CER website content is generally available under Creative Commons Attribution
  4.0 unless a source states otherwise; see the
  [CER copyright policy](https://cer.gov.au/about-us/our-policies/copyright).
- OpenElectricity documents API data as CC BY-NC 4.0 unless stated otherwise;
  check current provider terms before commercial use.
- OpenStreetMap data uses the Open Data Commons Open Database License, and the
  dashboard attributes © OpenStreetMap contributors.
- `LICENSE` currently grants no open-source code licence; third-party reuse of
  repository code requires permission from the copyright holders.

The repository publishes no full raw datasets, private augmented snapshots, API
response caches, database dumps, or credentials.

## Project Background

This repository is a portfolio-focused reconstruction and methodological
extension of earlier collaborative academic work, rebuilt using public data and
reproducible workflows.

---

<a id="中文"></a>

# 澳大利亚能源数据平台

这是一个面向澳大利亚企业、排放、电站和电力市场分析的端到端数据平台。项目将经过测试的批处理管道、PostgreSQL/PostGIS 数据仓库、受限 MQTT 流式处理和可交互设施地图连接起来，并明确记录数据源变更、运行边界与分析局限。

![经过验证的交互式能源仪表板](docs/images/interactive_energy_dashboard.png)

## 目录

- [项目概述](#项目概述)
- [核心成果](#核心成果)
- [平台功能](#平台功能)
- [系统架构](#系统架构)
- [数据来源](#数据来源)
- [仓库结构](#仓库结构)
- [本地配置](#本地配置)
- [批处理管道](#批处理管道)
- [流式管道](#流式管道)
- [交互式仪表板](#交互式仪表板)
- [验证方法](#验证方法)
- [局限性](#局限性)
- [许可说明](#许可说明)
- [项目背景](#项目背景)

## 项目概述

澳大利亚能源分析需要整合粒度、格式和发布时间各不相同的数据源。本项目通过一套可审计流程，将年度区域背景、设施级生产与排放、电站元数据以及五分钟频率的电力记录连接起来。

仓库重点解决四个工程目标：

1. 让批处理转换过程可复现、可测试；
2. 保护凭据并严格限制数据库写入；
3. 让网络和流式操作必须显式开启且具有有限边界；
4. 通过可追溯验证证据和交互地图呈现结果。

原始下载、生成数据集、私人历史证据、数据库转储、执行日志和凭据均不会进入版本控制。[本地数据存储规则](data/README.md)说明了各忽略目录的用途。

## 核心成果

重新构建后的平台复现了经过验证的批处理与空间数据基线。OpenElectricity 数量差异仅来自供应方可变的在运设施名单在历史运行和后续验证之间发生变化。

| 检查点 | 历史基线 | 验证结果 | 状态 |
| --- | ---: | ---: | --- |
| ABS 表 1 | 29,090 × 127 | 29,090 × 127 | 一致 |
| ABS 表 2 | 5,470 × 115 | 5,470 × 115 | 一致 |
| NGER 增强快照 | 4,877 × 16 | 4,877 × 16 | 一致 |
| 电站增强快照 | 36 × 8 | 36 × 8 | 一致 |
| 精确匹配 / 回退匹配设施数 | 0 / 0 | 0 / 0 | 一致 |
| 最终空间表 | 4,913 × 155 | 4,913 × 155 | 一致 |
| 非空 PostGIS 几何记录 | 4,913 | 4,913 | 一致 |
| 设施元数据视图 | 874 行 | 874 行 | 一致 |
| OpenElectricity 设施数 | 353 | 340 | 已解释的数据源变更 |
| OpenElectricity 发布记录数 | 710,406 | 684,884 | 已解释的数据源变更 |
| 受限 MQTT/仪表板冒烟测试 | 3 条消息 / 3 个标记 | 3 / 3 | 一致 |
| 自动化测试 | 所有有限测试通过 | 101 项通过 | 一致 |

OpenElectricity 流程会选择运行时状态为 `operating` 的设施。由于名单可能变化，平台如实报告后续数据源版本，而不会伪造记录以强行匹配旧数量。

## 平台功能

平台由五个相互连接的组件构成：

1. **数据获取与质量检查**——发现官方文件、验证响应、缓存有限 API 结果，并检查必要字段和数据形状。
2. **批处理数据基础**——清洗 ABS、NGER 和电站数据，同时保留经过验证的分析基线。
3. **空间能源数据仓库**——在 PostgreSQL 中物化七个白名单分析层，并添加 SRID 4326 的 PostGIS 点几何。
4. **受限能源流式处理**——按设施和时间排序记录，通过明确的数量限制发布 MQTT 消息，且状态和日志不包含凭据。
5. **交互式监控**——验证公开消息载荷，并渲染设施标记、筛选器、市场数值、状态框和指标切换控件。

机器可读和面向读者的验证报告将这些组件连接起来。本仓库不会重新分发私人增强快照或完整的本地生成数据集。

## 系统架构

批处理路径与流式路径在交互式仪表板中汇合：PostgreSQL 提供设施元数据，MQTT 提供最新设施读数。

```mermaid
flowchart LR
    ABS["ABS 区域数据"] --> BATCH["批处理清洗与验证"]
    NGER["NGER 排放数据"] --> BATCH
    PS["电站数据"] --> BATCH
    BATCH --> PG["PostgreSQL 与 PostGIS\nenergy_core"]
    PG --> MV["设施元数据视图"]

    OE["OpenElectricity API"] --> STREAM["设施-时间数据物化"]
    STREAM --> MQTT["受限 MQTT 发布器"]
    MQTT --> BROKER["公共 Broker\n唯一冒烟测试主题"]
    BROKER --> DASH["交互式仪表板"]
    MV --> DASH
```

[架构说明](docs/architecture.md)介绍组件边界、数据流和运行安全；[数据字典](docs/data_dictionary.md)定义数据粒度、字段、几何对象和消息载荷约定。

## 数据来源

| 数据源 | 在平台中的作用 | 官方来源 |
| --- | --- | --- |
| 澳大利亚统计局（ABS）Data by Region 2011–24 | 企业、就业、建筑和区域背景 | [ABS 方法与下载](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24) |
| 清洁能源监管机构（CER）NGER 发布数据 | 设施生产、能源使用和范围 1/2 排放 | [CER 报告与数据](https://cer.gov.au/markets/reports-and-data) |
| CER 认证电站 | 地址、州、容量和可再生燃料来源 | [历史可再生能源数据](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data) |
| OpenElectricity API v4 | 五分钟频率的设施功率、排放、市场价格和需求 | [OpenElectricity API 概览](https://docs.openelectricity.org.au/api-reference/overview/) |
| OpenStreetMap | 交互地图底图 | [OpenStreetMap 版权与许可](https://www.openstreetmap.org/copyright) |

## 仓库结构

```text
.
├── src/australian_energy/
│   ├── batch/                  # ABS、设施、集成和数据库逻辑
│   └── streaming/              # OpenElectricity、MQTT 和仪表板逻辑
├── notebooks/
│   ├── batch/                  # 批处理基础和空间数据仓库
│   └── streaming/              # MQTT 流与交互式仪表板
├── sql/                        # energy_core、PostGIS 和元数据视图
├── scripts/                    # 数据库配置、Notebook 构建器和验证
├── tests/                      # 单元、数据库、安全和回归测试
├── docs/                       # 架构、数据字典、证据和图片
└── data/                       # 被忽略的本地产物与存储说明
```

可复用模块保存经过测试的逻辑，Notebook 提供面向读者的有序工作流。两个流式 Notebook 均由构建脚本确定性生成，确保代码和文档保持同步。

## 本地配置

本地运行需要 Python 3.12、PostgreSQL 16 和 PostGIS 3.6。在仓库根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

只编辑被忽略的本地 `.env`。不要把真实凭据写入 `.env.example`、Notebook、终端记录、截图或聊天内容。

```dotenv
POSTGRES_HOST=localhost
POSTGRES_PORT=5432
POSTGRES_DB=australian_energy_portfolio
POSTGRES_USER=postgres
POSTGRES_PASSWORD=your_local_password_here
OPENELECTRICITY_API_KEY=your_openelectricity_api_key_here
MQTT_BROKER=broker.hivemq.com
MQTT_PORT=1883
MQTT_TOPIC=australian-energy/facility
```

创建专用数据库和项目 schema：

```powershell
.\.venv\Scripts\python.exe scripts\create_project_database.py
```

安全层会拒绝 `australian_energy_portfolio` 之外的数据库。DataFrame 替换仅允许写入 `energy_core` 内七个已命名的数据表。

## 批处理管道

严格基线运行需要两个被忽略的私人快照：

```text
data/processed/batch/NGER_FINAL.csv
data/processed/batch/PS_FINAL.csv
```

原始持久化地理编码缓存不可用。重新发起地理编码无法证明坐标完全一致，因此这些增强输出仅作为私人基线证据，不作为公开数据集发布。

先运行前两个批处理 Notebook：

```powershell
New-Item -ItemType Directory -Force logs/notebooks | Out-Null
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/01_abs_business_data.ipynb --output 01_abs_business_data.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/02_emissions_and_power_stations.ipynb --output 02_emissions_and_power_stations.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

空间数据仓库 Notebook 只会替换七个白名单项目表。执行前必须确认目标是专用数据库：

```powershell
$env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/03_spatial_energy_warehouse.ipynb --output 03_spatial_energy_warehouse.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT -ErrorAction SilentlyContinue
}
```

迁移过程会创建并刷新 `energy_core`，但不会删除数据库。

## 流式管道

正常执行只验证去敏测试数据，不会请求历史数据，也不会发布 MQTT 消息：

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_openelectricity_stream.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

如需进行仅发送三条消息的冒烟测试，请使用唯一主题：

```powershell
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = "australian-energy/facility/smoke/$runId"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_mqtt_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC -ErrorAction SilentlyContinue
}
```

历史数据获取需要设置 `ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL=1` 并在本地配置 API Key。数据重放需要设置 `ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1`，同时提供正数的消息上限和轮数上限。正常执行无法启动无限循环。

## 交互式仪表板

使用两个 PowerShell 窗口，并保证主题完全相同。先启动订阅端：

```powershell
$env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER = "1"
$env:MQTT_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
.\.venv\Scripts\python.exe -m jupyter notebook notebooks/streaming/05_interactive_energy_dashboard.ipynb
```

在第二个窗口运行受限发布端：

```powershell
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_dashboard_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC -ErrorAction SilentlyContinue
}
```

检查消息数、唯一设施数、地图标记数、Power/Emissions 指标切换、地区和燃料筛选器、市场数值以及弹窗内容。关闭 Notebook 前请点击 **Stop Subscription**，释放 MQTT 与数据库资源。

## 验证方法

运行完整的有限测试套件和证据核对脚本：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\run_validation.py
```

默认验证命令不会启动网络冒烟测试、不会执行 Notebook，也不会允许替换数据库表。所有可选实时操作仍需要显式开关。[验证报告](docs/validation_report.md)记录命令、检查点、Notebook 结果和已经解释的数据源差异。

## 局限性

- NGER 与电站匹配得到 0 个精确匹配和 0 个回退匹配；4,913 行结果是拼接，而不是成功的实体解析。
- 最终宽表混合了年度 NGER 记录与没有日期的电站记录，并重复州-年份层面的 ABS 背景信息。
- ABS 表 2 百分比采用州内非加权平均，最近年份补充可能使用未来信息。
- 仪表板数据库匹配只检查标准化站点名称是否存在，不会补充 MQTT 记录字段。
- 燃料筛选保留子字符串匹配行为。
- 公共 MQTT 演示使用明文 1883 端口和 QoS 0。
- 已验证的浏览器运行中出现 Jupyter Notebook 7 与 jupyter-leaflet 兼容性警告，但地图交互仍然有效。

[证据与重建日志](docs/reconstruction_log.md)记录严格基线处理方式和后续改进候选。改进内容与基线结论保持分离。

## 许可说明

第三方数据与仓库代码适用不同条款：

- ABS 网站资料通常适用 Creative Commons Attribution 4.0，但需遵守 [ABS 版权页面](https://www.abs.gov.au/website-privacy-copyright-and-disclaimer)列出的例外。
- CER 网站内容通常适用 Creative Commons Attribution 4.0，除非具体来源另有说明；详见 [CER 版权政策](https://cer.gov.au/about-us/our-policies/copyright)。
- OpenElectricity 将 API 数据说明为 CC BY-NC 4.0（除非另有说明）；商业用途前请核对供应方当前条款。
- OpenStreetMap 数据采用 Open Data Commons Open Database License，仪表板会标注 © OpenStreetMap contributors。
- `LICENSE` 当前未授予开源代码许可；第三方复用仓库代码需要获得版权所有者许可。

仓库不会发布完整原始数据集、私人增强快照、API 响应缓存、数据库转储或凭据。

## 项目背景

本仓库是在早期协作型学术项目基础上，以作品集呈现为目标的重新构建与方法扩展，使用公开数据和可复现流程完成。
