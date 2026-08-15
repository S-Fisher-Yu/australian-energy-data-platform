# Data dictionary

## Conventions and verified scope

- PostgreSQL database: `australian_energy_portfolio`.
- PostgreSQL schema: `energy_core`.
- Geometry coordinates are longitude/latitude in WGS 84, stored as
  `geometry(Point, 4326)`.
- Row counts below are the verified strict-baseline observations, not promises
  that upstream public sources will never revise.
- “Candidate key” describes intended analytical identity; the baseline does not
  add a relational primary-key constraint unless stated.

## Persisted batch and spatial warehouse layers

| Relation | Verified shape | Grain | Candidate key / join fields | Important caveat |
|---|---:|---|---|---|
| `std_nger` | 4,877 × 22 | NGER facility/reporting year | `facility_name_std`, `state_std`, `fuel_std`, `year` | Facility name is not a guaranteed entity identifier |
| `std_ps` | 36 × 14 | Accredited Power Station snapshot | `facility_name_std`, `state_std`, `fuel_std` | Undated snapshot; duplicate keys are reduced before matching |
| `std_abs1_states` | 80 × 128 | State/year | `state_std`, `year` | Only ABS codes `1`–`8` enter this integration layer |
| `std_abs2_states` | 5,470 × 116 | SA2/year | `code`, `year`; state derived as first code character | Lower-grain percentage fields are not additive |
| `int_nger_ps` | 4,913 × 34 | Mixed NGER facility/year and Power Station snapshot | Historical match fields plus `match_quality` | Zero exact and zero fallback matches; all rows are source-only |
| `abs2_state_agg` | 90 × 114 | State/year | `state_std`, `abs_year` | Counts are summed; percentages use an unweighted mean |
| `final_integrated` | 4,913 × 155 | Mixed facility/year and undated station rows with repeated state/year context | No safe single key | ABS values repeat across facilities and must not be summed over rows |

Column counts include `geom` where present. The pandas
`final_integrated` frame has 154 analytical columns; PostgreSQL has 155 after
adding geometry.

## State and year mappings

### State codes

| ABS leading code | `state_std` |
|---:|---|
| `1` | `NSW` |
| `2` | `VIC` |
| `3` | `QLD` |
| `4` | `SA` |
| `5` | `WA` |
| `6` | `TAS` |
| `7` | `NT` |
| `8` | `ACT` |
| `9` | `OT` (recognized for Table 2 derivation, excluded from Table 1 state layer) |

Full state names and existing abbreviations in NGER are normalized to the same
eight state/territory abbreviations. Unrecognized state text is not assigned a
new value silently.

### Reporting and context years

| Field | Meaning |
|---|---|
| `reporting_year` | NGER reporting-period label, for example `2022-2023` |
| `year_start` | Integer first year parsed from the reporting period |
| `year` | Integration copy of `year_start`; Power Station-only rows are null |
| `abs_year` | Numerically nearest available ABS Table 1 year to `year` |
| `abs2_year` | Numerically nearest available state-aggregated ABS Table 2 year to `abs_year` |

The nearest-year operation uses absolute distance. It can select a future year;
ties resolve to the earlier year because available years are sorted.

## NGER augmented snapshot

The unpublished strict-baseline `NGER_FINAL.csv` has these 16 fields:

| Field | Type / unit | Meaning |
|---|---|---|
| `year_start` | integer year | Start year of the NGER reporting period |
| `reporting_year` | text | Original reporting-period label |
| `state` | text | Normalized Australian state/territory |
| `formatted_address` | text | Address used by the historical augmentation |
| `reporting_entity` | text | Reporting corporation/entity |
| `facility_name` | text | Published facility name |
| `type` | text | Historical NGER record type |
| `electricity_gj` | numeric, GJ | Reported electricity/energy measure retained by the baseline |
| `electricity_mwh` | numeric, MWh | Electricity production converted/normalized to MWh |
| `scope1_tco2e` | numeric, tCO2-e | Scope 1 emissions |
| `scope2_tco2e` | numeric, tCO2-e | Scope 2 emissions |
| `total_emissions_tco2e` | numeric, tCO2-e | Historical total emissions field |
| `emission_intensity_tco2e_per_mwh` | numeric | Reported or baseline-filled emissions intensity |
| `primary_fuel` | text | Historical primary-fuel classification |
| `lat` | numeric degrees | Latitude from the historical augmentation |
| `lon` | numeric degrees | Longitude from the historical augmentation |

Missing intensity is filled using total emissions divided by electricity MWh,
matching the dated reference. This may differ from a scope-1-only intensity and is a
documented baseline limitation.

## Power station augmented snapshot

The unpublished strict-baseline `PS_FINAL.csv` has these eight fields:

| Field | Type / unit | Meaning |
|---|---|---|
| `state` | text | Published state, normalized during integration |
| `postcode` | text | Published postcode |
| `formatted_address` | text | Address used by the historical augmentation |
| `station_name` | text | Accredited station/project name |
| `capacity_mw` | numeric, MW | Published installed/accredited capacity |
| `fuel_source` | text | Published renewable fuel/source category |
| `lat` | numeric degrees | Latitude from the historical augmentation |
| `lon` | numeric degrees | Longitude from the historical augmentation |

## Cross-source integration fields

### Standardized identity fields

