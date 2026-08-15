from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from australian_energy.streaming.openelectricity_pipeline import (
    OpenElectricityClient,
    PUBLISHING_COLUMNS,
    flatten_facility_records,
    integrate_facility_timeseries,
    materialize_publishing_frame,
    validate_publishing_frame,
    validate_request_window,
)
from australian_energy.quality import DataContractError


FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_flatten_facility_records_preserves_units_and_optional_metadata() -> None:
    result = flatten_facility_records(
        load_fixture("openelectricity_facilities.json")
    )

    assert result.shape == (5, 20)
    assert result["facility_code"].value_counts().loc["FAC1"] == 2
    assert result.loc[result["facility_code"] == "FAC3", "latitude"].isna().all()
    assert result.loc[result["unit_code"] == "U3", "capacity_registered"].isna().all()


def test_integrate_facility_timeseries_aggregates_units_and_market_context() -> None:
    facilities = flatten_facility_records(
        load_fixture("openelectricity_facilities.json")
    )

    result = integrate_facility_timeseries(
        facilities,
        load_fixture("openelectricity_facility_timeseries.json"),
        load_fixture("openelectricity_market.json"),
    )

    first = result.loc[
        (result["facility_code"] == "FAC1")
        & (result["timestamp"] == "2026-05-01T00:00:00+10:00")
    ].iloc[0]
    assert first["power_mw"] == 3.0
    assert first["emissions_t"] == pytest.approx(0.3)
    assert first["unit_codes"] == "U1,U2"
    assert first["fueltech_ids"] == "gas_ccgt,solar_utility"
    assert first["total_capacity_registered"] == 15.0
    assert first["market_price"] == 50.0
    assert first["market_demand"] == 7000.0


def test_materialization_preserves_historical_filter_deduplicate_and_sort() -> None:
    facilities = flatten_facility_records(
        load_fixture("openelectricity_facilities.json")
    )
    integrated = integrate_facility_timeseries(
        facilities,
        load_fixture("openelectricity_facility_timeseries.json"),
        load_fixture("openelectricity_market.json"),
    )
    duplicate = integrated.iloc[[0]].copy()
    duplicate.loc[:, "power_mw"] = 99.0

    result = materialize_publishing_frame(
        pd.concat([integrated, duplicate], ignore_index=True)
    )

    assert result.columns.tolist() == PUBLISHING_COLUMNS
    assert len(result) == 4
    assert result["facility_code"].nunique() == 2
    assert result.loc[0, "facility_code"] == "FAC1"
    assert result.loc[0, "power_mw"] == 99.0
    assert result.loc[result["facility_code"] == "FAC2", "emissions_t"].iloc[-1] == 0.0
    assert result.loc[result["facility_code"] == "FAC2", "total_capacity_registered"].eq(0).all()
    validate_publishing_frame(result)


def test_validation_rejects_schema_drift_and_duplicate_facility_time() -> None:
    valid = pd.DataFrame(
        [
            {
                "timestamp": pd.Timestamp("2026-05-01T00:00:00+10:00"),
                "facility_code": "FAC1",
                "facility_name": "Fixture",
                "network_region": "NSW1",
                "latitude": -33.8,
                "longitude": 151.2,
                "power_mw": 1.0,
                "emissions_t": 0.1,
                "market_price": 50.0,
                "market_demand": 7000.0,
                "unit_codes": "U1",
                "fueltech_ids": "gas_ccgt",
                "total_capacity_registered": 10.0,
            }
        ]
    )
    with pytest.raises(DataContractError, match="schema"):
        validate_publishing_frame(valid.assign(unexpected=1))
    with pytest.raises(DataContractError, match="duplicate"):
        validate_publishing_frame(pd.concat([valid, valid], ignore_index=True))


@pytest.mark.parametrize(
    ("date_start", "date_end", "interval"),
    [
        ("2026-05-01T00:00:00", "2026-05-10T00:00:00", "5m"),
        ("2026-05-01T00:00:00", "2026-05-08T00:00:00", "1h"),
    ],
)
def test_request_window_is_bounded(
    date_start: str, date_end: str, interval: str
) -> None:
    with pytest.raises(ValueError):
        validate_request_window(date_start, date_end, interval)


def test_client_reads_a_successful_cache_without_an_api_key(tmp_path) -> None:
    cached = tmp_path / "facilities.json"
    cached.write_text(
        json.dumps(load_fixture("openelectricity_facilities.json")),
        encoding="utf-8",
    )
    client = OpenElectricityClient(api_key=None, cache_dir=tmp_path)

    result = client.get_json("/facilities/", cache_name="facilities.json")

    assert result["success"] is True
    assert result["total_records"] == 4


def test_client_requires_local_configuration_before_a_cache_miss(tmp_path) -> None:
    client = OpenElectricityClient(api_key=None, cache_dir=tmp_path)

    with pytest.raises(ValueError, match="OPENELECTRICITY_API_KEY"):
        client.get_json("/facilities/", cache_name="facilities.json")


class FakeResponse:
    status_code = 200

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"success": True, "data": [], "total_records": 0}


class FakeSession:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def get(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return FakeResponse()


def test_client_sends_secret_only_in_authorization_header_and_caches(
    tmp_path,
) -> None:
    session = FakeSession()
    client = OpenElectricityClient(
        api_key="fixture-secret",
        cache_dir=tmp_path,
        session=session,
    )

    result = client.get_json(
        "/facilities/",
        params={"network_id": "NEM"},
        cache_name="facilities.json",
    )

    assert result["success"] is True
    assert session.calls[0]["headers"]["Authorization"] == "Bearer fixture-secret"
    assert "fixture-secret" not in session.calls[0]["url"]
    assert (tmp_path / "facilities.json").is_file()
