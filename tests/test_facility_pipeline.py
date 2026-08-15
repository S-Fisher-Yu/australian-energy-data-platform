from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from australian_energy.batch.facility_pipeline import (
    attach_cached_geocodes,
    clean_nger,
    clean_nger_sources,
    clean_power_stations,
    discover_official_download_link,
    download_official_file,
    load_baseline_augmented_data,
    read_nger_source,
    read_power_station_workbook,
    standardize_facility_name,
)
from australian_energy.quality import DataContractError


NGER_BASELINE_COLUMNS = [
    "year_start",
    "reporting_year",
    "state",
    "formatted_address",
    "reporting_entity",
    "facility_name",
    "type",
    "electricity_gj",
    "electricity_mwh",
    "scope1_tco2e",
    "scope2_tco2e",
    "total_emissions_tco2e",
    "emission_intensity_tco2e_per_mwh",
    "primary_fuel",
    "lat",
    "lon",
]

POWER_STATION_BASELINE_COLUMNS = [
    "state",
    "postcode",
    "formatted_address",
    "station_name",
    "capacity_mw",
    "fuel_source",
    "lat",
    "lon",
]


class FakeResponse:
    def __init__(self, text: str = "", content: bytes = b"") -> None:
        self.text = text
        self.content = content

    def raise_for_status(self) -> None:
        return None

    def iter_content(self, chunk_size: int):
        del chunk_size
        yield self.content


def raw_nger_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Reporting Entity": ["Entity A", "Entity A", "Entity B", "Entity C"],
            "Facility Name": [
                "Alpha Power Station",
                "Alpha Power Station",
                "Corporate Total",
                None,
            ],
            "Type": ["F", "F", "C", None],
            "State": ["New South Wales", "-", "-", "VIC"],
            "Electricity Production GJ": ["3600", "7200", "3600", "100"],
            "Electricity Production MWh": ["1000", "2000", "1000", "20"],
            "Total Scope 1 Emissions t CO2 e": ["100", "200", "300", "10"],
            "Total Scope 2 Emissions t CO2 e": ["10", "20", "30", "1"],
            "Total Emissions t CO2 e": ["110", "220", "330", "11"],
            "Emission Intensity t CO2 e MWh": ["0.11", "-", "0.33", "0.55"],
            "Primary Fuel": ["Gas", "Gas", "Gas", "Gas"],
        }
    )


def test_clean_nger_preserves_historical_normalization_and_filtering() -> None:
    result = clean_nger(raw_nger_fixture(), "2014-2015")

    assert result.columns.tolist() == [
        "reporting_entity",
        "facility_name",
        "type",
        "state",
        "electricity_gj",
        "electricity_mwh",
        "scope1_tco2e",
        "scope2_tco2e",
        "total_emissions_tco2e",
        "emission_intensity_tco2e_per_mwh",
        "primary_fuel",
        "reporting_year",
        "year_start",
    ]
    assert len(result) == 2
    assert result["state"].tolist() == ["NSW", "NSW"]
    assert result["year_start"].tolist() == [2014, 2014]
    assert result["reporting_year"].tolist() == ["2014-2015", "2014-2015"]
    assert result["emission_intensity_tco2e_per_mwh"].tolist() == [0.11, 0.11]
    assert "Corporate Total" not in result["facility_name"].tolist()


def test_clean_nger_sources_fills_state_across_reporting_years() -> None:
    first_year = raw_nger_fixture().iloc[[0]].copy()
    second_year = raw_nger_fixture().iloc[[0]].copy()
    second_year.loc[:, "State"] = "-"

    result = clean_nger_sources(
        [
            (first_year, "2014-2015"),
            (second_year, "2015-2016"),
        ]
    )

    assert result["state"].tolist() == ["NSW", "NSW"]
    assert result["reporting_year"].tolist() == ["2014-2015", "2015-2016"]


def test_read_nger_source_supports_csv(tmp_path) -> None:
    source = tmp_path / "nger.csv"
    expected = raw_nger_fixture()
    expected.to_csv(source, index=False)

    result = read_nger_source(source)

    assert result.columns.tolist() == expected.columns.tolist()
    assert result["Facility Name"].tolist()[:3] == expected["Facility Name"].tolist()[:3]
    assert result["Electricity Production GJ"].tolist() == [3600, 7200, 3600, 100]


def test_read_power_station_workbook_uses_historical_sheet_and_header_offset(
    tmp_path,
) -> None:
    source = tmp_path / "power-stations.xlsx"
    expected = pd.DataFrame(
        {
            "Power Station Name": ["Example Solar"],
            "State": ["NSW"],
            "Postcode": [2150],
            "Installed Capacity (MW)": [1.25],
            "Fuel Source (s)": ["Solar"],
        }
    )
    with pd.ExcelWriter(source, engine="openpyxl") as writer:
        expected.to_excel(writer, sheet_name="Approved", startrow=3, index=False)

    result = read_power_station_workbook(source)

    assert result.equals(expected)


def test_standardize_facility_name_matches_historical_integration_rules() -> None:
    source = pd.Series(
        [
            "Mugga Lane LFG Power Station",
            "Royalla Solar Farm",
            "ABC Combined-Cycle Energy Project",
            None,
        ]
    )

    result = standardize_facility_name(source)

    assert result.tolist() == ["mugga lane", "royalla", "abc", ""]


