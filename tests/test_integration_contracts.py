from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from australian_energy.batch.integration import (
    attach_abs_context,
    build_batch_tables,
    integrate_nger_power_station,
    persist_energy_core,
    standardize_inputs,
)
from australian_energy.quality import DataContractError
from australian_energy.batch.facility_pipeline import (
    load_baseline_augmented_data,
)


def test_spatial_warehouse_requires_explicit_table_replacement() -> None:
    project_root = Path(__file__).resolve().parents[1]
    notebook_path = (
        project_root / "notebooks" / "batch" / "03_spatial_energy_warehouse.ipynb"
    )
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    source = "\n".join(
        "".join(cell.get("source", [])) for cell in notebook["cells"]
    )

    assert "ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT" in source
    assert "Set ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT=1" in source


def nger_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "year_start": [2014, 2014, 2014],
            "reporting_year": ["2014-2015"] * 3,
            "state": ["NSW", "NSW", "VIC"],
            "formatted_address": ["Alpha NSW", "River NSW", "Gamma VIC"],
            "reporting_entity": ["A", "B", "C"],
            "facility_name": [
                "Alpha Power Station",
                "Long River East North Power Station",
                "Gamma Wind Farm",
            ],
            "type": ["F", "F", "F"],
            "electricity_gj": [3600.0, 7200.0, 1800.0],
            "electricity_mwh": [1000.0, 2000.0, 500.0],
            "scope1_tco2e": [100.0, 200.0, 20.0],
            "scope2_tco2e": [1.0, 2.0, 0.0],
            "total_emissions_tco2e": [101.0, 202.0, 20.0],
            "emission_intensity_tco2e_per_mwh": [0.1, 0.1, 0.04],
            "primary_fuel": ["Gas", "Gas", "Wind"],
            "lat": [-33.0, -34.0, -37.0],
            "lon": [151.0, 150.0, 145.0],
        }
    )


def power_station_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "state": ["NSW", "NSW", "QLD"],
            "postcode": ["2000", "2500", "4000"],
            "formatted_address": ["Alpha NSW", "River NSW", "Delta QLD"],
            "station_name": ["Alpha", "Long River East South", "Delta Solar"],
            "capacity_mw": [10.0, 20.0, 30.0],
            "fuel_source": ["Gas", "Gas", "Solar"],
            "lat": [-33.0, -34.1, -27.0],
            "lon": [151.0, 150.1, 153.0],
        }
    )


def abs1_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "code": ["1", "1", "2", "AUS", "8ACTE"],
            "label": ["NSW", "NSW", "VIC", "Australia", "ACT"],
            "year": [2011, 2016, 2016, 2016, 2016],
            "total_number_of_businesses": [100, 160, 200, 999, 30],
            "electricity_gas_water_and_waste_services_no": [10, 16, 20, 99, 3],
            "total_persons_employed_aged_15_years_and_over_no": [1000, 1600, 2000, 9999, 300],
            "value_of_total_building_m": [1.0, 1.6, 2.0, 9.9, 0.3],
            "total_value_of_private_sector_dwelling_units_m": [0.5, 0.8, 1.0, 5.0, 0.2],
            "electricity_gas_water_and_waste_services_": [1.0, 1.6, 2.0, 9.9, 0.3],
            "manufacturing_": [2.0, 2.6, 3.0, 8.8, 0.4],
        }
    )


def abs2_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "code": ["101011001", "101011002", "201011001"],
            "label": ["A", "B", "C"],
            "year": [2016, 2016, 2016],
            "total_number_of_businesses": [10.0, 20.0, 30.0],
            "manufacturing_": [1.0, 3.0, 5.0],
        }
    )


def test_original_exact_and_core_word_matching_order_is_preserved() -> None:
    standardized = standardize_inputs(
        nger_fixture(), power_station_fixture(), abs1_fixture(), abs2_fixture()
    )

    result = integrate_nger_power_station(
        standardized["std_nger"], standardized["std_ps"]
    )

    assert result["match_quality"].value_counts().to_dict() == {
        "exact": 1,
        "core_word": 1,
        "nger_only": 1,
        "ps_only": 1,
    }
    exact = result.loc[result["match_quality"] == "exact"].iloc[0]
    fallback = result.loc[result["match_quality"] == "core_word"].iloc[0]
    assert exact["facility_name"] == "Alpha Power Station"
    assert exact["ps_facility_name"] == "Alpha"
    assert fallback["facility_name"] == "Long River East North Power Station"
    assert fallback["ps_facility_name"] == "Long River East South"


def test_abs_context_preserves_nearest_year_sum_and_unweighted_mean() -> None:
    standardized = standardize_inputs(
        nger_fixture(), power_station_fixture(), abs1_fixture(), abs2_fixture()
    )
    integrated = integrate_nger_power_station(
        standardized["std_nger"], standardized["std_ps"]
    )

    result = attach_abs_context(
        integrated,
        standardized["std_abs1_states"],
        standardized["std_abs2_states"],
    )

    nsw = result.loc[
        (result["state_std"] == "NSW") & (result["match_quality"] != "ps_only")
    ]
    assert set(nsw["abs_year"].tolist()) == {2016}
    assert set(nsw["abs_total_businesses"].tolist()) == {160}
    assert set(nsw["abs2_total_number_of_businesses"].tolist()) == {30.0}
    assert set(nsw["abs2_manufacturing_"].tolist()) == {2.0}


def test_persistence_rejects_an_incomplete_table_set() -> None:
    with pytest.raises(DataContractError, match="exactly the seven"):
        persist_energy_core(object(), {"std_nger": pd.DataFrame()})


@pytest.mark.baseline
def test_submitted_baseline_integration_contract() -> None:
    data_dir = Path("data/processed/batch")
    required = [
        data_dir / "NGER_FINAL.csv",
        data_dir / "PS_FINAL.csv",
        data_dir / "abs_table1_cleaned.csv",
        data_dir / "abs_table2_cleaned.csv",
    ]
    if not all(path.is_file() for path in required):
        pytest.skip("ignored batch baseline snapshots are not available")

    nger, power_stations = load_baseline_augmented_data(data_dir)
    abs1 = pd.read_csv(required[2], low_memory=False)
    abs2 = pd.read_csv(required[3], low_memory=False)

    tables = build_batch_tables(nger, power_stations, abs1, abs2)
    integrated = tables["int_nger_ps"]
    final = tables["final_integrated"]

    assert len(nger) == 4_877
    assert len(power_stations) == 36
    assert int((integrated["match_quality"] == "exact").sum()) == 0
    assert int((integrated["match_quality"] == "core_word").sum()) == 0
    assert len(integrated) == 4_913
    assert final.shape == (4_913, 154)
    assert list(tables) == [
        "std_nger",
        "std_ps",
        "std_abs1_states",
        "std_abs2_states",
        "int_nger_ps",
        "abs2_state_agg",
        "final_integrated",
    ]
