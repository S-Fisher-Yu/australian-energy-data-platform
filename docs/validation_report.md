# Validation Report

Project: `Australian Energy Data Platform`

Generated: `2026-08-15T00:20:43+00:00`

Mode: `focused-tests + bounded-network-smoke + finite-notebooks`

The only checkpoint labels used are `MATCH`, `EXPLAINED DIFFERENCE`, and `BLOCKED BY MISSING ACCESS`. A blocked check is never reported as a pass.

## Ordered focused-test stages

| Stage | Status | Command | Result | Duration (s) |
|---|---|---|---|---:|
| `configuration` | COMPLETED | `python -m pytest tests/test_config.py -q` | 11 passed in 0.74s | 1.625 |
| `batch_abs` | COMPLETED | `python -m pytest tests/test_abs_pipeline.py -q` | 10 passed in 1.34s | 2.281 |
| `batch_facilities` | COMPLETED | `python -m pytest tests/test_facility_pipeline.py -q` | 12 passed in 1.40s | 2.375 |
| `spatial_warehouse` | COMPLETED | `python -m pytest tests/test_integration_contracts.py -q` | 5 passed in 1.70s | 2.656 |
| `postgresql_postgis` | COMPLETED | `python -m pytest tests/test_energy_core_schema.py -q` | 10 passed in 1.56s | 2.531 |
| `openelectricity` | COMPLETED | `python -m pytest tests/test_openelectricity_pipeline.py -q` | 9 passed in 1.13s | 2.110 |
| `mqtt_streaming` | COMPLETED | `python -m pytest tests/test_mqtt_publisher.py -q` | 11 passed in 1.04s | 1.968 |
| `interactive_dashboard` | COMPLETED | `python -m pytest tests/test_dashboard.py -q` | 19 passed in 2.23s | 3.360 |
| `bounded_e2e_smoke` | COMPLETED | `python scripts/run_validation.py --network-smoke` | 3 messages received and 3 active markers | 4.656 |
| `post_rebuild_full_suite` | COMPLETED | `python -m pytest tests -q` | 125 passed in 8.57s | 10.157 |

## Reference-versus-observed checkpoints

| Stage | Checkpoint | Expected | Observed | Classification | Note | Evidence |
|---|---|---|---|---|---|---|
| `batch_abs` | ABS Table 1 shape | `[29090, 127]` | `[29090, 127]` | **MATCH** | - | `data/processed/batch/abs_table1_cleaned.csv` |
| `batch_abs` | ABS Table 2 shape | `[5470, 115]` | `[5470, 115]` | **MATCH** | - | `data/processed/batch/abs_table2_cleaned.csv` |
| `batch_facilities` | NGER rows and columns | `[4877, 16]` | `[4877, 16]` | **MATCH** | - | `data/processed/batch/NGER_FINAL.csv` |
| `batch_facilities` | Power Station rows and columns | `[36, 8]` | `[36, 8]` | **MATCH** | - | `data/processed/batch/PS_FINAL.csv` |
| `spatial_warehouse` | Exact NGER-Power Station matches | `0` | `0` | **MATCH** | - | `energy_core PostgreSQL/PostGIS read-only query` |
| `spatial_warehouse` | Core-word NGER-Power Station matches | `0` | `0` | **MATCH** | - | `energy_core PostgreSQL/PostGIS read-only query` |
| `postgresql_postgis` | Final PostgreSQL table shape | `[4913, 155]` | `[4913, 155]` | **MATCH** | - | `energy_core PostgreSQL/PostGIS read-only query` |
| `postgresql_postgis` | Final geometry coverage | `[4913, 4913]` | `[4913, 4913]` | **MATCH** | - | `energy_core PostgreSQL/PostGIS read-only query` |
| `spatial_warehouse` | ABS1 and ABS2 non-null row coverage | `[2295, 4877]` | `[2295, 4877]` | **MATCH** | - | `energy_core PostgreSQL/PostGIS read-only query` |
| `postgresql_postgis` | Facility metadata view rows | `874` | `874` | **MATCH** | - | `energy_core PostgreSQL/PostGIS read-only query` |
| `openelectricity` | Historical materialization shape | `[710406, 13]` | `[684884, 13]` | **EXPLAINED DIFFERENCE** | The dated reference run selected the then-current operating roster; the 2026-08-08 rerun used the same logic after facility statuses changed. | `data/processed/streaming/cleaned_data.csv` |
| `openelectricity` | Historical facility count | `353` | `340` | **EXPLAINED DIFFERENCE** | The dated reference run selected the then-current operating roster; the 2026-08-08 rerun used the same logic after facility statuses changed. | `data/processed/streaming/cleaned_data.csv` |
| `openelectricity` | NEM region count | `5` | `5` | **MATCH** | - | `data/processed/streaming/cleaned_data.csv` |
| `openelectricity` | Historical date window | `["2026-05-01T00:00:00+10:00", "2026-05-07T23:55:00+10:00"]` | `["2026-05-01T00:00:00+10:00", "2026-05-07T23:55:00+10:00"]` | **MATCH** | - | `data/processed/streaming/cleaned_data.csv` |
| `openelectricity` | Publishing rows | `710406` | `684884` | **EXPLAINED DIFFERENCE** | The dated reference run selected the then-current operating roster; the 2026-08-08 rerun used the same logic after facility statuses changed. | `data/processed/streaming/cleaned_data.csv` |
| `mqtt_streaming` | MQTT smoke count | `3` | `3` | **MATCH** | - | `isolated public MQTT /smoke/ topic and local dashboard state` |
| `interactive_dashboard` | Dashboard received messages | `3` | `3` | **MATCH** | - | `isolated public MQTT /smoke/ topic and local dashboard state` |
| `interactive_dashboard` | Dashboard active markers | `3` | `3` | **MATCH** | - | `isolated public MQTT /smoke/ topic and local dashboard state` |

## Finite notebook execution

| Notebook | Status | Executed code cells | Error outputs | Ignored output | Note |
|---|---|---:|---:|---|---|
| `notebooks/batch/01_abs_business_data.ipynb` | COMPLETED | 6 | 0 | `logs/validation_notebooks/01_abs_business_data.executed.ipynb` | - |
| `notebooks/batch/02_emissions_and_power_stations.ipynb` | COMPLETED | 7 | 0 | `logs/validation_notebooks/02_emissions_and_power_stations.executed.ipynb` | - |
| `notebooks/batch/03_spatial_energy_warehouse.ipynb` | COMPLETED | 11 | 0 | `logs/validation_notebooks/03_spatial_energy_warehouse.executed.ipynb` | - |
| `notebooks/streaming/04_openelectricity_stream.ipynb` | COMPLETED | 9 | 0 | `logs/validation_notebooks/04_openelectricity_stream.executed.ipynb` | - |
| `notebooks/streaming/05_interactive_energy_dashboard.ipynb` | COMPLETED | 5 | 0 | `logs/validation_notebooks/05_interactive_energy_dashboard.executed.ipynb` | - |

## Reconciliation summary

- MATCH: 15
- EXPLAINED DIFFERENCE: 3
- BLOCKED BY MISSING ACCESS: 0

OpenElectricity row/facility differences are attributable to the historical current-operating-roster selection being rerun after source status changes. No rows were fabricated to force the historical checkpoint.