def test_clean_power_stations_converts_types_and_deduplicates() -> None:
    source = pd.DataFrame(
        {
            "Power Station Name": [" Example Solar ", "Example Solar", None],
            "State": ["nsw", "NSW", "VIC"],
            "Postcode": [2150, 2150, 3000],
            "Installed Capacity (MW)": ["1.25", "1.25", "2.0"],
            "Fuel Source (s)": [" Solar ", "Solar", "Wind"],
        }
    )

    result = clean_power_stations(source)

    assert result.to_dict(orient="records") == [
        {
            "station_name": "Example Solar",
            "state": "NSW",
            "postcode": "2150",
            "capacity_mw": 1.25,
            "fuel_source": "Solar",
        }
    ]


def test_discovery_prefers_xlsx_for_the_matching_official_title(monkeypatch) -> None:
    html = """
    <a href="/files/nger.csv">Greenhouse and energy information 2014-15 CSV</a>
    <a href="/files/nger.xlsx">Greenhouse and energy information 2014-15 XLSX</a>
    """
    monkeypatch.setattr(
        "australian_energy.batch.facility_pipeline.requests.get",
        lambda *args, **kwargs: FakeResponse(html),
    )

    result = discover_official_download_link(
        "https://cer.gov.au/example",
        [r"Greenhouse and energy information", r"2014-?15"],
    )

    assert result == "https://cer.gov.au/files/nger.xlsx"


def test_official_download_writes_the_bounded_response(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "australian_energy.batch.facility_pipeline.requests.get",
        lambda *args, **kwargs: FakeResponse(content=b"official-source-bytes"),
    )
    destination = tmp_path / "sources" / "nger.xlsx"

    result = download_official_file("https://cer.gov.au/files/nger.xlsx", destination)

    assert result == destination
    assert destination.read_bytes() == b"official-source-bytes"


def test_cached_geocoding_requires_complete_query_coverage() -> None:
    source = pd.DataFrame({"query": ["Alpha, NSW, Australia", "Beta, VIC, Australia"]})
    cache = pd.DataFrame(
        {
            "query": ["Alpha, NSW, Australia"],
            "formatted_address": ["Alpha NSW, Australia"],
            "lat": [-33.0],
            "lon": [151.0],
        }
    )

    with pytest.raises(DataContractError, match="geocoding cache"):
        attach_cached_geocodes(source, cache)


def test_cached_geocoding_merges_without_external_requests() -> None:
    source = pd.DataFrame({"query": ["Alpha, NSW, Australia"]})
    cache = pd.DataFrame(
        {
            "query": ["Alpha, NSW, Australia"],
            "formatted_address": ["Alpha NSW, Australia"],
            "lat": [-33.0],
            "lon": [151.0],
        }
    )

    result = attach_cached_geocodes(source, cache)

    assert result.loc[0, "formatted_address"] == "Alpha NSW, Australia"
    assert result.loc[0, "lat"] == -33.0
    assert result.loc[0, "lon"] == 151.0


def write_augmented_snapshots(directory: Path) -> None:
    nger = pd.DataFrame(
        [
            [
                2014,
                "2014-2015",
                "ACT",
                "Mugga Lane, ACT, Australia",
                "Entity",
                "Mugga Lane LFG Power Station",
                "F",
                79_427,
                22_063,
                1_398,
                1,
                1_399,
                0.06,
                "Landfill Gas",
                -35.37,
                149.13,
            ]
        ],
        columns=NGER_BASELINE_COLUMNS,
    )
    power_stations = pd.DataFrame(
        [
            [
                "QLD",
                "4660",
                "Isis Central QLD, Australia",
                "DONS FORT - SOLAR W SGU - QLD",
                0.4209,
                "Solar",
                -25.20,
                152.22,
            ]
        ],
        columns=POWER_STATION_BASELINE_COLUMNS,
    )
    nger.to_csv(directory / "NGER_FINAL.csv", index=False)
    power_stations.to_csv(directory / "PS_FINAL.csv", index=False)


def test_load_baseline_augmented_data_enforces_schema_and_types(tmp_path) -> None:
    write_augmented_snapshots(tmp_path)

    nger, power_stations = load_baseline_augmented_data(tmp_path)

    assert nger.columns.tolist() == NGER_BASELINE_COLUMNS
    assert power_stations.columns.tolist() == POWER_STATION_BASELINE_COLUMNS
    assert nger.loc[0, "year_start"] == 2014
    assert power_stations.loc[0, "postcode"] == "4660"
    assert pd.api.types.is_numeric_dtype(nger["lat"])
    assert pd.api.types.is_numeric_dtype(power_stations["capacity_mw"])


def test_load_baseline_augmented_data_rejects_schema_drift(tmp_path) -> None:
    write_augmented_snapshots(tmp_path)
    broken = pd.read_csv(tmp_path / "NGER_FINAL.csv").drop(columns="lon")
    broken.to_csv(tmp_path / "NGER_FINAL.csv", index=False)

    with pytest.raises(DataContractError, match="lon"):
        load_baseline_augmented_data(tmp_path)
