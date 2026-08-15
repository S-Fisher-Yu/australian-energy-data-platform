# How the Australian energy data platform works

This document explains how the platform connects batch processing, spatial persistence, real-time streaming, and an interactive map. Each component has a bounded responsibility and a testable interface.

## System context

The platform has two runtime paths. The batch path builds facility and regional context in PostgreSQL/PostGIS. The streaming path materializes five-minute electricity records and publishes them to the dashboard through Message Queuing Telemetry Transport (MQTT).

```mermaid
flowchart LR
    subgraph SOURCE["Source layer"]
        ABS["ABS Data by Region"]
        NGER["CER NGER publications"]
        PS["CER power stations"]
        OE["OpenElectricity API v4"]
        SNAP["Unpublished augmented snapshots"]
    end

    subgraph BATCH["Batch data foundation"]
        AC["ABS cleaning and validation"]
        FC["Facility cleaning and cached coordinates"]
        INT["Cross-source integration"]
    end

    subgraph STORE["Spatial energy warehouse"]
        PG["PostgreSQL 16"]
        GIS["PostGIS points\nSRID 4326"]
        MV["facility_metadata_mv"]
    end

    subgraph STREAM["Real-time energy streaming"]
        CACHE["Ignored JSON and CSV cache"]
        MAT["13-column facility-time frame"]
        PUB["Bounded MQTT publisher"]
        BROKER["Public HiveMQ broker\nport 1883 and QoS 0"]
        SUB["Validated subscriber and state"]
    end

    subgraph VIEW["Interactive energy monitoring"]
        MAP["Jupyter and ipyleaflet dashboard"]
        OSM["OpenStreetMap tiles"]
    end

    ABS --> AC
    NGER -. "pre-coordinate input" .-> FC
    PS -. "pre-coordinate input" .-> FC
    SNAP --> FC
    AC --> INT
    FC --> INT
    INT --> PG
    PG --> GIS
    PG --> MV

    OE --> CACHE
    CACHE --> MAT
    MAT --> PUB
    PUB --> BROKER
    BROKER --> SUB
    MV -. "read-only normalized names" .-> SUB
    SUB --> MAP
    OSM --> MAP
```

## Batch data foundation

The batch path preserves verified source-cleaning behavior and exposes seven DataFrames for persistence. It does not hide baseline limitations behind corrected results.

### ABS regional data

The pipeline discovers the Australian Bureau of Statistics (ABS) workbook from the official 2011–24 methodology page. It downloads the workbook to ignored local storage and applies the historical header and column-normalization rules.

Table 1 retains region/year grain. Integration selects state codes `1` through `8`. Table 2 retains Statistical Area Level 2 (SA2)/year grain before state/year aggregation.

![Verified ABS 2024 state chart](images/abs_business_by_state_2024.png)

The baseline chart preserves label-only selection from the historical analysis. Ten rows map to eight displayed labels because three Australian Capital Territory geography levels overlap. The chart documents that behavior instead of presenting it as a corrected eight-row analysis.

### NGER and power station data

Public Clean Energy Regulator (CER) discovery and cleaning remain reproducible. The historical persistent geocoding cache is missing, so fresh external coordinates cannot prove strict equivalence and may incur service cost or rate limits.

The baseline therefore treats `NGER_FINAL.csv` and `PS_FINAL.csv` as authoritative unpublished augmented snapshots. Local copies remain ignored and never enter the repository contents.

![Verified NGER and power station snapshots](images/nger_power_station_baseline.png)

### Cross-source integration

The integration preserves the historical match order:

1. Match state, standardized fuel, and standardized facility name
2. Match state, standardized fuel, and the first three significant name words
3. Retain unmatched NGER and power station rows

Both match tiers produce zero records for the verified snapshots. The final 4,913-row table concatenates unmatched rows and must not be presented as successful entity resolution.

ABS context uses the historical nearest-year rule. Table 2 count fields are summed by state/year, while percentage fields use an unweighted mean.

## Spatial energy warehouse

