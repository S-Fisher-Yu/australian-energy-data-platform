[English](#english) | [中文](#中文)

<a id="english"></a>

# Australian Energy Data Platform

An end-to-end platform that integrates public Australian regional, emissions, power-station, and electricity-market data. It combines tested batch pipelines, a PostgreSQL/PostGIS warehouse, a Message Queuing Telemetry Transport (MQTT) workflow guarded by explicit flags and limits, and an interactive facility map. The repository documents source changes, runtime safeguards, and analytical limitations alongside the results.

![Verified interactive energy dashboard](docs/images/interactive_energy_dashboard.png)

## Key Results

Verification reproduced the batch and spatial baseline. The validation report attributes the OpenElectricity count differences to changes in the provider's mutable list of operating facilities between the historical run and the later rerun.

| Checkpoint | Baseline | Verified | Status |
| --- | ---: | ---: | --- |
| ABS Table 1 | 29,090 × 127 | 29,090 × 127 | Match |
| ABS Table 2 | 5,470 × 115 | 5,470 × 115 | Match |
| NGER processed snapshot | 4,877 × 16 | 4,877 × 16 | Match |
| Power-station processed snapshot | 36 × 8 | 36 × 8 | Match |
| Exact / fallback facility matches | 0 / 0 | 0 / 0 | Match |
| Final spatial table | 4,913 × 155 | 4,913 × 155 | Match |
| Non-null PostGIS geometry | 4,913 | 4,913 | Match |
| Facility metadata view | 874 rows | 874 rows | Match |
| OpenElectricity facilities | 353 | 340 | Explained source revision |
| OpenElectricity publishing rows | 710,406 | 684,884 | Explained source revision |
| MQTT/dashboard smoke test | 3 messages / 3 markers | 3 / 3 | Match |
| Automated tests | Complete test suite | 101 passed | Match |

The OpenElectricity workflow selects facilities marked `operating` when it runs. Because this status can change, the verified rerun reports the current source revision rather than adding records to reproduce an obsolete count.

## Contents

- [Project Scope and Data](#project-scope-and-data)
- [Platform Design and Implementation](#platform-design-and-implementation)
- [Outcomes and Interpretation](#outcomes-and-interpretation)
- [Use, Reproduce, and Verify](#use-reproduce-and-verify)
- [Limitations and Reproduction Boundaries](#limitations-and-reproduction-boundaries)
- [Further Documentation](#further-documentation)
- [Licensing](#licensing)

## Project Scope and Data

### Project Overview

Australian energy analysis requires datasets with different levels of detail, formats, and release schedules. This project integrates annual Australian Bureau of Statistics (ABS) regional indicators, facility-level National Greenhouse and Energy Reporting (NGER) data, power-station metadata, and five-minute electricity records through one auditable workflow.

The repository focuses on four engineering goals:

1. make batch transformations reproducible and testable;
2. keep credentials local and restrict writes to the dedicated database, schema, and named tables;
3. require explicit commands or flags for network and MQTT actions, then cap MQTT publishing with positive message and round limits; and
4. present results through traceable validation records and an interactive facility map.

Raw downloads, generated datasets, locally retained baseline evidence, database dumps, execution logs, and credentials remain outside version control. See [the local data storage rules](data/README.md) for the ignored directory layout.

### Data Sources

| Source | Platform role | Public source |
| --- | --- | --- |
| Australian Bureau of Statistics (ABS) Data by Region 2011–24 | Business, employment, building, and regional context | [ABS methodology and downloads](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24) |
| Clean Energy Regulator (CER) NGER publications | Facility production, energy use, and Scope 1 and Scope 2 emissions | [CER reports and data](https://cer.gov.au/markets/reports-and-data) |
| CER accredited power stations | Location, state, capacity, and renewable fuel source | [Historical renewable energy data](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data) |
| OpenElectricity API v4 | Five-minute facility power, emissions, market price, and demand | [OpenElectricity API overview](https://docs.openelectricity.org.au/api-reference/overview/) |
| OpenStreetMap | Interactive map tiles | [OpenStreetMap copyright and licence](https://www.openstreetmap.org/copyright) |

This portfolio repository reconstructs and extends earlier collaborative academic work using public data, reproducible workflows, and additional validation safeguards.

## Platform Design and Implementation

### Platform Capabilities

The platform implements five connected components:

1. **Source acquisition and data quality**: locates official files, validates responses, caches API responses for explicitly limited requests, and checks required columns and data shapes.
2. **Batch data foundation**: cleans ABS, NGER, and power-station data while preserving the verified analytical baseline.
3. **Spatial energy warehouse**: writes seven named analytical tables to the `energy_core` schema, adds PostGIS point geometry with spatial reference identifier (SRID) 4326, and exposes facility metadata through a materialized view.
4. **Controlled MQTT publishing**: orders facility-time records, sends exactly three messages in smoke mode, and requires positive message and round limits for replay. Runtime state and logs do not contain credentials.
5. **Interactive facility map**: validates MQTT payloads and displays facility markers, filters, market values, status information, and power/emissions controls.

The machine-readable validation summary and reader-facing validation report record evidence for every component. The repository does not redistribute locally retained processed snapshots or complete generated datasets.

### Architecture

The interactive dashboard combines the two data paths: PostgreSQL supplies facility metadata, and MQTT supplies the latest facility readings.

```mermaid
flowchart LR
    ABS["ABS regional data"] --> BATCH["Batch cleaning and validation"]
    NGER["NGER emissions data"] --> BATCH
    PS["Power-station data"] --> BATCH
    BATCH --> PG["PostgreSQL and PostGIS\nenergy_core"]
    PG --> MV["Facility metadata view"]

    OE["OpenElectricity API"] --> STREAM["Facility-time dataset"]
    STREAM --> MQTT["Limit-controlled MQTT publisher"]
    MQTT --> BROKER["Public broker\nunique smoke topic"]
    BROKER --> DASH["Interactive dashboard"]
    MV --> DASH
```

[Architecture details](docs/architecture.md) explain component boundaries, data flow, and runtime safety. [The data dictionary](docs/data_dictionary.md) defines each dataset's level of detail, fields, geometry, and payload contracts.

## Outcomes and Interpretation

The verified outcomes are summarised in [Key Results](#key-results). The validation evidence distinguishes reproduced baseline checkpoints from changes caused by the live OpenElectricity source.

## Use, Reproduce, and Verify

### Repository Map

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

Reusable modules contain the tested logic, while the Notebooks present the steps in execution order. Builder scripts generate both streaming Notebooks deterministically so their code and documentation remain synchronized.

### Local Environment

Use Python 3.12, PostgreSQL 16, and PostGIS 3.6. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit only the ignored local `.env`. Never place real credentials in `.env.example`, Notebooks, terminal transcripts, screenshots, or chat.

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

The safety layer rejects every database except `australian_energy_portfolio`. DataFrame replacement is restricted to seven named tables inside `energy_core`.

### Batch Workflow

Exact baseline reproduction requires two ignored, locally retained processed snapshots:

```text
data/processed/batch/NGER_FINAL.csv
data/processed/batch/PS_FINAL.csv
```

The persistent geocoding cache from the earlier run is unavailable. Running geocoding again cannot prove that every coordinate would be identical, so the processed snapshots remain local baseline evidence rather than public datasets.

Run the first two batch Notebooks:

```powershell
New-Item -ItemType Directory -Force logs/notebooks | Out-Null
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/01_abs_business_data.ipynb --output 01_abs_business_data.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/02_emissions_and_power_stations.ipynb --output 02_emissions_and_power_stations.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

The spatial warehouse Notebook replaces only the seven named project tables. Enable replacement only after confirming that the target is the dedicated database:

```powershell
$env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/03_spatial_energy_warehouse.ipynb --output 03_spatial_energy_warehouse.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT -ErrorAction SilentlyContinue
}
```

The controlled rebuild creates or refreshes the seven tables and facility metadata view in `energy_core` without dropping the database.

### Streaming Workflow

Normal execution validates sanitized test fixtures without requesting historical data or publishing MQTT messages:

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_openelectricity_stream.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

Use a unique topic for the three-message smoke test:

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

Historical retrieval requires `ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL=1` and a local API key. Replay requires `ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1` plus explicit positive message and round limits. Without both limits, the replay does not start.

### Dashboard Workflow

Use two PowerShell windows with the same unique topic. Start the subscriber:

```powershell
$env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER = "1"
$env:MQTT_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
.\.venv\Scripts\python.exe -m jupyter notebook notebooks/streaming/05_interactive_energy_dashboard.ipynb
```

Run the three-message publisher in the second window:

```powershell
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_dashboard_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC -ErrorAction SilentlyContinue
}
```

Check the message count, number of unique facilities, map markers, Power/Emissions control, region and fuel filters, market values, and popup content. Select **Stop Subscription** before closing the Notebook to release MQTT and database resources.

### Verification

Run the complete automated test suite and the evidence reconciliation script:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\run_validation.py
```

The default validation command does not enable the network smoke test, execute Notebooks, or permit table replacement. Optional live actions require explicit flags. [The validation report](docs/validation_report.md) records commands, checkpoints, Notebook results, and explained source differences.

## Limitations and Reproduction Boundaries

- NGER and power-station matching produced zero exact and zero fallback matches; the 4,913-row result concatenates records rather than resolving shared facilities.
- The final wide table mixes annual NGER rows with undated power-station rows and repeats state-year ABS context.
- ABS Table 2 percentages use an unweighted state mean. Nearest-year matching can select a year later than the target and introduce look-ahead bias.
- Dashboard database matching checks whether a normalized station name exists but does not add database fields to MQTT records.
- The fuel filter uses substring matching rather than exact fuel categories.
- The public MQTT demonstration uses plaintext port 1883 and QoS 0.
- Jupyter Notebook 7 and jupyter-leaflet compatibility warnings appeared during the verified browser run, although the map interactions worked.

[The evidence and reconstruction log](docs/reconstruction_log.md) records how the strict baseline was reproduced and lists potential improvements separately from the verified baseline claims.

## Further Documentation

See the [architecture details](docs/architecture.md), [data dictionary](docs/data_dictionary.md), [validation report](docs/validation_report.md), [reconstruction log](docs/reconstruction_log.md), and [local data storage rules](data/README.md) for supporting technical and reproduction details.

## Licensing

Third-party data and repository code have separate terms:

- ABS website material is generally available under Creative Commons Attribution 4.0, subject to exclusions on the [ABS copyright page](https://www.abs.gov.au/website-privacy-copyright-and-disclaimer).
- CER website content is generally available under Creative Commons Attribution 4.0 unless a source states otherwise; see the [CER copyright policy](https://cer.gov.au/about-us/our-policies/copyright).
- OpenElectricity documents API data as CC BY-NC 4.0 unless stated otherwise; check current provider terms before commercial use.
- OpenStreetMap data uses the Open Data Commons Open Database License, and the dashboard attributes © OpenStreetMap contributors.
- `LICENSE` currently grants no open-source code licence; third-party reuse of repository code requires permission from the copyright holders.

The repository publishes no complete raw datasets, locally retained processed snapshots, API response caches, database dumps, or credentials.

---

<a id="中文"></a>

# 澳大利亚能源数据平台

这是一个整合澳大利亚区域、排放、电站和电力市场公开数据的端到端平台。项目包含经过测试的批处理管道、PostgreSQL/PostGIS 数据仓库、只有在显式开启并设置上限后才运行的消息队列遥测传输（MQTT）流程，以及交互式设施地图。仓库同时记录数据源变化、运行保护措施和分析局限。

![经过验证的交互式能源仪表板](docs/images/interactive_energy_dashboard.png)

## 核心成果

验证结果复现了批处理与空间数据基线。验证报告将 OpenElectricity 的数量差异归因于供应方“在运设施”名单在历史运行和后续重跑之间发生变化。

| 检查点 | 历史基线 | 验证结果 | 状态 |
| --- | ---: | ---: | --- |
| ABS 表 1 | 29,090 × 127 | 29,090 × 127 | 一致 |
| ABS 表 2 | 5,470 × 115 | 5,470 × 115 | 一致 |
| NGER 处理结果（本地快照） | 4,877 × 16 | 4,877 × 16 | 一致 |
| 电站处理结果（本地快照） | 36 × 8 | 36 × 8 | 一致 |
| 精确匹配 / 回退匹配设施数 | 0 / 0 | 0 / 0 | 一致 |
| 最终空间表 | 4,913 × 155 | 4,913 × 155 | 一致 |
| 非空 PostGIS 几何记录 | 4,913 | 4,913 | 一致 |
| 设施元数据视图 | 874 行 | 874 行 | 一致 |
| OpenElectricity 设施数 | 353 | 340 | 已解释的数据源变更 |
| OpenElectricity 发布记录数 | 710,406 | 684,884 | 已解释的数据源变更 |
| MQTT/仪表板冒烟测试 | 3 条消息 / 3 个标记 | 3 / 3 | 一致 |
| 自动化测试 | 完整测试套件 | 101 项通过 | 一致 |

OpenElectricity 流程会选择运行时状态为 `operating` 的设施。由于这一状态可能变化，后续重跑会报告当时的数据源版本，而不会补造记录来匹配已经过时的数量。

## 目录

- [项目范围与数据](#项目范围与数据)
- [平台设计与实现](#平台设计与实现)
- [成果与解释](#成果与解释)
- [使用、复现与验证](#使用复现与验证)
- [局限性与复现边界](#局限性与复现边界)
- [扩展文档](#扩展文档)
- [许可说明](#许可说明)

## 项目范围与数据

### 项目概述

澳大利亚能源分析需要整合详细程度、格式和发布时间各不相同的数据集。本项目通过一套可审计流程，统一处理澳大利亚统计局（ABS）年度区域指标、国家温室气体与能源报告（NGER）设施数据、电站元数据，以及每五分钟记录一次的电力市场数据。

仓库重点解决四个工程目标：

1. 使批处理转换过程可复现、可测试；
2. 将凭据保留在本地，并把数据库写入限制在专用数据库、schema 和指定数据表内；
3. 网络访问和 MQTT 操作必须通过明确的命令或开关启动，并为 MQTT 发布设置正数的消息数量和重放轮数上限；
4. 通过可核对的验证记录和交互式设施地图呈现结果。

原始下载文件、生成数据集、仅供本地核验的基线资料、数据库转储、执行日志和凭据均不会进入版本控制。[本地数据存储规则](data/README.md)说明了各忽略目录的用途。

### 数据来源

| 数据源 | 在平台中的作用 | 官方来源 |
| --- | --- | --- |
| 澳大利亚统计局（ABS）Data by Region 2011–24 | 企业、就业、建筑和区域背景 | [ABS 方法与下载](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24) |
| 清洁能源监管机构（CER）NGER 发布数据 | 设施生产、能源使用，以及范围一和范围二排放 | [CER 报告与数据](https://cer.gov.au/markets/reports-and-data) |
| CER 认证电站 | 地址、州、容量和可再生燃料来源 | [历史可再生能源数据](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data) |
| OpenElectricity API v4 | 五分钟频率的设施功率、排放、市场价格和需求 | [OpenElectricity API 概览](https://docs.openelectricity.org.au/api-reference/overview/) |
| OpenStreetMap | 交互地图底图 | [OpenStreetMap 版权与许可](https://www.openstreetmap.org/copyright) |

本作品集仓库基于早期协作完成的学术项目进行重建，并使用公开数据、可复现流程和额外的验证保护措施扩展原有方法。

## 平台设计与实现

### 平台功能

平台由五个相互连接的组件构成：

1. **数据获取与质量检查**：定位官方文件、验证响应、缓存明确限定请求范围的 API 响应，并检查必要字段和数据形状。
2. **批处理数据基础**：清洗 ABS、NGER 和电站数据，同时保留经过验证的分析基线。
3. **空间能源数据仓库**：向 `energy_core` schema 写入七张明确允许写入的分析表，添加空间参考标识符（SRID）为 4326 的 PostGIS 点几何，并通过物化视图提供设施元数据。
4. **受控 MQTT 发布**：按设施和时间排列记录；冒烟测试固定发送三条消息，重放操作必须设置消息数量和重放轮数上限；运行状态和日志不包含凭据。
5. **交互式设施地图**：验证 MQTT 消息格式，并展示设施标记、筛选器、市场数值、状态信息和功率/排放切换控件。

机器可读的验证摘要与面向读者的验证报告分别记录各组件的核验结果。本仓库不会重新分发仅在本地保留的处理结果或完整生成数据集。

### 系统架构

交互式仪表板同时使用两条数据路径：PostgreSQL 提供设施元数据，MQTT 提供最新的设施读数。

```mermaid
flowchart LR
    ABS["ABS 区域数据"] --> BATCH["批处理清洗与验证"]
    NGER["NGER 排放数据"] --> BATCH
    PS["电站数据"] --> BATCH
    BATCH --> PG["PostgreSQL 与 PostGIS\nenergy_core"]
    PG --> MV["设施元数据视图"]

    OE["OpenElectricity API"] --> STREAM["设施-时间数据集"]
    STREAM --> MQTT["带上限控制的 MQTT 发布器"]
    MQTT --> BROKER["公共 Broker\n唯一冒烟测试主题"]
    BROKER --> DASH["交互式仪表板"]
    MV --> DASH
```

[架构说明](docs/architecture.md)介绍组件边界、数据流和运行安全；[数据字典](docs/data_dictionary.md)定义各数据集的详细程度、字段、几何对象和消息格式约定。

## 成果与解释

已经核验的结果汇总在[核心成果](#核心成果)中。验证证据会区分已复现的历史基线检查点与实时 OpenElectricity 数据源变化造成的差异。

## 使用、复现与验证

### 仓库导览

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
└── data/                       # 不纳入版本控制的本地文件与存储说明
```

可复用模块保存经过测试的逻辑，Notebook 按执行顺序展示工作流程。构建脚本以确定方式生成两个流式 Notebook，确保其中的代码和说明保持同步。

### 本地环境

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

### 批处理流程

精确复现基线需要两个不会进入版本控制、仅在本地保留的处理结果：

```text
data/processed/batch/NGER_FINAL.csv
data/processed/batch/PS_FINAL.csv
```

早期运行使用的持久化地理编码缓存已经不可用。重新执行地理编码无法证明每个坐标都与原结果一致，因此这些处理结果只在本地用于基线核验，不作为公开数据集发布。

先运行前两个批处理 Notebook：

```powershell
New-Item -ItemType Directory -Force logs/notebooks | Out-Null
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/01_abs_business_data.ipynb --output 01_abs_business_data.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/02_emissions_and_power_stations.ipynb --output 02_emissions_and_power_stations.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

空间数据仓库 Notebook 只会替换七张指定的项目数据表。启用替换前，必须确认目标是专用数据库：

```powershell
$env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/03_spatial_energy_warehouse.ipynb --output 03_spatial_energy_warehouse.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT -ErrorAction SilentlyContinue
}
```

受控重建会在 `energy_core` 中创建或刷新七张数据表和设施元数据视图，但不会删除数据库。

### 流式处理流程

正常执行只验证不含敏感信息的测试数据，不会请求历史数据，也不会发布 MQTT 消息：

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_openelectricity_stream.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

如需运行固定发送三条消息的冒烟测试，请使用唯一主题：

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

历史数据获取需要设置 `ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL=1`，并在本地配置 API Key。数据重放需要设置 `ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1`，同时提供正数的消息数量和重放轮数上限；缺少任一上限时，重放不会启动。

### 仪表板操作

使用两个 PowerShell 窗口，并保证主题完全相同。先启动订阅端：

```powershell
$env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER = "1"
$env:MQTT_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
.\.venv\Scripts\python.exe -m jupyter notebook notebooks/streaming/05_interactive_energy_dashboard.ipynb
```

在第二个窗口运行只发送三条消息的发布端：

```powershell
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = "australian-energy/facility/smoke/manual-dashboard"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_dashboard_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC -ErrorAction SilentlyContinue
}
```

检查消息数量、唯一设施数量、地图标记、Power/Emissions 切换控件、地区和燃料筛选器、市场数值以及弹窗内容。关闭 Notebook 前请点击 **Stop Subscription**，释放 MQTT 与数据库资源。

### 验证流程

运行完整的自动化测试套件和证据核对脚本：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\run_validation.py
```

默认验证命令不会启动网络冒烟测试，不会执行 Notebook，也不会允许替换数据库表。所有可选实时操作都需要显式开关。[验证报告](docs/validation_report.md)记录执行命令、检查点、Notebook 结果和已经解释的数据源差异。

## 局限性与复现边界

- NGER 与电站匹配得到 0 个精确匹配和 0 个回退匹配；4,913 行结果只是把记录拼接在一起，并没有识别出两个来源中的同一设施。
- 最终宽表混合了年度 NGER 记录与没有日期的电站记录，并重复州-年份层面的 ABS 背景信息。
- ABS 表 2 百分比采用州内非加权平均。按最近年份匹配时，可能选中晚于目标年份的数据，从而产生前视偏差。
- 仪表板只检查标准化后的电站名称是否存在于数据库中，不会把数据库字段补充到 MQTT 记录。
- 燃料筛选使用子字符串匹配，而不是精确的燃料类别匹配。
- 公共 MQTT 演示使用明文 1883 端口和 QoS 0。
- 已验证的浏览器运行中出现 Jupyter Notebook 7 与 jupyter-leaflet 兼容性警告，但地图交互仍然有效。

[证据与重建日志](docs/reconstruction_log.md)记录严格基线的复现方式，并将可能的后续改进与已经验证的基线结论分开列出。

## 扩展文档

如需了解技术与复现细节，请阅读[架构说明](docs/architecture.md)、[数据字典](docs/data_dictionary.md)、[验证报告](docs/validation_report.md)、[重建日志](docs/reconstruction_log.md)和[本地数据存储规则](data/README.md)。

## 许可说明

第三方数据与仓库代码适用不同条款：

- ABS 网站资料通常适用 Creative Commons Attribution 4.0，但需遵守 [ABS 版权页面](https://www.abs.gov.au/website-privacy-copyright-and-disclaimer)列出的例外。
- CER 网站内容通常适用 Creative Commons Attribution 4.0，除非具体来源另有说明；详见 [CER 版权政策](https://cer.gov.au/about-us/our-policies/copyright)。
- OpenElectricity 将 API 数据说明为 CC BY-NC 4.0（除非另有说明）；商业用途前请核对供应方当前条款。
- OpenStreetMap 数据采用 Open Data Commons Open Database License，仪表板会标注 © OpenStreetMap contributors。
- `LICENSE` 当前未授予开源代码许可；第三方复用仓库代码需要获得版权所有者许可。

仓库不会发布完整原始数据集、仅在本地保留的处理结果、API 响应缓存、数据库转储或凭据。
