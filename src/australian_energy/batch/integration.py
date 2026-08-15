"""Verified batch cross-source integration behavior."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine

from australian_energy.batch.database import (
    ALLOWED_REPLACEMENT_TABLES,
    ENERGY_CORE_SCHEMA,
    add_energy_core_geometry,
    create_or_refresh_facility_metadata_view,
    drop_facility_metadata_view_for_rebuild,
    replace_dataframe,
    verify_project_connection,
)
from australian_energy.batch.facility_pipeline import (
    standardize_facility_name,
)
from australian_energy.quality import DataContractError, require_columns


ABS_CODE_TO_STATE = {
    "1": "NSW",
    "2": "VIC",
    "3": "QLD",
    "4": "SA",
    "5": "WA",
    "6": "TAS",
    "7": "NT",
    "8": "ACT",
    "9": "OT",
}

FUEL_MAP = {
    "Solar": "Solar",
    "Wind": "Wind",
    "Hydro": "Hydro",
    "Gas": "Gas",
    "Coal": "Black Coal",
    "Biomass": "Bagasse",
    "Battery": "Battery",
    "Landfill Gas": "Landfill Gas",
    "Biogas": "Biogas",
}

TABLE_ORDER = (
    "std_nger",
    "std_ps",
    "std_abs1_states",
    "std_abs2_states",
    "int_nger_ps",
    "abs2_state_agg",
    "final_integrated",
)

ABS1_KEEP = (
    "state_std",
    "year",
    "total_number_of_businesses",
    "electricity_gas_water_and_waste_services_no",
    "total_persons_employed_aged_15_years_and_over_no",
    "value_of_total_building_m",
    "total_value_of_private_sector_dwelling_units_m",
    "electricity_gas_water_and_waste_services_",
    "manufacturing_",
)

ABS1_RENAME = {
    "year": "abs_year",
    "electricity_gas_water_and_waste_services_no": "abs_energy_businesses_no",
    "total_number_of_businesses": "abs_total_businesses",
    "total_persons_employed_aged_15_years_and_over_no": "abs_total_employed_no",
    "value_of_total_building_m": "abs_total_building_value_m",
    "total_value_of_private_sector_dwelling_units_m": "abs_dwelling_value_m",
    "electricity_gas_water_and_waste_services_": "abs_energy_employment_pct",
    "manufacturing_": "abs_manufacturing_pct",
}


def _core_words(name: object, count: int = 3) -> str:
    if pd.isna(name):
        return ""
    stop_words = {"the", "a", "an", "of", "and", "at", "in", "no", "no1", "no2"}
    significant = [word for word in str(name).split() if word not in stop_words]
    return " ".join(significant[:count])


def _standardize_nger(nger: pd.DataFrame) -> pd.DataFrame:
    required = ["year_start", "facility_name", "primary_fuel", "state"]
    require_columns(nger, required, "NGER integration input")
    result = nger.copy()
    result["year"] = result["year_start"].astype(int)
    result["facility_name_std"] = standardize_facility_name(
        result["facility_name"]
    )
    result["name_key"] = result["facility_name_std"].map(_core_words)
    result["fuel_std"] = result["primary_fuel"].astype("string").str.strip()
    result["state_std"] = result["state"].astype("string").str.upper().str.strip()
    return result


def _standardize_power_stations(power_stations: pd.DataFrame) -> pd.DataFrame:
    required = [
        "station_name",
        "fuel_source",
        "state",
        "capacity_mw",
        "lat",
        "lon",
    ]
    require_columns(power_stations, required, "Power Station integration input")
    result = power_stations.copy().rename(
        columns={"station_name": "facility_name", "fuel_source": "primary_fuel"}
    )
    result["facility_name_std"] = standardize_facility_name(
        result["facility_name"]
    )
    result["name_key"] = result["facility_name_std"].map(_core_words)
    mapped_fuel = result["primary_fuel"].map(FUEL_MAP)
    result["fuel_std"] = mapped_fuel.fillna(result["primary_fuel"]).str.strip()
    result["state_std"] = result["state"].astype("string").str.upper().str.strip()
    result["year"] = pd.NA
    return result


def _standardize_abs1(abs1: pd.DataFrame) -> pd.DataFrame:
    require_columns(abs1, ["code", "year"], "ABS Table 1 integration input")
    state_codes = set("12345678")
    code = abs1["code"].astype(str)
    result = abs1.loc[code.isin(state_codes)].copy()
    result["state_std"] = result["code"].astype(str).map(ABS_CODE_TO_STATE)
    result["year"] = result["year"].astype(int)
    return result


def _standardize_abs2(abs2: pd.DataFrame) -> pd.DataFrame:
    require_columns(abs2, ["code", "year"], "ABS Table 2 integration input")
    result = abs2.copy()
    result["_code"] = result["code"].astype(str).str.strip()
    result["state_std"] = result["_code"].str[0].map(ABS_CODE_TO_STATE)
    result = result[result["state_std"].notna()].drop(columns="_code").copy()
    result["year"] = result["year"].astype(int)
    return result


def standardize_inputs(
    nger: pd.DataFrame,
    power_stations: pd.DataFrame,
    abs1: pd.DataFrame,
    abs2: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    """Return the four historical standardized integration inputs."""

    return {
        "std_nger": _standardize_nger(nger),
        "std_ps": _standardize_power_stations(power_stations),
        "std_abs1_states": _standardize_abs1(abs1),
        "std_abs2_states": _standardize_abs2(abs2),
    }


def integrate_nger_power_station(
    nger: pd.DataFrame, power_stations: pd.DataFrame
) -> pd.DataFrame:
    """Apply exact matching, then the historical three-core-word fallback."""

    nger_keys = ["state_std", "fuel_std", "facility_name_std", "name_key"]
    ps_keys = nger_keys + ["capacity_mw"]
    require_columns(nger, nger_keys, "standardized NGER")
    require_columns(power_stations, ps_keys, "standardized Power Station")

    ps_unique = power_stations.drop_duplicates(
        subset=["facility_name_std", "state_std", "fuel_std"]
    ).reset_index(drop=True)
    shared_keys = {"state_std", "fuel_std"}
    ps_for_merge = ps_unique.rename(
        columns={
            column: f"ps_{column}"
            for column in ps_unique.columns
            if column not in shared_keys
        }
    )

    exact_candidates = nger.merge(
        ps_for_merge,
        left_on=["state_std", "fuel_std", "facility_name_std"],
        right_on=["state_std", "fuel_std", "ps_facility_name_std"],
        how="left",
    )
    exact_hits = exact_candidates["ps_capacity_mw"].notna()
    exact_matched = exact_candidates[exact_hits].copy()
    unmatched = exact_candidates.loc[~exact_hits, nger.columns.tolist()].copy()

    fallback_candidates = unmatched.merge(
        ps_for_merge,
        left_on=["state_std", "fuel_std", "name_key"],
        right_on=["state_std", "fuel_std", "ps_name_key"],
        how="left",
    )
    fallback_hits = fallback_candidates["ps_capacity_mw"].notna()
    core_matched = fallback_candidates[fallback_hits].copy()
    still_unmatched = fallback_candidates.loc[
        ~fallback_hits, nger.columns.tolist()
    ].copy()

    used_names = set(
        pd.concat(
            [
                exact_matched["ps_facility_name_std"],
                core_matched["ps_facility_name_std"],
            ]
        ).dropna()
    )
    ps_unmatched = ps_for_merge[
        ~ps_for_merge["ps_facility_name_std"].isin(used_names)
    ].copy()

    exact_matched = exact_matched.assign(match_quality="exact")
    core_matched = core_matched.assign(match_quality="core_word")
    still_unmatched = still_unmatched.assign(match_quality="nger_only")
    ps_unmatched = ps_unmatched.assign(match_quality="ps_only")

    return pd.concat(
        [exact_matched, core_matched, still_unmatched, ps_unmatched],
        ignore_index=True,
        sort=False,
    )


def _nearest_year(year: object, available_years: list[int]) -> int | None:
    if pd.isna(year) or not available_years:
        return None
    return min(available_years, key=lambda candidate: abs(candidate - int(year)))


def aggregate_abs2_states(abs2_states: pd.DataFrame) -> pd.DataFrame:
    """Aggregate counts by sum and percentages by unweighted mean."""

    require_columns(abs2_states, ["code", "label", "year", "state_std"], "ABS2 states")
    identifiers = {"code", "label", "year", "state_std"}
    numeric = [
        column
        for column in abs2_states.columns
        if column not in identifiers
        and pd.api.types.is_numeric_dtype(abs2_states[column])
    ]
    percentage_columns = [
        column
        for column in numeric
        if column.endswith("_")
        and not column.endswith("_m")
        and not column.endswith("_no")
    ]
    count_columns = [
        column for column in numeric if column not in percentage_columns
    ]
    aggregation = {
        **{column: "sum" for column in count_columns},
        **{column: "mean" for column in percentage_columns},
    }
    if not aggregation:
        raise DataContractError("ABS2 states contain no numeric measures to aggregate")
    result = (
        abs2_states.groupby(["state_std", "year"], as_index=False)
        .agg(aggregation)
        .rename(columns={"year": "abs_year"})
    )
    return result.rename(
        columns={
            column: f"abs2_{column}"
            for column in result.columns
            if column not in {"state_std", "abs_year"}
        }
    )


def attach_abs_context(
    integrated: pd.DataFrame,
    abs1_states: pd.DataFrame,
    abs2_states: pd.DataFrame,
) -> pd.DataFrame:
    """Attach historical nearest-year ABS Table 1 and state-aggregated Table 2."""

    require_columns(integrated, ["state_std", "year"], "integrated facilities")
    require_columns(abs1_states, ["state_std", "year"], "ABS1 states")
    available_abs1_columns = [
        column for column in ABS1_KEEP if column in abs1_states.columns
    ]
    abs1_slim = abs1_states[available_abs1_columns].rename(columns=ABS1_RENAME)
    census_years = sorted(abs1_states["year"].unique().tolist())

    result = integrated.copy()
    result["abs_year"] = result["year"].map(
        lambda year: _nearest_year(year, census_years)
    )
    result = result.merge(abs1_slim, on=["state_std", "abs_year"], how="left")

    abs2_aggregate = aggregate_abs2_states(abs2_states)
    abs2_years = sorted(abs2_aggregate["abs_year"].unique().tolist())
    result["abs2_year"] = result["abs_year"].map(
        lambda year: _nearest_year(year, abs2_years)
    )
    return result.merge(
        abs2_aggregate.rename(columns={"abs_year": "abs2_year"}),
        on=["state_std", "abs2_year"],
        how="left",
    )


def build_batch_tables(
    nger: pd.DataFrame,
    power_stations: pd.DataFrame,
    abs1: pd.DataFrame,
    abs2: pd.DataFrame,
) -> dict[str, pd.DataFrame]:
    """Build all seven allowlisted batch persistence layers."""

    tables = standardize_inputs(nger, power_stations, abs1, abs2)
    integrated = integrate_nger_power_station(tables["std_nger"], tables["std_ps"])
    abs2_aggregate = aggregate_abs2_states(tables["std_abs2_states"])
    final = attach_abs_context(
        integrated,
        tables["std_abs1_states"],
        tables["std_abs2_states"],
    )
    return {
        **tables,
        "int_nger_ps": integrated,
        "abs2_state_agg": abs2_aggregate,
        "final_integrated": final,
    }


def _validate_energy_core_table_set(tables: Mapping[str, pd.DataFrame]) -> None:
    supplied = set(tables)
    expected = set(TABLE_ORDER)
    if supplied != expected or supplied != set(ALLOWED_REPLACEMENT_TABLES):
        raise DataContractError(
            "Energy core persistence requires exactly the seven documented tables"
        )


def persist_energy_core(
    engine: Engine, tables: Mapping[str, pd.DataFrame]
) -> None:
    """Replace exactly the seven documented project tables in dependency order."""

    _validate_energy_core_table_set(tables)
    for table in TABLE_ORDER:
        replace_dataframe(engine, ENERGY_CORE_SCHEMA, table, tables[table])


def rebuild_energy_core_warehouse(
    engine: Engine,
    tables: Mapping[str, pd.DataFrame],
    view_sql_path: Path,
) -> dict[str, tuple[int, int]]:
    """Safely rebuild the allowlisted warehouse and its exact dependent view."""

    _validate_energy_core_table_set(tables)
    verify_project_connection(engine)
    prior_view_removed = drop_facility_metadata_view_for_rebuild(engine)
    try:
        persist_energy_core(engine, tables)
        geometry_coverage = add_energy_core_geometry(engine)
        create_or_refresh_facility_metadata_view(engine, view_sql_path)
    except Exception as rebuild_error:
        if prior_view_removed:
            try:
                create_or_refresh_facility_metadata_view(engine, view_sql_path)
            except Exception as recovery_error:
                rebuild_error.add_note(
                    "metadata view recovery failed "
                    f"({type(recovery_error).__name__}: {recovery_error})"
                )
            else:
                rebuild_error.add_note(
                    "the previously existing facility metadata view was restored"
                )
        raise
    return geometry_coverage