PostgreSQL replaces the historical local DuckDB lifecycle and adds a narrow mutation boundary. The current implementation uses schema `energy_core` inside database `australian_energy_portfolio`.

The persistence layer enforces these rules:

- Verify the database name before every mutation
- Accept only seven documented table names
- Reject public or unrelated schemas
- Shorten PostgreSQL identifiers explicitly and reject truncation collisions
- Add geometry only to four allowlisted spatial tables
- Use point geometry with Spatial Reference System Identifier (SRID) 4326
- Never drop the project database or the retained local baseline schema

The seven persisted layers are `std_nger`, `std_ps`, `std_abs1_states`, `std_abs2_states`, `int_nger_ps`, `abs2_state_agg`, and `final_integrated`.

The facility metadata materialized view exposes station name, state, latitude, longitude, fuel source, and capacity. It ranks power station records first, then uses the latest NGER record as a fallback.

## Real-time energy streaming

The streaming path converts bounded OpenElectricity responses into one record per `(timestamp, facility_code)`. Each record contains facility power and emissions plus regional market price and demand.

### Bounded acquisition and materialization

The OpenElectricity client validates the fixed May 2026 request window and splits facility codes into batches of no more than 29. It sends the API key only through the authorization header and never prints the key, account response, full URL, or raw error body.

Every required batch must succeed. Successful responses are cached before transformation, and a partial response cannot be labelled complete.

The materializer emits 13 columns in deterministic timestamp/facility order. It preserves the baseline `keep="last"` duplicate rule and zero-fill capacity behavior, while tests document both limitations.

### Bounded MQTT publishing

The publisher serializes each row into the validated payload contract and records client-completed sends in secret-free state and CSV logs. Quality of Service (QoS) 0 does not prove broker or subscriber delivery.

Normal Notebook execution performs no network action. Smoke mode publishes exactly three messages to a unique topic. Replay requires explicit finite message and round limits, so a normal Run All cannot start an unbounded external loop.

## Interactive energy monitoring

The dashboard validates every public MQTT payload before updating state. It rejects missing identifiers, invalid timestamps, non-finite metrics, out-of-range coordinates, and wildcard topics.

`DashboardState` keeps the latest record per facility, total messages, database-matched messages, known regions and fuels, and the latest market values per region. A five-second render throttle limits redraw frequency, while a deferred final refresh ensures that a finite message burst reaches the visible map even when no later message arrives.

The Jupyter interface contains:

- Clustered facility markers
- Power and emissions metric switching
- Region and fuel filters
- Message, database-match, and marker summaries
- Regional market price and demand values
- Escaped popup text
- Explicit subscriber and database cleanup

The metadata view contributes a normalized station-name membership set only. It does not enrich or replace fields in MQTT records.

## Trust and lifecycle boundaries

The platform separates version-controlled code from local state:

- `.env` contains local credentials and remains ignored
- `data/raw`, `data/interim`, and `data/processed` contain ignored source and generated artifacts
- `logs` contains ignored Notebook outputs, MQTT state, and smoke-test evidence
- `tests/fixtures` contains small sanitized deterministic responses
- `docs/validation_report.md` and `docs/validation_summary.json` contain publishable evidence without secrets
- Strict-baseline source artifacts remain outside version control and are supplied only through ignored local paths

The public broker uses plaintext port 1883. The project publishes only public energy observations, uses unique smoke topics, and does not send credentials through MQTT.

## Validation architecture

Validation combines focused tests, live database checks, finite Notebook execution, and a bounded browser smoke test. A failure remains visible as failed, blocked, or an explained source difference.

The ordered checks cover:

1. Secret-safe configuration
2. ABS cleaning and shape contracts
3. NGER and power station cleaning
4. Cross-source integration
5. PostgreSQL/PostGIS persistence
6. OpenElectricity fixture materialization
7. MQTT ordering and bounds
8. Dashboard payload, state, and interface behavior

The final validation compares `energy_core` with the retained local baseline schema through read-only queries. Any divergence remains explicit as a failed, blocked, or explained result rather than being presented as a match.