| Field | Meaning |
|---|---|
| `facility_name_std` | Lowercased name after selected facility-type phrases, punctuation, and extra whitespace are removed |
| `name_key` | First three significant standardized-name words after a small stop-word removal |
| `state_std` | Normalized state abbreviation |
| `fuel_std` | Historical NGER fuel text or mapped Power Station fuel text |
| `ps_*` | Power Station-side fields renamed before matching to preserve provenance |
| `match_quality` | `exact`, `core_word`, `nger_only`, or `ps_only` |

Fuel mappings preserve the dated reference, including `Coal → Black Coal` and
`Biomass → Bagasse`. These mappings are compatibility rules, not a general fuel
taxonomy.

### ABS context families

| Prefix / field | Grain before attachment | Aggregation / attachment |
|---|---|---|
| `abs_total_businesses` | State/year | Direct state row, nearest `abs_year` |
| `abs_energy_businesses_no` | State/year | Direct state row, nearest `abs_year` |
| `abs_total_employed_no` | State/year | Direct state row, nearest `abs_year` |
| `abs_total_building_value_m` | State/year, AUD millions | Direct state row, nearest `abs_year` |
| `abs_dwelling_value_m` | State/year, AUD millions | Direct state row, nearest `abs_year` |
| `abs_energy_employment_pct` | State/year, percent | Direct state row, nearest `abs_year` |
| `abs_manufacturing_pct` | State/year, percent | Direct state row, nearest `abs_year` |
| `abs2_*_no`, count-like `abs2_*` | SA2/year → state/year | Sum across SA2s, then nearest `abs2_year` |
| percentage-like `abs2_*_` | SA2/year → state/year | Unweighted mean across SA2s, then nearest `abs2_year` |

Verified non-null coverage in the final 4,913 rows is 2,295 rows for the selected
ABS Table 1 measure and 4,877 rows for the selected ABS Table 2 measure. The 36
undated Power Station-only rows cannot receive year context.

## PostGIS geometry

| Relation | Coordinate expression | Verified coverage |
|---|---|---:|
| `std_nger` | `ST_MakePoint(lon, lat)` | 4,877 / 4,877 |
| `std_ps` | `ST_MakePoint(lon, lat)` | 36 / 36 |
| `int_nger_ps` | `ST_MakePoint(COALESCE(lon, ps_lon), COALESCE(lat, ps_lat))` | 4,913 / 4,913 |
| `final_integrated` | Same coalesced source coordinates | 4,913 / 4,913 |

Longitude is passed first and latitude second. Every geometry is assigned SRID
4326. The nearest-facility diagnostic uses `ST_DistanceSphere` and reports
kilometres.

## Streaming publishing frame

The ignored `cleaned_data.csv` has facility/time grain and exactly 13 columns.
The candidate key `(timestamp, facility_code)` is duplicate-free after the
historical `keep='last'` rule.

| Field | Type / unit | Meaning |
|---|---|---|
| `timestamp` | ISO 8601 with UTC+10 offset | Five-minute event time |
| `facility_code` | text | OpenElectricity facility identifier |
| `facility_name` | text | Display name from facility metadata |
| `network_region` | text | NEM region such as `NSW1` or `VIC1` |
| `latitude` | numeric degrees | Facility latitude |
| `longitude` | numeric degrees | Facility longitude |
| `power_mw` | numeric, MW | Facility power summed from units |
| `emissions_t` | numeric, tonnes CO2-e | Facility emissions summed from units |
| `market_price` | numeric, AUD/MWh | Regional market price at event time |
| `market_demand` | numeric, MW | Regional demand at event time |
| `unit_codes` | comma-delimited text | Unique contributing unit identifiers |
| `fueltech_ids` | comma-delimited text | Unique contributing fuel-technology identifiers |
| `total_capacity_registered` | numeric, MW | Sum of registered unit capacity; missing values become zero in the baseline |

The verified source revision contains 684,884 rows, 340 facilities, five NEM
regions, and timestamps from `2026-05-01T00:00:00+10:00` through
`2026-05-07T23:55:00+10:00`.

## MQTT payload

Every MQTT message contains the 13 publishing fields plus:

| Field | Type / unit | Meaning |
|---|---|---|
| `display_power_mw` | numeric, MW | Dashboard display value; falls back to `power_mw` when absent on input |

Payloads contain public energy data only. They must never contain database
credentials, API keys, authorization headers, or account metadata. The
dashboard rejects missing required fields, non-finite numerics, invalid
coordinates, invalid timestamps, and empty required text.

## Facility metadata materialized view

`energy_core.facility_metadata_mv` exposes exactly six columns and currently has
874 rows:

| Field | Type / unit | Meaning |
|---|---|---|
| `station_name` | text | Selected station/facility display name |
| `state` | text | Normalized state abbreviation |
| `lat` | double precision | Latitude |
| `lon` | double precision | Longitude |
| `fuel_source` | text | Power Station source fuel or NGER standardized fuel |
| `capacity_mw` | double precision, MW | Power Station capacity; null for NGER fallback rows |

Power Station candidates rank before NGER candidates. Within NGER, the latest
year ranks first. The dashboard derives `station_name_norm` in memory by
lowercasing and trimming `station_name`; it uses only membership to set a match
flag and does not enrich MQTT values from the view.

## PostgreSQL identifier handling

PostgreSQL identifiers are limited to 63 bytes. Sixteen analytical ABS-derived
column names exceed that limit. Full names remain in pandas; persistence
shortens them explicitly, rejects any collision, and verifies the final
154-analytical-column / 155-database-column contract. Consumers should inspect
the actual PostgreSQL schema rather than assuming silent server truncation.
