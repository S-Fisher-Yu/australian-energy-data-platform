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
| Validation | Latest successful repository validation snapshot, generated 2026-08-15: 15 matched checkpoints, 3 explained source differences, 0 blocked checks, 5 completed Notebooks, and 125 passed post-rebuild tests. |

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
| [OpenElectricity API v4](https://docs.openelectricity.org.au/api-reference/overview/) | Five-minute facility power and emissions plus regional price and demand; materialized in streaming Notebook 04. | Reacquirable through provider access with a locally configured API key; responses are not committed. | The visible operating roster can change; the workflow request window remains fixed at `[2026-05-01, 2026-05-08)`. |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | Base-map tiles used by the Notebook 05 facility map. | Publicly reacquirable under the provider's usage and attribution terms. | Tile styling and availability can change independently of analytical data. |

## Platform Design and Implementation

### End-to-End Architecture

The platform has a batch-and-spatial path and a streaming path. They meet at the interactive map: PostgreSQL supplies a read-only set of known station names for membership checks, while MQTT supplies the latest public energy observations.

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

Notebook 04 uses `openelectricity_pipeline` to validate a bounded May 2026 request, fetch facility codes in batches of at most 29, require every batch to succeed, and build a fixed-schema, deterministically ordered 13-column frame at `(timestamp, facility_code)` grain. The API key is sent only in the authorization header, and partial responses are never labelled complete.

Historical retrieval and MQTT publishing are disabled during normal Notebook execution. `mqtt_publisher` sends exactly three records in smoke mode; continuous replay additionally requires positive message and round limits. The public broker uses plaintext port 1883 and QoS 0, so a completed client send is not proof of broker or subscriber delivery.

### Interactive Dashboard

Notebook 05 uses `dashboard` to validate incoming payloads, retain the latest record per facility, and render clustered markers with Power/Emissions switching, region and fuel filters, regional market price and demand, status summaries, and popup text escaped before HTML rendering. PostgreSQL contributes station-name membership only; it does not overwrite MQTT values.

The subscriber remains disabled unless explicitly enabled. A render throttle reduces redraws, a deferred refresh makes finite bursts visible, and the interface provides **Stop Subscription** to release MQTT and database resources.

## Outcomes and Interpretation

### Batch and Spatial Outputs

In the dated full-system validation run, the two cleaned ABS outputs had these shapes: Table 1 at 29,090 × 127 and Table 2 at 5,470 × 115. The state chart below preserves the implemented label-selection behaviour, including overlapping Australian Capital Territory geography levels, rather than presenting a corrected eight-row result.

![Verified ABS 2024 state chart](docs/images/abs_business_by_state_2024.png)

The retained strict-baseline snapshots contain 4,877 NGER rows and 36 power-station rows. Both facility-match tiers returned zero matches, so the 4,913-row integration is a concatenation of source-only records—not successful entity resolution. PostgreSQL stored `final_integrated` at 4,913 × 155 with geometry coverage of 4,913 / 4,913; `facility_metadata_mv` contained 874 rows.

![Verified NGER and power-station snapshots](docs/images/nger_power_station_baseline.png)

### Streaming and Dashboard Evidence

The historical reference contained 353 operating facilities and 710,406 publishing rows. The later verified source revision contained 340 facilities and 684,884 rows across five NEM regions for the same May 2026 window. The pipeline kept the provider's then-current `operating` roster and reported the difference instead of fabricating rows to force an obsolete count.

The bounded end-to-end smoke path published and received exactly three MQTT messages. The interactive dashboard rendered three active facility markers and verified message/facility summaries, Power/Emissions switching, region and fuel filters, market values, and popup content. The representative dashboard appears at the top of this README so the same image is not duplicated here.

### Validation Evidence

The [full validation report](docs/validation_report.md) is the latest successful repository validation snapshot, generated 2026-08-15. It records 15 matched checkpoints, 3 explained source differences, 0 blocked checks, 5 completed Notebooks, and 125 passed post-rebuild tests. The 3 explained differences come from the documented OpenElectricity operating-roster drift; because upstream sources remain mutable, future reruns may differ again.

## Use, Reproduce, and Verify

### Choose a Reproduction Path

Start with the least invasive path that answers your question. Commands appear once in the relevant subsection below.

| Path | Scope | Network or database effect |
| --- | --- | --- |
| [Review repository evidence](#path-1--review-repository-evidence) | Inspect the public images, Notebooks, documentation, and dated validation evidence. | None |
| [Safe local validation](#path-2--safe-local-validation) | Install the project and run the documentation/privacy plus validation-orchestration contract tests. | No PostgreSQL connection, network access, Notebook execution, table replacement, or validation-report rewrite. |
| [Public-source partial rerun](#path-3--public-source-and-bounded-streaming-workflow) | Reacquire ABS data, rerun the fixed OpenElectricity historical window against the provider's currently visible roster, and stop after a bounded Notebook 04 publisher smoke. | Controlled local file writes plus optional bounded HTTP/MQTT access; no database build or dashboard. |
| [Strict historical baseline](#path-4--strict-historical-baseline) | Rebuild the dated batch/spatial baseline, optionally run the dashboard, then run the complete database-backed verification. | Requires local files that are not distributed in this repository; Notebook 03 replaces only seven allowlisted project tables after explicit opt-in. |

The public-source partial rerun and the strict historical baseline answer different questions. A public clone can rerun available source logic, but a public clone cannot reproduce the unpublished historical snapshots or guarantee identical values from changing upstream sources.

### From Zero on Windows

Use 64-bit Python 3.12. Path 2 does not require PostgreSQL; Path 4, the complete test suite, the validation report, and the dashboard additionally require PostgreSQL 16 with PostGIS 3.6. In PowerShell, clone the repository and create an isolated Python environment:

```powershell
git clone https://github.com/S-Fisher-Yu/australian-energy-data-platform.git
Set-Location australian-energy-data-platform
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

| Command | What it does | Cost, output, and success check |
| --- | --- | --- |
| `git clone ...` | Downloads the tracked public repository. | Network download; success creates `australian-energy-data-platform`. |
| `Set-Location ...` | Makes the repository the active PowerShell directory. | No external effect; the prompt should now point at the repository. |
| `python -m venv .venv` | Creates an isolated local Python environment. | Writes `.venv/`; success creates `.venv\Scripts\python.exe`. |
| `python.exe -m pip install -e ".[dev]"` | Installs the package and its test/Notebook tools into that environment. | Downloads packages when absent; success ends without an installation error. |
| `Copy-Item .env.example .env` | Creates the ignored local configuration only when it does not already exist. | Writes `.env` once and never overwrites an existing file. |

**Purpose:** create a clean local project environment. **Runs:** repository download, directory selection, virtual-environment creation, dependency installation, and safe configuration-template copying. **Cost or side effect:** network downloads plus local `.git/`, `.venv/`, and ignored `.env` files; no database or Notebook action. **Output:** an installed editable package in `.venv` and an optional new `.env` template copy. **Success check:** `.\.venv\Scripts\python.exe` exists, installation finishes without error, and an existing `.env` was not overwritten. **Supports:** all later local paths; it does not support analytical conclusions by itself.

Use [`.env.example`](.env.example) only as the template for the ignored local `.env` copy. Keep `POSTGRES_DB=australian_energy_portfolio`; fill `POSTGRES_PASSWORD` locally for database work and `OPENELECTRICITY_API_KEY` locally for the provider-backed fixed-window request. The remaining variable names and safe placeholders are documented in the template. Never place a real password or API key in chat, screenshots, Notebook cells, terminal transcripts, or Git.

### Repository Map

| Area | Responsibility | When it is used |
| --- | --- | --- |
| [`src/australian_energy/`](src/australian_energy/) | Tested batch, database, streaming, MQTT, and dashboard modules. | Imported by tests and all five Notebooks. |
| [`notebooks/batch/`](notebooks/batch/) | ABS acquisition, facility baseline inspection, and spatial warehouse materialization. | Notebook 01 in Path 3; Notebooks 01–03 in Path 4. |
| [`notebooks/streaming/`](notebooks/streaming/) | OpenElectricity materialization, MQTT publishing, and the interactive map. | Notebook 04 in Path 3; Notebook 05 only after the Path 4 metadata prerequisite. |
| [`sql/`](sql/) | `energy_core` schema, PostGIS objects, and facility metadata view. | Path 4 database initialization and Notebook 03. |
| [`scripts/`](scripts/) | Database setup, deterministic Notebook builders, and validation orchestration. | Path 2 does not invoke these scripts; database setup and complete validation run in Path 4. |
| [`tests/`](tests/) | Unit, contract, privacy, database-safety, and regression checks. | Two database-free files in Path 2; the complete suite only after Path 4. |
| [`docs/`](docs/) | Architecture, data dictionary, dated evidence, reconstruction notes, and public images. | Path 1 and result interpretation. |
| [`data/`](data/) | Ignored local downloads, caches, snapshots, and generated data. | Paths 3 and 4; follow the tracked storage guide. |

Reusable modules contain the tested logic; the Notebooks present it in execution order. The two streaming Notebook builders keep generated code and narrative synchronized.

<a id="path-1--review-repository-evidence"></a>

### Path 1 — Review Repository Evidence

No setup is required. Start with the dashboard image at the top of this README and the two figures and conclusions in [Outcomes and Interpretation](#outcomes-and-interpretation), then inspect the five linked Notebooks in the later paths and the dated [validation report](docs/validation_report.md). This path verifies what the repository documents; it does not claim that code has run on your computer.

<a id="path-2--safe-local-validation"></a>

### Path 2 — Safe Local Validation

Path 2 does not require PostgreSQL. It runs only two contract-focused files that do not call `run_validation.main`, open a database engine, execute a Notebook, or contact the network:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_portfolio_naming.py tests\test_validation.py -q
```

**Purpose:** validate README structure, bilingual command placement, relative links, privacy rules, validation data structures, and safety orchestration. **Runs:** `tests/test_portfolio_naming.py` and `tests/test_validation.py`; database calls inside the latter are replaced with local fakes. **Cost or side effect:** bounded CPU and filesystem reads only; no PostgreSQL, network, Notebook, project-table, or report-file side effect. **Output:** a pytest summary for these two files. **Success check:** the command exits with code 0 and no failures. **Supports:** confidence that the public documentation and validation control contracts are internally consistent; it does not validate the warehouse, full suite, or historical outputs.

<a id="path-3--public-source-and-bounded-streaming-workflow"></a>

### Path 3 — Public-Source and Bounded Streaming Workflow

This path is deliberately partial: it reacquires sources that remain publicly reachable, but it does not synthesize the missing coordinate-enhanced facility snapshots.

<a id="public-abs-batch-stage"></a>

#### Public ABS batch stage

```powershell
New-Item -ItemType Directory -Force logs/notebooks | Out-Null
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/01_abs_business_data.ipynb --output 01_abs_business_data.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

**Purpose:** reacquire and clean the public ABS workbook. **Runs:** [`01_abs_business_data.ipynb`](notebooks/batch/01_abs_business_data.ipynb), which discovers the official workbook, caches it under ignored `data/raw/batch/`, writes two cleaned CSV files, validates their contracts, and renders the state-level chart. **Cost or side effect:** bounded web download plus local files under ignored `data/` and `logs/`. **Output:** `logs/notebooks/01_abs_business_data.executed.ipynb` and the cleaned ABS outputs. **Success check:** nbconvert exits successfully and the executed Notebook reaches its validation and takeaways cells. **Supports:** reproduction of the ABS cleaning logic on the observed release; upstream revisions may change values.

#### Safe streaming stage

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_openelectricity_stream.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

**Purpose:** inspect the streaming transformation with external actions disabled. **Runs:** [`04_openelectricity_stream.ipynb`](notebooks/streaming/04_openelectricity_stream.ipynb) against sanitized fixtures. **Cost or side effect:** writes only the executed Notebook; it neither retrieves historical data nor publishes MQTT. **Output:** `logs/notebooks/04_openelectricity_stream.executed.ipynb`. **Success check:** the Notebook completes and reports the external-action switches as disabled. **Supports:** transformation and message-contract behavior, not a provider-backed historical retrieval.

To rerun the provider-backed request, configure the API key only in local `.env`, then opt in for this run. The request uses the provider's currently visible `operating` roster for the fixed historical window `[2026-05-01, 2026-05-08)` at five-minute resolution; it does not request current-period observations.

```powershell
$env:ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_fixed_window.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL -ErrorAction SilentlyContinue
}
```

**Purpose:** re-request the fixed May 2026 historical window using the roster visible at run time. **Runs:** the same Notebook with `ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL=1`; MQTT smoke and replay remain off. **Cost or side effect:** authenticated network requests and ignored API/cache/materialization files under `data/`. **Output:** the executed Notebook plus a local 13-column streaming materialization when retrieval succeeds. **Success check:** retrieval finishes without partial-result errors and reports `[2026-05-01, 2026-05-08)` plus the roster-derived facilities. **Supports:** comparison of the same historical window under a later visible operating roster; it is neither current-period data nor guaranteed strict-baseline equality.

Continuous replay is never implied by the retrieval switch. It additionally requires `ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1`, a positive `ENERGY_PLATFORM_REPLAY_MAX_MESSAGES`, and a positive `ENERGY_PLATFORM_REPLAY_MAX_ROUNDS`; without both finite limits the Notebook refuses to start replay.

#### Bounded MQTT publisher smoke

Use a unique topic for a publisher smoke test that sends exactly three messages:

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

**Purpose:** prove the bounded publisher path. **Runs:** Notebook 04 with `ENERGY_PLATFORM_RUN_MQTT_SMOKE=1` on one unique `/smoke/` topic. **Cost or side effect:** publishes exactly three messages to the configured public MQTT broker and writes an executed Notebook. **Output:** a three-message smoke summary. **Success check:** all three publishes are acknowledged. **Supports:** bounded MQTT publication, not continuous replay.

Path 3 stops after the bounded Notebook 04 publisher smoke. It does not start Notebook 05 or claim dashboard reproduction. Continue to Path 4 only when the required local baseline snapshots are available; Path 4 builds the dashboard metadata view, while an already verified local view is the alternative prerequisite for the dashboard only.

<a id="path-4--strict-historical-baseline"></a>

### Path 4 — Strict Historical Baseline

First place the two unpublished snapshots at the paths specified by the [local data storage rules](data/README.md):

```text
data/processed/batch/NGER_FINAL.csv
data/processed/batch/PS_FINAL.csv
```

These snapshots retain coordinate augmentation from the dated run. The original geocoding cache is unavailable, so fresh geocoding cannot prove coordinate equality. Do not distribute or commit these files.

Create the dedicated project database and schema before rebuilding the warehouse:

```powershell
.\.venv\Scripts\python.exe scripts\create_project_database.py
```

**Purpose:** initialize the isolated PostgreSQL/PostGIS target. **Runs:** [`create_project_database.py`](scripts/create_project_database.py), which accepts only `australian_energy_portfolio`, creates it if absent, applies the SQL files, and makes `energy_core` available. **Cost or side effect:** creates the dedicated database/schema when absent; it never drops or replaces a database. **Output:** database status, schema availability, and PostGIS version. **Success check:** all three are printed without an exception. **Supports:** a safe persistence boundary for Notebook 03 and the later dashboard metadata read.

Run the [public ABS stage](#public-abs-batch-stage) above as Notebook 01, then continue here with Notebook 02. The Notebook 01 command is not repeated. Because its URL identifies a historical ABS release, confirm the discovered workbook before treating its values as the dated baseline.

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/02_emissions_and_power_stations.ipynb --output 02_emissions_and_power_stations.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

| Notebook | Purpose and execution | Output and success check |
| --- | --- | --- |
| [`01_abs_business_data.ipynb`](notebooks/batch/01_abs_business_data.ipynb) | Acquires, cleans, and validates the dated ABS workbook. Network download occurs only when the workbook is not cached. | Cleaned ABS tables and executed Notebook; success reaches the shape/quality checks. |
| [`02_emissions_and_power_stations.ipynb`](notebooks/batch/02_emissions_and_power_stations.ipynb) | Loads the two local snapshots, validates their shapes, and prepares facility outputs without re-geocoding. | Validated facility frames and executed Notebook; success reaches its data-contract summary. |

**Purpose:** complete the dated batch inputs in their actual dependency order. **Runs:** Notebook 02 after the linked Notebook 01 step. **Cost or side effect:** reads the two unpublished local snapshots and writes an executed Notebook; no geocoding or database replacement. **Output:** all facility inputs required by Notebook 03. **Success check:** both the earlier Notebook 01 command and this Notebook 02 command exit 0. **Supports:** the batch portion of the strict baseline, subject to the source-version boundary stated above.

Verify `.env` still names `australian_energy_portfolio`, then explicitly allow only the seven project-table replacements for Notebook 03:

```powershell
$env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/03_spatial_energy_warehouse.ipynb --output 03_spatial_energy_warehouse.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT -ErrorAction SilentlyContinue
}
```

**Purpose:** rebuild the spatial analytical warehouse. **Runs:** [`03_spatial_energy_warehouse.ipynb`](notebooks/batch/03_spatial_energy_warehouse.ipynb), integrating the previous outputs, replacing only seven allowlisted tables in `energy_core`, adding geometry, and refreshing the facility metadata view. The Notebook handles the view dependency in a controlled sequence: it verifies the dedicated database, removes only `energy_core.facility_metadata_mv` when that existing view blocks replacement, and attempts to restore the prior view if rebuilding fails. **Cost or side effect:** controlled writes to the dedicated project schema; `finally` removes the temporary opt-in. **Output:** seven analytical tables, geometry, metadata view, and the executed Notebook. **Success check:** the Notebook reports the expected table summaries and complete geometry coverage. **Supports:** the dated batch/spatial results shown above; it does not prove that freshly reacquired public sources are identical to the historical snapshots.

#### Dashboard after warehouse readiness

Before starting Notebook 05, either complete Notebook 03 in Path 4, or already have a locally verified 874-row `facility_metadata_mv` in `australian_energy_portfolio.energy_core`. Creating an empty project database is not enough: Path 3 by itself does not materialize this view.

Open two PowerShell windows. Window 1 generates a new GUID-based topic for this manual run and prints it; copy the printed topic into window 2 when prompted. Start the subscriber in window 1:

```powershell
$env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER = "1"
$env:MQTT_TOPIC = "australian-energy/facility/smoke/$([guid]::NewGuid().ToString('N'))"
Write-Host "Shared MQTT topic: $env:MQTT_TOPIC"
try {
    .\.venv\Scripts\python.exe -m jupyter notebook notebooks/streaming/05_interactive_energy_dashboard.ipynb
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER, Env:MQTT_TOPIC -ErrorAction SilentlyContinue
}
```

**Purpose:** open the facility dashboard after its metadata dependency is ready. **Runs:** [`05_interactive_energy_dashboard.ipynb`](notebooks/streaming/05_interactive_energy_dashboard.ipynb) with the subscriber explicitly enabled and the verified metadata view available for its read-only lookup. **Cost or side effect:** starts a local Jupyter server, connects to MQTT, and reads facility metadata from the dedicated database; closing the server returns control to `finally`, which clears both temporary environment variables. **Output:** an interactive map in the browser plus the unique shared topic printed in window 1. **Success check:** the Notebook loads the 874-row view, then reports a broker connection and subscription to the printed topic. **Supports:** dashboard behavior only under the stated warehouse prerequisite.

In window 2, publish three messages to the identical topic:

```powershell
$sharedMqttTopic = Read-Host "Paste the shared MQTT topic printed by window 1"
$env:MQTT_TOPIC = "australian-energy/facility"
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = $sharedMqttTopic
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_dashboard_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC, Env:MQTT_TOPIC -ErrorAction SilentlyContinue
    Remove-Variable sharedMqttTopic -ErrorAction SilentlyContinue
}
```

**Purpose:** feed the ready dashboard with three fixed test messages. **Runs:** the bounded Notebook 04 publisher against the exact topic copied from window 1; its base remains `australian-energy/facility`, so the override stays inside the required `/smoke/` namespace. **Cost or side effect:** three public-broker messages and one local executed Notebook; `finally` clears the publisher switches, base `MQTT_TOPIC`, and copied shell variable. **Output:** three received records and three active map markers. **Success check:** inspect message count, unique facilities, markers, Power/Emissions switching, region and fuel filters, market values, and popup content. **Supports:** the interactive behavior shown in the recorded dashboard image, conditional on the verified metadata view. Select **Stop Subscription** before closing Notebook 05 to release MQTT and database resources.

#### Complete database-backed verification

Run these commands only after Notebook 03 has rebuilt the warehouse. The full suite connects to local PostgreSQL and requires the verified 874-row `facility_metadata_mv`; it is not a Path 2 command.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

**Purpose:** run every repository test against the completed local baseline. **Runs:** all files under `tests/`, including live PostgreSQL/PostGIS and dashboard metadata-view contracts. **Cost or side effect:** bounded CPU/filesystem work plus read-only connections to `australian_energy_portfolio`; it does not execute Notebooks or publish MQTT. **Output:** the full pytest pass/fail/skip summary. **Success check:** the command exits 0, the live 874-row metadata-view contract passes, and any skips are reviewed rather than silently treated as evidence. **Supports:** the complete tested code, database, and dashboard contracts for the prepared local baseline.

Then generate a new evidence reconciliation report:

```powershell
.\.venv\Scripts\python.exe scripts\run_validation.py
```

**Purpose:** reconcile the prepared local artifacts and database against the documented checkpoints. **Runs:** ordered focused stages, the complete pytest suite again, read-only checkpoint collection from local files/PostgreSQL, and Markdown/JSON report rendering. **Cost or side effect:** the default command connects to local PostgreSQL but does not enable network smoke, execute Notebooks, or replace tables; a successful run rewrites `docs/validation_report.md` and `docs/validation_summary.json`; only a failed run that reaches summary rendering writes diagnostics under ignored `logs/validation_failed/` while preserving those public files. Configuration loading, lock acquisition, or an unrecoverable startup error can exit earlier; use the terminal error as the diagnostic source. **Output:** a fresh dated validation report and machine-readable summary; unavailable optional evidence remains explicit. **Success check:** no stage is `FAILED`, the database/view checkpoints match, and every remaining `BLOCKED` or explained difference is read before citing the report. **Supports:** a dated statement about the evidence available in this completed local run, not an inference from the recorded snapshot.

### Success Criteria and Evidence Map

| Stage | Inspect after running | Successful observation | Conclusion supported |
| --- | --- | --- | --- |
| ABS batch | `data/processed/batch/` and `logs/notebooks/01_abs_business_data.executed.ipynb` | Two cleaned tables pass Notebook validation and the chart is rendered. | ABS acquisition, cleaning, and bounded EDA ran on the observed source version. |
| Facility baseline | `logs/notebooks/02_emissions_and_power_stations.executed.ipynb` | Both local snapshot shapes and quality contracts pass. | The unpublished dated facility inputs are internally consistent. |
| Spatial warehouse | `energy_core` plus `logs/notebooks/03_spatial_energy_warehouse.executed.ipynb` | Seven tables and the metadata view exist; geometry checks pass. | The dedicated PostgreSQL/PostGIS warehouse was rebuilt. |
| MQTT smoke | `logs/notebooks/04_mqtt_smoke.executed.ipynb` | Exactly three publishes are acknowledged on the unique topic. | The bounded publisher works. |
| Dashboard | Path 4 Notebook 05 and the [recorded dashboard evidence](#streaming-and-dashboard-evidence) above | The verified 874-row metadata view loads before three messages become three markers; controls, filters, values, and popups respond. | The subscriber and interactive map work together after the warehouse prerequisite; Path 3 alone does not support this conclusion. |
| Validation | Path 4 full-suite summary plus [`docs/validation_report.md`](docs/validation_report.md) and [`docs/validation_summary.json`](docs/validation_summary.json) | The PostgreSQL-backed 874-row view contract passes, no report stage is `FAILED`, and unavailable local-only evidence is identified rather than invented. | The complete prepared-baseline contracts pass, and the report describes only the evidence available to that run. |

## Limitations and Reproduction Boundaries

- `NGER_FINAL.csv` and `PS_FINAL.csv` are unpublished local strict-baseline snapshots; they are not recoverable from a public clone.
- The OpenElectricity roster visible at run time and its API responses can change. Re-requesting the fixed `[2026-05-01, 2026-05-08)` historical window with that visible roster therefore cannot promise exact equality with the dated materialization.
- An explained difference is an auditable source or timing boundary, not permission to invent, conceal, or force values back to the historical result.
- NGER and power-station matching produced zero exact and zero fallback matches; the 4,913-row result concatenates records rather than resolving shared facilities.
- The final wide table mixes annual NGER rows with undated power-station rows and repeats state-year ABS context.
- ABS Table 2 percentages use an unweighted state mean. Nearest-year matching can select a year later than the target and introduce look-ahead bias.
- Dashboard database matching checks whether a normalized station name exists but does not add database fields to MQTT records.
- The fuel filter uses substring matching rather than exact fuel categories.
- The public MQTT demonstration uses plaintext port 1883 and QoS 0.
- Jupyter Notebook 7 and jupyter-leaflet compatibility warnings appeared during the verified browser run, although the map interactions worked.

[The evidence and reconstruction log](docs/reconstruction_log.md) records how the strict baseline was reproduced and lists potential improvements separately from the verified baseline claims.

## Further Documentation

| Document | What it explains | Read it when |
| --- | --- | --- |
| [Architecture details](docs/architecture.md) | Component boundaries, data flow, safety gates, and deployment shape. | You need to understand or extend the system design. |
| [Data dictionary](docs/data_dictionary.md) | Analytical tables, fields, grains, and key constraints. | You are querying outputs or interpreting columns. |
| [Validation report](docs/validation_report.md) | The dated commands, checkpoints, Notebook statuses, and explained differences. | You are auditing a reported result or comparing a new run. |
| [Reconstruction log](docs/reconstruction_log.md) | Evidence provenance, reconstruction decisions, and unresolved gaps. | You need to distinguish preserved behavior from later hardening. |
| [Local data storage rules](data/README.md) | Ignored paths, snapshot requirements, caches, and safe data handling. | Before downloading, moving, generating, or checking local data. |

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
| 验证 | 当前仓库最新一次成功验证的证据快照生成于 2026-08-15：15 个一致检查点、3 个已解释的数据源差异、0 个阻塞检查、5 个完成的 Notebook，以及重建后通过的 125 项测试。 |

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
2. 将分析层持久化到专用的 PostgreSQL/PostGIS 边界内；
3. 凭据只保留在本地，网络、MQTT、订阅和数据表替换必须显式启用并受到有限参数约束；
4. 每项公开结果都能追溯到验证记录或可观察的地图行为。

原始下载、生成数据、仅供本地核验的基线资料、数据库转储、执行日志和凭据均不会进入版本控制。[本地数据存储规则](data/README.md)说明了被忽略目录在数据生命周期中的用途。

### 数据来源及其作用

| 数据源 | 输入用途与所在流程 | 公开复现条件 | 预期变化 |
| --- | --- | --- | --- |
| [ABS Data by Region 2011–24](https://www.abs.gov.au/methodologies/data-region-methodology/2011-24) | 为企业、就业、建筑和区域背景提供数据；由批处理 Notebook 01 清洗。 | 可从官方公开来源重新获取工作簿。 | 会随发布版本变化，也可能发生来源修订。 |
| [CER NGER 发布数据](https://cer.gov.au/markets/reports-and-data) | 提供设施生产、能源使用以及 Scope 1/2 排放；由批处理 Notebook 02 清洗。 | 官方未附加坐标的文件可公开获取；由于 `NGER_FINAL.csv` 包含保留的坐标增强结果，严格基线需要本地快照。 | 年度报告和后续修订可能改变内容。 |
| [CER 电站与地理空间输入](https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data/historical-large-scale-renewable-energy-supply-data) | 提供电站名称、州、容量、燃料和坐标；由批处理 Notebook 02 准备。 | 官方电站清单可公开获取；由于 `PS_FINAL.csv` 和原坐标缓存不公开，严格基线需要本地快照。 | 电站清单和重新地理编码的结果都可能变化。 |
| [OpenElectricity API v4](https://docs.openelectricity.org.au/api-reference/overview/) | 提供五分钟频率的设施功率、排放及区域价格与需求；由流处理 Notebook 04 物化。 | 配置本地 API Key 后可通过供应方访问；API 响应不提交到仓库。 | 可见的在运设施名单会变化；流程请求窗口固定为 `[2026-05-01, 2026-05-08)`。 |
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | 为 Notebook 05 的设施地图提供底图瓦片。 | 遵守供应方使用和署名条款时可公开重新获取。 | 底图样式和可用性可能独立于分析数据发生变化。 |

## 平台设计与实现

### 端到端架构

平台包含批处理与空间路径、流处理路径，两条路径最终在交互地图汇合：PostgreSQL 提供已知电站名称的只读集合，用于判断消息中的电站是否存在；MQTT 提供最新的公开能源观测。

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

Notebook 04 通过 `openelectricity_pipeline` 验证有限的 2026 年 5 月请求窗口，将设施代码按每批最多 29 个拆分，要求所有批次成功，并按 `(timestamp, facility_code)` 粒度生成结构固定、排序确定的 13 字段数据集。API Key 只通过授权请求头传递，部分响应不会被标记为完整结果。

正常执行 Notebook 时，历史获取和 MQTT 发布均保持关闭。`mqtt_publisher` 在冒烟模式下固定发送三条记录；连续重放还必须同时设置正数的消息数量和重放轮数上限。公共 Broker 使用明文 1883 端口和 QoS 0，因此客户端完成发送不等于 Broker 或订阅端已经收到。

### 交互地图

Notebook 05 通过 `dashboard` 验证传入消息，为每个设施保留最新记录，并绘制聚合标记，同时提供 Power/Emissions 指标切换、地区与燃料筛选、区域市场价格和需求、状态摘要，并在生成 HTML 前对弹窗文本进行转义。PostgreSQL 只提供电站名称是否存在的判断，不会覆盖 MQTT 消息中的数值。

订阅端默认关闭，只有显式启用后才会运行。限制重绘频率可以减少不必要的刷新，延迟的最终刷新保证有限消息可以显示在地图上；界面中的 **Stop Subscription** 用于释放 MQTT 和数据库资源。

## 成果与解释

### 批处理与空间结果

在带日期的全流程验证中，两张清洗后的 ABS 表分别为：表 1 为 29,090 × 127，表 2 为 5,470 × 115。下图保留实际实现中的标签选择行为，包括澳大利亚首都领地不同地理层级产生的重叠，而不会把它描述为经过修正的八行分析。

![已验证的 ABS 2024 州级图表](docs/images/abs_business_by_state_2024.png)

本地严格基线快照包含 4,877 条 NGER 记录和 36 条电站记录。两层设施匹配均得到 0 条结果，因此 4,913 行集成表是未匹配来源记录的拼接，并不代表实体解析成功。PostgreSQL 中的 `final_integrated` 为 4,913 × 155，几何覆盖为 4,913 / 4,913；`facility_metadata_mv` 包含 874 行。

![已验证的 NGER 与电站快照](docs/images/nger_power_station_baseline.png)

### 流处理与交互地图证据

历史参考结果包含 353 个在运设施和 710,406 条发布记录；后续验证的数据源版本在相同的 2026 年 5 月时间窗内包含 340 个设施、684,884 条记录和五个 NEM 区域。流程沿用供应方当时的 `operating` 名单，并如实解释差异，没有补造记录来强行匹配已经过时的数量。

有限端到端冒烟流程固定三条 MQTT 消息并确认全部接收。交互地图呈现三个活动设施标记，并验证消息/设施摘要、Power/Emissions 切换、地区与燃料筛选、市场数值和弹窗内容。README 顶部已经展示代表性的交互地图，因此此处不重复放置同一图片。

### 验证证据

[完整验证报告](docs/validation_report.md)是当前仓库最新一次成功验证的证据快照，生成于 2026-08-15。它记录 15 个一致检查点、3 个已解释的数据源差异、0 个阻塞检查、5 个完成的 Notebook，以及重建后通过的 125 项测试。3 个已解释差异均来自已记录的 OpenElectricity 在运设施名单漂移；由于上游来源仍会变化，未来重跑结果仍可能不同。

## 使用、复现与验证

### 先选择复现路径

先选择能够回答问题、同时影响最小的一条路径。后文只在对应步骤中给出一次命令，避免重复。

| 路径 | 可以完成什么 | 网络或数据库影响 |
| --- | --- | --- |
| [查看仓库证据](#路径-1查看仓库证据) | 阅读公开图片、Notebook、技术文档和带日期的验证证据。 | 无 |
| [安全本地验证](#路径-2安全本地验证) | 安装项目，只运行文档/隐私与验证编排契约测试。 | 不连接 PostgreSQL，不访问网络，不执行 Notebook，不替换数据表，也不重写验证报告。 |
| [公开源部分重跑](#路径-3公开源与有限流处理流程) | 重新获取 ABS，使用供应方当前可见名单重跑固定 OpenElectricity 历史窗口，并在有限 Notebook 04 发布端冒烟后停止。 | 受控的本地文件写入，以及可选的有限 HTTP/MQTT 访问；不构建数据库，也不启动地图。 |
| [严格历史基线](#路径-4严格历史基线) | 重建带日期的批处理与空间基线，可选运行地图，然后执行需要数据库的完整验证。 | 需要仓库未提供的本地文件；显式开启后，Notebook 03 只替换七张白名单项目表。 |

“公开源部分重跑”与“严格历史基线”回答的是不同问题。公开代码可以重新运行仍可获得的数据源逻辑，但仅下载公开仓库无法复现未公开的历史快照，也无法保证会变化的上游数据仍产生完全相同的数值。

### Windows 从零准备

需要 64 位 Python 3.12。路径 2 不需要 PostgreSQL；路径 4、完整测试套件、验证报告和交互地图额外需要 PostgreSQL 16 与 PostGIS 3.6。打开 PowerShell，依次克隆仓库并建立隔离环境：

```powershell
git clone https://github.com/S-Fisher-Yu/australian-energy-data-platform.git
Set-Location australian-energy-data-platform
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

| 命令 | 作用 | 成本、输出与成功判断 |
| --- | --- | --- |
| `git clone ...` | 下载公开仓库中受版本控制的文件。 | 会访问网络；成功后出现 `australian-energy-data-platform` 文件夹。 |
| `Set-Location ...` | 让 PowerShell 进入项目根目录。 | 无外部影响；命令提示符应指向仓库。 |
| `python -m venv .venv` | 创建本项目独立的 Python 环境。 | 写入 `.venv/`；成功后存在 `.venv\Scripts\python.exe`。 |
| `python.exe -m pip install -e ".[dev]"` | 在该环境中安装项目以及测试、Notebook 工具。 | 本地缺包时会下载依赖；无安装错误即成功。 |
| `Copy-Item .env.example .env` | 仅在 `.env` 不存在时创建本地配置副本。 | 只写入一次，不会覆盖已有 `.env`。 |

**用途：**建立干净的本地项目环境。**实际执行：**下载仓库、切换目录、创建虚拟环境、安装依赖，并安全复制配置模板。**成本或副作用：**网络下载以及本地 `.git/`、`.venv/` 和被忽略的 `.env` 文件；不操作数据库，也不执行 Notebook。**输出：**`.venv` 中以 editable 方式安装的项目，以及可能新建的 `.env` 模板副本。**成功检查：**存在 `.\.venv\Scripts\python.exe`，安装无报错，且已有 `.env` 没有被覆盖。**支持的结论：**为后续全部本地路径提供环境；它本身不支持任何分析结论。

只编辑本地且已被忽略的 `.env` 副本；变量和安全占位符见 [`.env.example`](.env.example)。数据库工作必须保留 `POSTGRES_DB=australian_energy_portfolio` 并在本地填写 `POSTGRES_PASSWORD`；供应方固定历史窗口请求需要在本地填写 `OPENELECTRICITY_API_KEY`。不要把真实密码或 API Key 发到聊天、截图、Notebook 单元、终端记录或 Git 中。

### 仓库导览

| 位置 | 主要职责 | 会在何时使用 |
| --- | --- | --- |
| [`src/australian_energy/`](src/australian_energy/) | 经过测试的批处理、数据库、流处理、MQTT 和地图模块。 | 测试和五个 Notebook 都会导入。 |
| [`notebooks/batch/`](notebooks/batch/) | ABS 获取、设施基线检查与空间仓库物化。 | 路径 3 使用 Notebook 01；路径 4 使用 Notebook 01–03。 |
| [`notebooks/streaming/`](notebooks/streaming/) | OpenElectricity 物化、MQTT 发布与交互地图。 | 路径 3 使用 Notebook 04；满足路径 4 元数据前置条件后才能使用 Notebook 05。 |
| [`sql/`](sql/) | `energy_core` schema、PostGIS 对象与设施元数据视图。 | 路径 4 的数据库初始化和 Notebook 03。 |
| [`scripts/`](scripts/) | 数据库初始化、确定性 Notebook 构建器与验证编排。 | 路径 2 不调用这些脚本；路径 4 执行数据库准备与完整验证。 |
| [`tests/`](tests/) | 单元、契约、隐私、数据库安全与回归检查。 | 路径 2 只运行两个无数据库文件；完成路径 4 后才运行完整套件。 |
| [`docs/`](docs/) | 架构、数据字典、带日期的证据、重建记录和公开图片。 | 路径 1 及结果解释。 |
| [`data/`](data/) | 不提交的本地下载、缓存、快照和生成数据。 | 路径 3、4；须遵守其中的数据存储说明。 |

可复用模块保存经过测试的逻辑，Notebook 按真实依赖顺序展示流程；两个流式 Notebook 的构建脚本用于保持生成代码和说明同步。

<a id="路径-1查看仓库证据"></a>

### 路径 1：查看仓库证据

无需安装环境。先查看 README 顶部的交互地图，再阅读[成果与解释](#成果与解释)中的两张图和结论；然后查看后续路径中链接的五个 Notebook，以及带日期的[验证报告](docs/validation_report.md)。这条路径只能核对仓库已经记录了什么，不能表示代码已在你的电脑上运行。

<a id="路径-2安全本地验证"></a>

### 路径 2：安全本地验证

路径 2 不需要 PostgreSQL。它只运行两个契约测试文件；这两个文件不会调用 `run_validation.main`、打开真实数据库 engine、执行 Notebook 或访问网络：

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_portfolio_naming.py tests\test_validation.py -q
```

**用途：**验证 README 结构、英中命令位置、相对链接、隐私规则，以及验证数据结构和安全编排。**实际执行：**`tests/test_portfolio_naming.py` 与 `tests/test_validation.py`；后者涉及的数据库调用均由本地 fake 替代。**成本或副作用：**仅有有限 CPU 和文件读取；不连接 PostgreSQL，不访问网络，不执行 Notebook，不操作项目表，也不改写报告文件。**输出：**这两个文件的 pytest 摘要。**成功检查：**退出码为 0 且没有失败。**支持的结论：**公开文档与验证控制契约在内部一致；它不能验证仓库、完整测试套件或历史输出。

<a id="路径-3公开源与有限流处理流程"></a>

### 路径 3：公开源与有限流处理流程

这条路径有意保持为“部分公开复现”：它可以重新获取仍公开可达的数据源，但不会伪造已经缺失的坐标增强设施快照。

<a id="公开-abs-批处理阶段"></a>

#### 公开 ABS 批处理阶段

```powershell
New-Item -ItemType Directory -Force logs/notebooks | Out-Null
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/01_abs_business_data.ipynb --output 01_abs_business_data.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

**用途：**重新获取并清洗公开 ABS 工作簿。**实际执行：**[`01_abs_business_data.ipynb`](notebooks/batch/01_abs_business_data.ipynb)会发现官方工作簿，将其缓存在已忽略的 `data/raw/batch/`，写出两张清洗表，验证数据契约并生成州级图。**成本或副作用：**有限网页下载，并在已忽略的 `data/` 与 `logs/` 下写文件。**输出：**`logs/notebooks/01_abs_business_data.executed.ipynb` 和两张清洗表。**成功检查：**nbconvert 正常退出，执行后的 Notebook 到达验证和结论单元。**支持的结论：**在本次观察到的 ABS 发布版上重跑清洗逻辑；上游修订可能改变数值。

#### 安全流处理阶段

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_openelectricity_stream.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

**用途：**在关闭外部操作的情况下检查流处理转换。**实际执行：**[`04_openelectricity_stream.ipynb`](notebooks/streaming/04_openelectricity_stream.ipynb)使用不含敏感信息的测试数据。**成本或副作用：**只写执行后的 Notebook；不获取历史数据，也不发布 MQTT。**输出：**`logs/notebooks/04_openelectricity_stream.executed.ipynb`。**成功检查：**Notebook 完成，并显示各外部操作开关均为关闭。**支持的结论：**转换和消息契约可以运行，但不代表已经完成供应方历史数据请求。

如需重新请求供应方数据，只在本地 `.env` 配置 API Key，并对本次运行显式开启。该请求使用供应方当前可见的 `operating` 名单，重新获取固定历史时间窗 `[2026-05-01, 2026-05-08)` 的五分钟数据；它不是“当前时段”观测。

```powershell
$env:ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_fixed_window.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL -ErrorAction SilentlyContinue
}
```

**用途：**使用运行时可见名单，重新请求固定的 2026 年 5 月历史窗口。**实际执行：**同一 Notebook 加上 `ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL=1`；MQTT 冒烟与重放仍关闭。**成本或副作用：**带认证的网络请求，以及 `data/` 下被忽略的 API 缓存和物化数据。**输出：**执行后的 Notebook；成功时还会生成本地 13 列流数据。**成功检查：**获取过程没有部分结果错误，并报告 `[2026-05-01, 2026-05-08)` 及由当前名单得到的设施数。**支持的结论：**比较同一历史窗口在较晚可见名单下的结果；这既不是当前时段数据，也不保证与严格基线相等。

历史获取开关不会隐式启动连续重放。连续重放还必须设置 `ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1`、正数 `ENERGY_PLATFORM_REPLAY_MAX_MESSAGES` 和正数 `ENERGY_PLATFORM_REPLAY_MAX_ROUNDS`；缺少任一有限上限时，Notebook 会拒绝开始重放。

#### 有限 MQTT 发布端冒烟

使用唯一 topic 运行一次只发送三条消息的 MQTT 发布冒烟测试：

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

**用途：**验证有明确上限的发布路径。**实际执行：**Notebook 04 在一个唯一 `/smoke/` topic 上设置 `ENERGY_PLATFORM_RUN_MQTT_SMOKE=1`。**成本或副作用：**向配置的公共 MQTT broker 发布固定三条消息，并写出执行后的 Notebook。**输出：**三条消息的冒烟摘要。**成功检查：**三次发布都收到确认。**支持的结论：**有限 MQTT 发布可用，不代表连续重放。

路径 3 到有限 Notebook 04 发布端冒烟即结束。它不会启动 Notebook 05，也不表示地图已经复现。只有具备所需本地基线快照时才继续路径 4；路径 4 会构建地图元数据视图，而已经验证的本地视图只是启动地图时的替代前置条件。

<a id="路径-4严格历史基线"></a>

### 路径 4：严格历史基线

先按照[本地数据存储规则](data/README.md)，把两份未公开快照放在指定位置：

```text
data/processed/batch/NGER_FINAL.csv
data/processed/batch/PS_FINAL.csv
```

这些快照保留了带日期运行中的坐标增强结果。原地理编码缓存已经不可用，因此重新地理编码无法证明坐标完全相等。不要分发或提交这两个文件。

重建仓库前，先创建专用项目数据库与 schema：

```powershell
.\.venv\Scripts\python.exe scripts\create_project_database.py
```

**用途：**初始化隔离的 PostgreSQL/PostGIS 目标。**实际执行：**[`create_project_database.py`](scripts/create_project_database.py)只接受 `australian_energy_portfolio`，不存在时创建该数据库，执行 SQL 文件并准备 `energy_core`。**成本或副作用：**在缺失时创建专用数据库/schema；绝不会删除或替换整个数据库。**输出：**数据库状态、schema 可用性和 PostGIS 版本。**成功检查：**三项信息均打印且没有异常。**支持的结论：**为 Notebook 03 和之后的地图元数据读取提供受保护的持久化边界。

先把上文[公开 ABS 阶段](#公开-abs-批处理阶段)作为 Notebook 01 运行，再在这里继续 Notebook 02；Notebook 01 的命令不重复列出。由于其 URL 指向历史 ABS 发布版，在把数值视为带日期基线前，应核对 Notebook 实际发现的工作簿。

```powershell
.\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/02_emissions_and_power_stations.ipynb --output 02_emissions_and_power_stations.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
```

| Notebook | 用途和实际执行 | 输出与成功检查 |
| --- | --- | --- |
| [`01_abs_business_data.ipynb`](notebooks/batch/01_abs_business_data.ipynb) | 获取、清洗并验证带日期的 ABS 工作簿；本地没有缓存时才会联网下载。 | 清洗后的 ABS 表和执行后 Notebook；成功时通过形状与质量检查。 |
| [`02_emissions_and_power_stations.ipynb`](notebooks/batch/02_emissions_and_power_stations.ipynb) | 加载两份本地快照，验证形状并准备设施结果，不重新地理编码。 | 通过契约检查的设施数据和执行后 Notebook。 |

**用途：**按实际依赖顺序完成带日期的批处理输入。**实际执行：**在已链接的 Notebook 01 步骤之后运行 Notebook 02。**成本或副作用：**读取两份未公开的本地快照并写出执行后 Notebook；不重新地理编码，也不替换数据库表。**输出：**Notebook 03 所需的完整设施输入。**成功检查：**先前的 Notebook 01 和本次 Notebook 02 命令退出码均为 0。**支持的结论：**在上述源版本边界内重建严格基线的批处理部分。

再次确认 `.env` 中的数据库名为 `australian_energy_portfolio`，再仅对 Notebook 03 临时允许七张项目表的替换：

```powershell
$env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT = "1"
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/batch/03_spatial_energy_warehouse.ipynb --output 03_spatial_energy_warehouse.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=1200
} finally {
    Remove-Item Env:ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT -ErrorAction SilentlyContinue
}
```

**用途：**重建空间分析仓库。**实际执行：**[`03_spatial_energy_warehouse.ipynb`](notebooks/batch/03_spatial_energy_warehouse.ipynb)整合前序输出，只替换 `energy_core` 中七张白名单表，添加几何对象并刷新设施元数据视图。Notebook 会按受控顺序处理视图依赖：先核验专用数据库，只在已有视图妨碍替换时移除 `energy_core.facility_metadata_mv`，重建失败时尝试恢复原有视图。**成本或副作用：**对专用项目 schema 进行受控写入；`finally` 会清理临时开关。**输出：**七张分析表、几何对象、元数据视图和执行后 Notebook。**成功检查：**Notebook 输出预期表摘要，并通过完整几何覆盖检查。**支持的结论：**重建上文带日期的批处理与空间结果；它不能证明重新获取的公开来源与历史快照相同。

#### 仓库就绪后的交互地图

启动 Notebook 05 前，必须完成路径 4 的 Notebook 03，或本地已经有经过验证的 874 行 `facility_metadata_mv`，并且该视图位于 `australian_energy_portfolio.energy_core`。只创建一个空项目数据库并不够；路径 3 本身不会物化这个视图。

打开两个 PowerShell 窗口。窗口 1 会为本次手动运行生成并打印一个新的 GUID topic；看到提示后，把窗口 1 打印的 topic 复制到窗口 2。在窗口 1 启动订阅端：

```powershell
$env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER = "1"
$env:MQTT_TOPIC = "australian-energy/facility/smoke/$([guid]::NewGuid().ToString('N'))"
Write-Host "Shared MQTT topic: $env:MQTT_TOPIC"
try {
    .\.venv\Scripts\python.exe -m jupyter notebook notebooks/streaming/05_interactive_energy_dashboard.ipynb
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER, Env:MQTT_TOPIC -ErrorAction SilentlyContinue
}
```

**用途：**在元数据依赖就绪后打开设施地图。**实际执行：**显式启用订阅端的 [`05_interactive_energy_dashboard.ipynb`](notebooks/streaming/05_interactive_energy_dashboard.ipynb)，并只读使用已经验证的元数据视图。**成本或副作用：**启动本地 Jupyter 服务、连接 MQTT，并从专用数据库读取设施元数据；关闭服务后会进入 `finally`，清除两个临时环境变量。**输出：**浏览器中的交互地图，以及窗口 1 打印的唯一共享 topic。**成功检查：**Notebook 先加载 874 行视图，再报告已连接 broker 并订阅打印出的 topic。**支持的结论：**只有在上述仓库前置条件成立时，才能验证地图行为。

在窗口 2 向相同 topic 发布三条消息：

```powershell
$sharedMqttTopic = Read-Host "粘贴窗口 1 打印的 shared MQTT topic"
$env:MQTT_TOPIC = "australian-energy/facility"
$env:ENERGY_PLATFORM_RUN_MQTT_SMOKE = "1"
$env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC = $sharedMqttTopic
try {
    .\.venv\Scripts\python.exe -m jupyter nbconvert --to notebook --execute notebooks/streaming/04_openelectricity_stream.ipynb --output 04_dashboard_smoke.executed.ipynb --output-dir logs/notebooks --ExecutePreprocessor.timeout=600
} finally {
    Remove-Item Env:ENERGY_PLATFORM_RUN_MQTT_SMOKE, Env:ENERGY_PLATFORM_MQTT_SMOKE_TOPIC, Env:MQTT_TOPIC -ErrorAction SilentlyContinue
    Remove-Variable sharedMqttTopic -ErrorAction SilentlyContinue
}
```

**用途：**用三条固定测试消息驱动已就绪的地图。**实际执行：**Notebook 04 的有限发布端向从窗口 1 复制的同一 topic 发布；其 base topic 仍为 `australian-energy/facility`，因此 override 保持在要求的 `/smoke/` 命名空间内。**成本或副作用：**三条公共 broker 消息和一个本地执行后 Notebook；`finally` 会清除发布开关、base `MQTT_TOPIC` 与复制 topic 所用的 shell 变量。**输出：**三条接收记录与三个活动地图标记。**成功检查：**检查消息数量、唯一设施、地图标记、Power/Emissions 切换、地区和燃料筛选、市场数值和弹窗。**支持的结论：**在元数据视图前置条件下，验证公开图片中展示的交互行为。关闭 Notebook 05 前必须点击 **Stop Subscription**，释放 MQTT 和数据库资源。

#### 需要数据库的完整验证

只有 Notebook 03 已经重建仓库后，才能运行以下命令。完整测试套件会连接本地 PostgreSQL，并且需要经过验证的 874 行 `facility_metadata_mv`；它不属于路径 2。

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

**用途：**针对已经准备好的本地基线运行仓库全部测试。**实际执行：**`tests/` 下的所有文件，包括真实 PostgreSQL/PostGIS 和地图元数据视图契约。**成本或副作用：**有限 CPU/文件操作，以及对 `australian_energy_portfolio` 的只读连接；不执行 Notebook，也不发布 MQTT。**输出：**完整 pytest 的通过、失败和跳过摘要。**成功检查：**命令以 0 退出，真实 874 行元数据视图契约通过，并人工查看所有跳过项，而不是把它们默认为证据。**支持的结论：**在已准备本地基线下，完整代码、数据库与地图契约通过测试。

随后生成新的证据核对报告：

```powershell
.\.venv\Scripts\python.exe scripts\run_validation.py
```

**用途：**把已准备好的本地文件和数据库与文档检查点核对。**实际执行：**有序聚焦阶段、再次运行完整 pytest、从本地文件/PostgreSQL 收集只读检查点，并渲染 Markdown/JSON 报告。**成本或副作用：**默认命令会连接本地 PostgreSQL，但不会启动网络冒烟、执行 Notebook 或替换数据表；成功运行才会重写 `docs/validation_report.md` 和 `docs/validation_summary.json`；只有进入汇总渲染阶段的失败运行才会把诊断写入已忽略的 `logs/validation_failed/`，同时保留这些公开文件。配置加载、运行锁获取或不可恢复的启动错误可能在此之前退出；此时以终端错误作为诊断来源。**输出：**新的带日期验证报告和机器可读摘要；缺失的可选证据仍会明确显示。**成功检查：**没有阶段为 `FAILED`，数据库/视图检查点一致，并在引用报告前阅读全部 `BLOCKED` 或已解释差异。**支持的结论：**只对这次已经完成的本地运行中实际可用的证据形成带日期结论，而不是从既有证据快照推断。

### 成功条件与证据定位

| 阶段 | 运行后查看 | 成功现象 | 可以支持的结论 |
| --- | --- | --- | --- |
| ABS 批处理 | `data/processed/batch/` 和 `logs/notebooks/01_abs_business_data.executed.ipynb` | 两张清洗表通过 Notebook 验证，并生成图表。 | ABS 获取、清洗与有限 EDA 已在本次观察到的源版本上运行。 |
| 设施基线 | `logs/notebooks/02_emissions_and_power_stations.executed.ipynb` | 两份本地快照的形状和质量契约通过。 | 带日期的未公开设施输入在内部一致。 |
| 空间仓库 | `energy_core` 和 `logs/notebooks/03_spatial_energy_warehouse.executed.ipynb` | 七张表和元数据视图存在，几何检查通过。 | 专用 PostgreSQL/PostGIS 仓库已重建。 |
| MQTT 冒烟 | `logs/notebooks/04_mqtt_smoke.executed.ipynb` | 唯一 topic 上固定三次发布均获确认。 | 有明确边界的发布端可用。 |
| 交互地图 | 路径 4 的 Notebook 05 和上文[已记录的地图证据](#流处理与交互地图证据) | 先成功加载经过验证的 874 行元数据视图，再由三条消息形成三个标记；切换、筛选、数值与弹窗均响应。 | 满足仓库前置条件后，订阅端和交互地图可以协同工作；路径 3 单独不能支持该结论。 |
| 验证 | 路径 4 的完整测试摘要，以及 [`docs/validation_report.md`](docs/validation_report.md) 与 [`docs/validation_summary.json`](docs/validation_summary.json) | 依赖 PostgreSQL 的 874 行视图契约通过，没有报告阶段为 `FAILED`，并明确标记缺失的本地证据而不作编造。 | 已准备基线的完整契约通过；报告只描述该次运行实际可用且经过测试的证据。 |

## 局限性与复现边界

- `NGER_FINAL.csv` 与 `PS_FINAL.csv` 是未公开的本地严格基线快照，无法仅从公开仓库恢复。
- OpenElectricity 在运行时可见的名单和 API 响应会变化。因此，使用该名单重新请求固定 `[2026-05-01, 2026-05-08)` 历史窗口，也不能承诺与带日期的历史物化结果完全一致。
- “已经解释的差异”代表可审计的数据源或时间边界，不代表可以编造、隐藏差异，或强行把当前结果改回历史数值。
- NGER 与电站匹配得到 0 个精确匹配和 0 个回退匹配；4,913 行结果只是把记录拼接在一起，并没有识别出两个来源中的同一设施。
- 最终宽表混合了年度 NGER 记录与没有日期的电站记录，并重复州-年份层面的 ABS 背景信息。
- ABS 表 2 百分比采用州内非加权平均。按最近年份匹配时，可能选中晚于目标年份的数据，从而产生前视偏差。
- 仪表板只检查标准化后的电站名称是否存在于数据库中，不会把数据库字段补充到 MQTT 记录。
- 燃料筛选使用子字符串匹配，而不是精确的燃料类别匹配。
- 公共 MQTT 演示使用明文 1883 端口和 QoS 0。
- 已验证的浏览器运行中出现 Jupyter Notebook 7 与 jupyter-leaflet 兼容性警告，但地图交互仍然有效。

[证据与重建日志](docs/reconstruction_log.md)记录严格基线的复现方式，并将可能的后续改进与已经验证的基线结论分开列出。

## 扩展文档

| 文档 | 主要说明 | 适合何时阅读 |
| --- | --- | --- |
| [架构说明](docs/architecture.md) | 组件边界、数据流、安全门和部署形态。 | 需要理解或扩展系统设计时。 |
| [数据字典](docs/data_dictionary.md) | 分析表、字段、粒度和关键约束。 | 查询结果或解释字段时。 |
| [验证报告](docs/validation_report.md) | 带日期的命令、检查点、Notebook 状态和已解释差异。 | 审计结果或比较一次新运行时。 |
| [重建日志](docs/reconstruction_log.md) | 证据来源、重建决策和未解决缺口。 | 需要区分保留行为与后续加固时。 |
| [本地数据存储规则](data/README.md) | 忽略路径、快照要求、缓存和安全数据处理。 | 下载、移动、生成或检查本地数据前。 |

## 许可说明

第三方数据与仓库代码适用不同条款：

- ABS 网站资料通常适用 Creative Commons Attribution 4.0，但需遵守 [ABS 版权页面](https://www.abs.gov.au/website-privacy-copyright-and-disclaimer)列出的例外。
- CER 网站内容通常适用 Creative Commons Attribution 4.0，除非具体来源另有说明；详见 [CER 版权政策](https://cer.gov.au/about-us/our-policies/copyright)。
- OpenElectricity 将 API 数据说明为 CC BY-NC 4.0（除非另有说明）；商业用途前请核对供应方当前条款。
- OpenStreetMap 数据采用 Open Data Commons Open Database License，仪表板会标注 © OpenStreetMap contributors。
- `LICENSE` 当前未授予开源代码许可；第三方复用仓库代码需要获得版权所有者许可。

仓库不会发布完整原始数据集、仅在本地保留的处理结果、API 响应缓存、数据库转储或凭据。
