CREATE MATERIALIZED VIEW IF NOT EXISTS energy_core.facility_metadata_mv AS
WITH ps_ranked AS (
    SELECT
        facility_name AS station_name,
        state_std AS state,
        lat::double precision AS lat,
        lon::double precision AS lon,
        primary_fuel AS fuel_source,
        capacity_mw::double precision AS capacity_mw,
        facility_name_std AS normalized_name,
        ROW_NUMBER() OVER (
            PARTITION BY facility_name_std, state_std
            ORDER BY capacity_mw DESC NULLS LAST, facility_name
        ) AS source_rank
    FROM energy_core.std_ps
    WHERE facility_name_std <> ''
      AND state_std IS NOT NULL
      AND lat IS NOT NULL
      AND lon IS NOT NULL
),
nger_ranked AS (
    SELECT
        facility_name AS station_name,
        state_std AS state,
        lat::double precision AS lat,
        lon::double precision AS lon,
        fuel_std AS fuel_source,
        NULL::double precision AS capacity_mw,
        facility_name_std AS normalized_name,
        ROW_NUMBER() OVER (
            PARTITION BY facility_name_std, state_std
            ORDER BY year DESC NULLS LAST, facility_name
        ) AS source_rank
    FROM energy_core.std_nger
    WHERE facility_name_std <> ''
      AND state_std IS NOT NULL
      AND lat IS NOT NULL
      AND lon IS NOT NULL
),
candidates AS (
    SELECT
        station_name, state, lat, lon, fuel_source, capacity_mw,
        normalized_name, 1 AS source_priority
    FROM ps_ranked
    WHERE source_rank = 1
    UNION ALL
    SELECT
        station_name, state, lat, lon, fuel_source, capacity_mw,
        normalized_name, 2 AS source_priority
    FROM nger_ranked
    WHERE source_rank = 1
),
deduplicated AS (
    SELECT
        station_name, state, lat, lon, fuel_source, capacity_mw,
        ROW_NUMBER() OVER (
            PARTITION BY normalized_name, state
            ORDER BY source_priority, station_name
        ) AS overall_rank
    FROM candidates
)
SELECT station_name, state, lat, lon, fuel_source, capacity_mw
FROM deduplicated
WHERE overall_rank = 1
WITH NO DATA;

REFRESH MATERIALIZED VIEW energy_core.facility_metadata_mv;

CREATE INDEX IF NOT EXISTS facility_metadata_mv_state_fuel_idx
ON energy_core.facility_metadata_mv (state, fuel_source);
