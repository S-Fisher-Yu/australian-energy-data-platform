[English](#english) | [中文](#中文)

<a id="english"></a>

# Australian Energy Data Platform

This project integrates Australian business, emissions, power-station, geospatial, and electricity-market data into one reproducible platform. Tested Python modules and ordered Notebooks build batch outputs and a PostgreSQL/PostGIS warehouse, prepare bounded OpenElectricity messages, and drive an interactive facility map. Explicit runtime switches keep network, MQTT, subscriber, and table-replacement actions disabled by default.

![Verified interactive energy dashboard](docs/images/interactive_energy_dashboard.png)

## Key Results

| Layer | Verified outcome |
| --- | --- |
| Batch | Cleaned ABS, emissions, and power-station datasets with explicit shape and column contracts. |
| Spatial warehouse | A 4,913-row analytical table with complete geometry coverage in the verified baseline. |
| Streaming | A bounded smoke path published and received exactly three MQTT messages. |
| Dashboard | Three active facility markers with metric switching, filters, market values, and popups. |
| Validation | Generated 2026-08-10: 15 matched checkpoints and three explained source differences in the dated full-system snapshot. |

## Contents

- [Project Scope and Data](#project-scope-and-data)
- [Platform Design and Implementation](#platform-design-and-implementation)
- [Outcomes and Interpretation](#outcomes-and-interpretation)
- [Use, Reproduce, and Verify](#use-reproduce-and-verify)
- [Limitations and Reproduction Boundaries](#limitations-and-reproduction-boundaries)
- [Further Documentation](#further-documentation)
- [Licensing](#licensing)

## Project Scope and Data

### Platform Objective

Australian energy analysis combines sources with different grains, formats, and release schedules. This platform connects annual regional indicators, facility-level emissions and station records, geospatial coordinates, and five-minute electricity-market observations through one auditable workflow.

Its engineering goals are to:

1. make batch transformations explicit, testable, and reproducible;
2. persist analytical layers inside a dedicated PostgreSQL/PostGIS boundary;
3. keep credentials local and require explicit, finite controls for network, MQTT, subscriber, and table-replacement actions; and
4. connect each published result to a validation record or visible dashboard behaviour.

Raw downloads, generated datasets, locally retained baseline evidence, database dumps, execution logs, and credentials remain outside version control. [Local data storage rules](data/README.md) describe the ignored directory lifecycle.

### Data Sources and Their Roles

| Source | Input role and pipeline stage | Public reproduction | Expected variability |
| --- | --- | --- | --- |
| [ABS Data by Region 2011–24](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24) | Business, employment, building, and regional context; cleaned in batch Notebook 01. | Publicly reacquirable from the official workbook. | Changes by release and possible source revision. |
| [CER NGER publications](https://cer.gov.au/markets/reports-and-data) | Facility production, energy use, and Scope 1/2 emissions; cleaned in batch Notebook 02. | Official pre-coordinate files are public. Local snapshot required for strict baseline because `NGER_FINAL.csv` includes retained coordinate augmentation. | Annual reporting releases and later corrections can change. |
| [CER power-station and geospatial inputs](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data) | Station name, state, capacity, fuel, and coordinates; prepared in batch Notebook 02. | The official station list is public. Local snapshot required for strict baseline because `PS_FINAL.csv` and the original coordinate cache are not public. | Station registers and fresh geocoding results can change. |
| [OpenElectricity API v4](https://docs.openelectricity.org.au/api-reference/overview/) | Five-minute facility power and emissions plus regional price and demand; materialized in streaming Notebook 04. | Reacquirable through provider access with a locally configured API key; responses are not committed. | Changes with the operating roster and request window. |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | Base-map tiles used by the Notebook 05 facility map. | Publicly reacquirable under the provider's usage and attribution terms. | Tile styling and availability can change independently of analytical data. |

## Platform Design and Implementation

### End-to-End Architecture

The platform has a batch-and-spatial path and a streaming path. They meet at the interactive map: PostgreSQL supplies a read-only station-name membership set, while MQTT supplies the latest public energy observations.

```mermaid
flowchart LR
    ABS["ABS regional data"] --> NB01["Notebook 01\nabs_pipeline"]
    NGER["NGER emissions data"] --> NB02["Notebook 02\nfacility_pipeline"]
    PS["Power-station and coordinates"] --> NB02
    NB01 --> NB03["Notebook 03\nintegration + database"]
    NB02 --> NB03
    NB03 --> PG["australian_energy_portfolio\nenergy_core"]
    PG --> MV["facility_metadata_mv"]

    OE["OpenElectricity API"] --> NB04["Notebook 04\nopenelectricity_pipeline"]
    NB04 --> MQTT["mqtt_publisher\nfinite controls"]
    MQTT --> BROKER["Public broker\nunique smoke topic"]
    BROKER --> DASH["Notebook 05\ndashboard"]
    MV --> DASH
```

[Architecture details](docs/architecture.md) explain component boundaries, data flow, and runtime safety. [The data dictionary](docs/data_dictionary.md) defines each dataset's level of detail, fields, geometry, and payload contracts.

### Batch Ingestion and Data Quality

Notebook 01 uses `abs_pipeline` to discover the official ABS workbook, normalize source workbook headers and column names, retain state codes 1–8, and preserve the distinct state/year and SA2/year grains. Notebook 02 uses `facility_pipeline` to validate and standardize NGER and power-station fields while keeping coordinate-augmented strict-baseline snapshots local.

Acquisition code validates responses before caching them, and transformation contracts check required columns, shapes, state normalization, years, and numeric fields. The public workflow can reacquire official pre-coordinate inputs; it does not claim that fresh geocoding reproduces the retained coordinates exactly.

### Spatial Warehouse

Notebook 03 combines the two batch outputs through `integration` and persists them through `database`. The `energy_core` schema contains seven named analytical tables: `std_nger`, `std_ps`, `std_abs1_states`, `std_abs2_states`, `int_nger_ps`, `abs2_state_agg`, and `final_integrated`. Four spatial layers use PostGIS `geometry(Point, 4326)`, and `facility_metadata_mv` provides six dashboard lookup fields.

The mutation boundary accepts only the dedicated `australian_energy_portfolio` database, `energy_core` schema, and named project tables. Table replacement stays disabled unless its explicit runtime switch is set; the workflow does not drop the database.

### Streaming and MQTT Controls

Notebook 04 uses `openelectricity_pipeline` to validate a bounded May 2026 request, fetch facility codes in batches of at most 29, require every batch to succeed, and materialize a deterministic 13-column frame at `(timestamp, facility_code)` grain. The API key is sent only in the authorization header, and partial responses are never labelled complete.

Historical retrieval and MQTT publishing are disabled during normal Notebook execution. `mqtt_publisher` sends exactly three records in smoke mode; continuous replay additionally requires positive message and round limits. The public broker uses plaintext port 1883 and QoS 0, so a completed client send is not proof of broker or subscriber delivery.

### Interactive Dashboard

Notebook 05 uses `dashboard` to validate incoming payloads, retain the latest record per facility, and render clustered markers with Power/Emissions switching, region and fuel filters, regional market price and demand, status summaries, and escaped popups. PostgreSQL contributes station-name membership only; it does not overwrite MQTT values.

The subscriber remains disabled unless explicitly enabled. A render throttle reduces redraws, a deferred refresh makes finite bursts visible, and the interface provides **Stop Subscription** to release MQTT and database resources.

## Outcomes and Interpretation

### Batch and Spatial Outputs

The dated full-system snapshot reproduced both ABS cleaned shapes: Table 1 at 29,090 × 127 and Table 2 at 5,470 × 115. The state chart below preserves the implemented label-selection behaviour, including overlapping Australian Capital Territory geography levels, rather than presenting a corrected eight-row result.

![Verified ABS 2024 state chart](docs/images/abs_business_by_state_2024.png)

The retained strict-baseline snapshots contain 4,877 NGER rows and 36 power-station rows. Both facility-match tiers returned zero matches, so the 4,913-row integration is a concatenation of source-only records—not successful entity resolution. PostgreSQL stored `final_integrated` at 4,913 × 155 with geometry coverage of 4,913 / 4,913; `facility_metadata_mv` contained 874 rows.

![Verified NGER and power-station snapshots](docs/images/nger_power_station_baseline.png)

### Streaming and Dashboard Evidence

The historical reference contained 353 operating facilities and 710,406 publishing rows. The later verified source revision contained 340 facilities and 684,884 rows across five NEM regions for the same May 2026 window. The pipeline kept the provider's then-current `operating` roster and reported the difference instead of fabricating rows to force an obsolete count.

The bounded end-to-end smoke path published and received exactly three MQTT messages. The interactive dashboard rendered three active facility markers and verified message/facility summaries, Power/Emissions switching, region and fuel filters, market values, and popup content. The representative dashboard appears at the top of this README so the same image is not duplicated here.

### Validation Evidence

The [full validation report](docs/validation_report.md) is a dated evidence snapshot, not a claim about an unobserved current run. **Generated 2026-08-10**, it records 15 matched checkpoints, three explained source differences, no checks blocked by missing access, five Notebooks completed without error outputs, and a 98-test post-rebuild suite. Current local test counts are reported only when the tests are rerun; they are not inferred from this older snapshot.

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

本项目将澳大利亚企业统计、排放、电站、地理空间和电力市场数据整合到同一个可复现平台中。经过测试的 Python 模块与按依赖顺序组织的 Notebook 负责生成批处理结果、构建 PostgreSQL/PostGIS 数据仓库、准备有明确边界的 OpenElectricity 消息，并驱动交互式设施地图。网络访问、MQTT、订阅端和数据表替换在默认状态下均关闭，只有显式设置运行开关后才会执行。

![经过验证的交互式能源仪表板](docs/images/interactive_energy_dashboard.png)

## 核心成果

| 平台层 | 已验证结果 |
| --- | --- |
| 批处理 | 清洗 ABS、排放和电站数据，并用明确的数据形状与字段契约检查结果。 |
| 空间数据仓库 | 已验证基线中的 4,913 行记录均具有非空几何对象。 |
| 流式消息 | 有限冒烟路径固定发布并接收三条 MQTT 消息。 |
| 交互地图 | 显示三个活动设施标记，并支持指标切换、筛选、市场数值和弹窗。 |
| 验证 | 完整系统快照生成于 2026-08-10，记录 15 个一致检查点和 3 个已解释的数据源差异。 |

## 目录

- [项目范围与数据](#项目范围与数据)
- [平台设计与实现](#平台设计与实现)
- [成果与解释](#成果与解释)
- [使用、复现与验证](#使用复现与验证)
- [局限性与复现边界](#局限性与复现边界)
- [扩展文档](#扩展文档)
- [许可说明](#许可说明)

## 项目范围与数据

### 平台目标

澳大利亚能源分析需要同时处理粒度、格式和发布时间各不相同的数据。本平台用一套可审计流程连接年度区域指标、设施级排放与电站记录、地理坐标，以及五分钟频率的电力市场观测。

平台围绕以下工程目标构建：

1. 让批处理转换过程明确、可测试且可复现；
2. 将分析层限制在专用的 PostgreSQL/PostGIS 边界内；
3. 凭据只保留在本地，网络、MQTT、订阅和数据表替换必须显式启用并受到有限参数约束；
4. 每项公开结果都能追溯到验证记录或可观察的地图行为。

原始下载、生成数据、仅供本地核验的基线资料、数据库转储、执行日志和凭据均不会进入版本控制。[本地数据存储规则](data/README.md)说明了被忽略目录在数据生命周期中的用途。

### 数据来源及其作用

| 数据源 | 输入用途与所在流程 | 公开复现条件 | 预期变化 |
| --- | --- | --- | --- |
| [ABS Data by Region 2011–24](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24) | 为企业、就业、建筑和区域背景提供数据；由批处理 Notebook 01 清洗。 | 可从官方公开来源重新获取工作簿。 | 会随发布版本变化，也可能发生来源修订。 |
| [CER NGER 发布数据](https://cer.gov.au/markets/reports-and-data) | 提供设施生产、能源使用以及 Scope 1/2 排放；由批处理 Notebook 02 清洗。 | 官方未附加坐标的文件可公开获取；由于 `NGER_FINAL.csv` 包含保留的坐标增强结果，严格基线需要本地快照。 | 年度报告和后续修订可能改变内容。 |
| [CER 电站与地理空间输入](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data) | 提供电站名称、州、容量、燃料和坐标；由批处理 Notebook 02 准备。 | 官方电站清单可公开获取；由于 `PS_FINAL.csv` 和原坐标缓存不公开，严格基线需要本地快照。 | 电站清单和重新地理编码的结果都可能变化。 |
| [OpenElectricity API v4](https://docs.openelectricity.org.au/api-reference/overview/) | 提供五分钟频率的设施功率、排放及区域价格与需求；由流处理 Notebook 04 物化。 | 配置本地 API Key 后可通过供应方访问；API 响应不提交到仓库。 | 会随在运设施名单和请求时间窗变化。 |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | 为 Notebook 05 的设施地图提供底图瓦片。 | 遵守供应方使用和署名条款时可公开重新获取。 | 底图样式和可用性可能独立于分析数据发生变化。 |

## 平台设计与实现

### 端到端架构

平台包含批处理与空间路径、流处理路径，两条路径最终在交互地图汇合：PostgreSQL 提供只读的电站名称成员集合，MQTT 提供最新的公开能源观测。

```mermaid
flowchart LR
    ABS["ABS 区域数据"] --> NB01["Notebook 01\nabs_pipeline"]
    NGER["NGER 排放数据"] --> NB02["Notebook 02\nfacility_pipeline"]
    PS["电站与坐标"] --> NB02
    NB01 --> NB03["Notebook 03\nintegration + database"]
    NB02 --> NB03
    NB03 --> PG["australian_energy_portfolio\nenergy_core"]
    PG --> MV["facility_metadata_mv"]

    OE["OpenElectricity API"] --> NB04["Notebook 04\nopenelectricity_pipeline"]
    NB04 --> MQTT["mqtt_publisher\n有限控制"]
    MQTT --> BROKER["公共 Broker\n唯一冒烟主题"]
    BROKER --> DASH["Notebook 05\ndashboard"]
    MV --> DASH
```

[架构说明](docs/architecture.md)介绍组件边界、数据流和运行安全；[数据字典](docs/data_dictionary.md)定义各数据集的粒度、字段、几何对象和消息格式约定。

### 批处理接入与数据质量

Notebook 01 通过 `abs_pipeline` 定位官方 ABS 工作簿，规范源工作簿的表头和字段名称，保留州代码 1–8，并分别维持州-年份与 SA2-年份粒度。Notebook 02 通过 `facility_pipeline` 验证和标准化 NGER 与电站字段；附加坐标的严格基线快照只保留在本地。

数据获取逻辑只会缓存通过验证的响应，转换契约则检查必要字段、数据形状、州代码、年份和数值字段。公开流程可以重新取得官方未附加坐标的输入，但不会声称重新地理编码可以精确还原本地保留坐标。

### 空间数据仓库

Notebook 03 通过 `integration` 合并两项批处理结果，再由 `database` 持久化。`energy_core` schema 包含七张明确允许写入的分析表：`std_nger`、`std_ps`、`std_abs1_states`、`std_abs2_states`、`int_nger_ps`、`abs2_state_agg` 和 `final_integrated`。其中四张空间表使用 PostGIS `geometry(Point, 4326)`，`facility_metadata_mv` 为交互地图提供六个查询字段。

数据库写入边界只接受专用数据库 `australian_energy_portfolio`、`energy_core` schema 和指定项目表。只有显式设置运行开关后才允许替换项目表；整个流程不会删除数据库。

### 流式消息与 MQTT 控制

Notebook 04 通过 `openelectricity_pipeline` 验证有限的 2026 年 5 月请求窗口，将设施代码按每批最多 29 个拆分，要求所有批次成功，并按 `(timestamp, facility_code)` 粒度物化确定性的 13 字段数据集。API Key 只通过授权请求头传递，部分响应不会被标记为完整结果。

正常执行 Notebook 时，历史获取和 MQTT 发布均保持关闭。`mqtt_publisher` 在冒烟模式下固定发送三条记录；连续重放还必须同时设置正数的消息数量和重放轮数上限。公共 Broker 使用明文 1883 端口和 QoS 0，因此客户端完成发送不等于 Broker 或订阅端已经收到。

### 交互地图

Notebook 05 通过 `dashboard` 验证传入消息，为每个设施保留最新记录，并绘制聚合标记，同时提供 Power/Emissions 指标切换、地区与燃料筛选、区域市场价格和需求、状态摘要及经过转义的弹窗。PostgreSQL 只提供电站名称是否存在的判断，不会覆盖 MQTT 消息中的数值。

订阅端默认关闭，只有显式启用后才会运行。重绘节流用于减少频繁刷新，延迟的最终刷新保证有限消息可以显示在地图上；界面中的 **Stop Subscription** 用于释放 MQTT 和数据库资源。

## 成果与解释

### 批处理与空间结果

带日期的完整系统快照复现了两张 ABS 清洗表的形状：表 1 为 29,090 × 127，表 2 为 5,470 × 115。下图保留实际实现中的标签选择行为，包括澳大利亚首都领地不同地理层级产生的重叠，而不会把它描述为经过修正的八行分析。

![已验证的 ABS 2024 州级图表](docs/images/abs_business_by_state_2024.png)

本地严格基线快照包含 4,877 条 NGER 记录和 36 条电站记录。两层设施匹配均得到 0 条结果，因此 4,913 行集成表是未匹配来源记录的拼接，并不代表实体解析成功。PostgreSQL 中的 `final_integrated` 为 4,913 × 155，几何覆盖为 4,913 / 4,913；`facility_metadata_mv` 包含 874 行。

![已验证的 NGER 与电站快照](docs/images/nger_power_station_baseline.png)

### 流处理与交互地图证据

历史参考结果包含 353 个在运设施和 710,406 条发布记录；后续验证的数据源版本在相同的 2026 年 5 月时间窗内包含 340 个设施、684,884 条记录和五个 NEM 区域。流程沿用供应方当时的 `operating` 名单，并如实解释差异，没有补造记录来强行匹配已经过时的数量。

有限端到端冒烟流程固定三条 MQTT 消息并确认全部接收。交互地图呈现三个活动设施标记，并验证消息/设施摘要、Power/Emissions 切换、地区与燃料筛选、市场数值和弹窗内容。README 顶部已经展示代表性的交互地图，因此此处不重复放置同一图片。

### 验证证据

[完整验证报告](docs/validation_report.md)是一份带日期的证据快照，并不代表未经执行的当前结果。报告生成于 2026-08-10，记录 15 个一致检查点、3 个已解释的数据源差异、0 个因缺少访问权限而阻塞的检查、五个无错误输出的 Notebook，以及重建后通过的 98 项测试。本地当前测试数量只有在重新运行测试后才会报告，不会从这份较早快照中推断。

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
