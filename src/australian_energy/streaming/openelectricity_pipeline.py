"""Bounded OpenElectricity acquisition and historical data materialization."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
import time
from typing import Any
from urllib.parse import urlparse

import pandas as pd
import requests

from australian_energy.quality import DataContractError, require_columns


BASE_URL = "https://api.openelectricity.org.au/v4"
DATE_START = "2026-05-01T00:00:00"
DATE_END = "2026-05-08T00:00:00"
INTERVAL = "5m"
MAX_FACILITIES_PER_BATCH = 29

FACILITY_UNIT_COLUMNS = [
    "facility_code",
    "facility_code_display",
    "facility_name",
    "network_id",
    "network_region",
    "latitude",
    "longitude",
    "unit_code",
    "unit_code_display",
    "fueltech_id",
    "status_id",
    "capacity_registered",
    "capacity_maximum",
    "capacity_storage",
    "dispatch_type",
    "data_first_seen",
    "data_last_seen",
    "commencement_date",
    "expected_closure_date",
    "description",
]

PUBLISHING_COLUMNS = [
    "timestamp",
    "facility_code",
    "facility_name",
    "network_region",
    "latitude",
    "longitude",
    "power_mw",
    "emissions_t",
    "market_price",
    "market_demand",
    "unit_codes",
    "fueltech_ids",
    "total_capacity_registered",
]


def validate_request_window(
    date_start: str, date_end: str, interval: str = INTERVAL
) -> None:
    """Enforce the historical five-minute request and official eight-day bound."""

    if interval != INTERVAL:
        raise ValueError("The strict baseline requires a 5m interval")
    try:
        start = datetime.fromisoformat(date_start)
        end = datetime.fromisoformat(date_end)
    except ValueError as error:
        raise ValueError("The request window must use ISO date-time values") from error
    if end <= start:
        raise ValueError("The request window must have a valid increasing range")
    if end - start > timedelta(days=8):
        raise ValueError("A 5m OpenElectricity request cannot exceed eight days")


def _validate_payload(payload: object, label: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise DataContractError(f"{label} response must be a JSON object")
    if payload.get("success") is not True:
        raise DataContractError(f"{label} response did not report success")
    if not isinstance(payload.get("data"), list):
        raise DataContractError(f"{label} response data must be a list")
    return payload


class OpenElectricityClient:
    """Secret-safe client with bounded retries and successful-response caching."""

    def __init__(
        self,
        api_key: str | None,
        cache_dir: str | Path,
        *,
        base_url: str = BASE_URL,
        session: Any | None = None,
        timeout_seconds: float = 60,
        max_attempts: int = 3,
    ) -> None:
        parsed = urlparse(base_url)
        if (
            parsed.scheme != "https"
            or parsed.hostname != "api.openelectricity.org.au"
            or parsed.path.rstrip("/") != "/v4"
        ):
            raise ValueError("OpenElectricity base URL must be the official v4 API")
        if max_attempts < 1 or max_attempts > 5:
            raise ValueError("max_attempts must be between 1 and 5")
        if timeout_seconds <= 0 or timeout_seconds > 300:
            raise ValueError("timeout_seconds must be between 0 and 300")
        self._api_key = api_key.strip() if api_key else None
        self.cache_dir = Path(cache_dir)
        self.base_url = base_url.rstrip("/")
        self.session = session or requests.Session()
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max_attempts

    def _cache_path(self, cache_name: str) -> Path:
        if not cache_name or Path(cache_name).is_absolute():
            raise ValueError("cache_name must be a relative file name")
        cache_root = self.cache_dir.resolve()
        path = (self.cache_dir / cache_name).resolve()
        if not path.is_relative_to(cache_root):
            raise ValueError("cache_name cannot escape the cache directory")
        return path

    def get_json(
        self,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        cache_name: str,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Read a validated cache or issue one bounded authenticated GET."""

        if not endpoint.startswith("/") or "://" in endpoint:
            raise ValueError("endpoint must be an API-relative path")
        cache_path = self._cache_path(cache_name)
        if cache_path.is_file() and not force_refresh:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            return _validate_payload(payload, endpoint)
        if not self._api_key:
            raise ValueError(
                "Missing OPENELECTRICITY_API_KEY in the project-local .env"
            )

        url = f"{self.base_url}{endpoint}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                response = self.session.get(
                    url,
                    headers=headers,
                    params=params,
                    timeout=self.timeout_seconds,
                )
                response.raise_for_status()
                payload = _validate_payload(response.json(), endpoint)
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                temporary = cache_path.with_suffix(cache_path.suffix + ".tmp")
                temporary.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                temporary.replace(cache_path)
                return payload
            except (requests.RequestException, ValueError, DataContractError) as error:
                last_error = error
                if attempt < self.max_attempts:
                    time.sleep(min(2 ** (attempt - 1), 4))
        raise RuntimeError(
            f"OpenElectricity request failed after {self.max_attempts} attempts "
            f"for endpoint {endpoint}"
        ) from last_error

    def fetch_facilities(self, *, force_refresh: bool = False) -> dict[str, Any]:
        return self.get_json(
            "/facilities/",
            cache_name="facilities.json",
            force_refresh=force_refresh,
        )

    def fetch_facility_timeseries(
        self,
        facility_codes: list[str],
        *,
        date_start: str = DATE_START,
        date_end: str = DATE_END,
        interval: str = INTERVAL,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        validate_request_window(date_start, date_end, interval)
        codes = list(dict.fromkeys(str(code) for code in facility_codes if code))
        if not codes:
            raise ValueError("At least one facility code is required")

        combined: list[dict[str, Any]] = []
        batch_count = 0
        for offset in range(0, len(codes), MAX_FACILITIES_PER_BATCH):
            batch_count += 1
            batch = codes[offset : offset + MAX_FACILITIES_PER_BATCH]
            digest = hashlib.sha256("\n".join(batch).encode("utf-8")).hexdigest()[:12]
            payload = self.get_json(
                "/data/facilities/NEM",
                params={
                    "metrics": ["power", "emissions"],
                    "facility_code": batch,
                    "interval": interval,
                    "date_start": date_start,
                    "date_end": date_end,
                },
                cache_name=f"facility_timeseries_batch_{batch_count:02d}_{digest}.json",
                force_refresh=force_refresh,
            )
            combined.extend(payload["data"])
        return {
            "version": "combined_batches",
            "success": True,
            "data": combined,
            "total_batches": batch_count,
            "total_metric_blocks": len(combined),
        }

    def fetch_market_timeseries(
        self,
        *,
        date_start: str = DATE_START,
        date_end: str = DATE_END,
        interval: str = INTERVAL,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        validate_request_window(date_start, date_end, interval)
        return self.get_json(
            "/market/network/NEM",
            params={
                "metrics": ["price", "demand"],
                "interval": interval,
                "date_start": date_start,
                "date_end": date_end,
                "primary_grouping": "network_region",
            },
            cache_name="market_price_demand_2026-05-01_2026-05-08.json",
            force_refresh=force_refresh,
        )


def flatten_facility_records(payload: dict[str, Any]) -> pd.DataFrame:
    """Expand the facilities response to the historical facility-unit grain."""

    validated = _validate_payload(payload, "facilities")
    rows: list[dict[str, Any]] = []
    for facility in validated["data"]:
        if not isinstance(facility, dict):
            raise DataContractError("Facility records must be JSON objects")
        location = facility.get("location") or {}
        units = facility.get("units") or []
        if not isinstance(location, dict) or not isinstance(units, list):
            raise DataContractError("Facility location/units schema drift detected")
        for unit in units:
            if not isinstance(unit, dict):
                raise DataContractError("Facility unit records must be JSON objects")
            rows.append(
                {
                    "facility_code": facility.get("code"),
                    "facility_code_display": facility.get("code_display"),
                    "facility_name": facility.get("name"),
                    "network_id": facility.get("network_id"),
                    "network_region": facility.get("network_region"),
                    "latitude": location.get("lat"),
                    "longitude": location.get("lng"),
                    "unit_code": unit.get("code"),
                    "unit_code_display": unit.get("code_display"),
                    "fueltech_id": unit.get("fueltech_id"),
                    "status_id": unit.get("status_id"),
                    "capacity_registered": unit.get("capacity_registered"),
                    "capacity_maximum": unit.get("capacity_maximum"),
                    "capacity_storage": unit.get("capacity_storage"),
                    "dispatch_type": unit.get("dispatch_type"),
                    "data_first_seen": unit.get("data_first_seen"),
                    "data_last_seen": unit.get("data_last_seen"),
                    "commencement_date": unit.get("commencement_date"),
                    "expected_closure_date": unit.get("expected_closure_date"),
                    "description": facility.get("description"),
                }
            )
    return pd.DataFrame(rows, columns=FACILITY_UNIT_COLUMNS)


def _timeseries_rows(
    payload: dict[str, Any], grouping_field: str
) -> pd.DataFrame:
    validated = _validate_payload(payload, "time-series")
    rows: list[dict[str, Any]] = []
    for metric_block in validated["data"]:
        if not isinstance(metric_block, dict):
            raise DataContractError("Time-series metric blocks must be objects")
        for result in metric_block.get("results", []):
            if not isinstance(result, dict):
                raise DataContractError("Time-series results must be objects")
            columns = result.get("columns") or {}
            if grouping_field == "unit_code":
                grouping_value = columns.get("unit_code")
            else:
                grouping_value = (
                    columns.get("network_region")
                    or columns.get("region")
                    or columns.get("network_region_code")
                )
            for point in result.get("data", []):
                if not isinstance(point, list) or len(point) < 2:
                    raise DataContractError("Time-series points must be [timestamp, value]")
                rows.append(
                    {
                        "network_code": metric_block.get("network_code"),
                        "metric": metric_block.get("metric"),
                        "metric_unit": metric_block.get("unit"),
                        "interval": metric_block.get("interval"),
                        grouping_field: grouping_value,
                        "timestamp": point[0],
                        "value": point[1],
                    }
                )
    return pd.DataFrame(rows)


def integrate_facility_timeseries(
    facility_units: pd.DataFrame,
    facility_timeseries_payload: dict[str, Any],
    market_payload: dict[str, Any],
) -> pd.DataFrame:
    """Aggregate unit data to facilities and attach regional price/demand."""

    lookup_columns = [
        "facility_code",
        "facility_name",
        "network_id",
        "network_region",
        "latitude",
        "longitude",
        "unit_code",
        "fueltech_id",
        "status_id",
        "capacity_registered",
    ]
    require_columns(facility_units, lookup_columns, "facility-unit metadata")
    operating = facility_units[
        (facility_units["network_id"] == "NEM")
        & (facility_units["status_id"] == "operating")
    ].copy()

    unit_long = _timeseries_rows(facility_timeseries_payload, "unit_code")
    require_columns(
        unit_long,
        ["network_code", "metric", "interval", "unit_code", "timestamp", "value"],
        "facility time-series",
    )
    unit_wide = (
        unit_long.pivot_table(
            index=["network_code", "interval", "unit_code", "timestamp"],
            columns="metric",
            values="value",
            aggfunc="first",
        )
        .reset_index()
        .rename(columns={"power": "power_mw", "emissions": "emissions_t"})
    )
    unit_wide.columns.name = None
    require_columns(unit_wide, ["power_mw", "emissions_t"], "unit time-series")

    facility_lookup = operating[
        [
            "facility_code",
            "facility_name",
            "network_region",
            "latitude",
            "longitude",
            "unit_code",
            "fueltech_id",
            "capacity_registered",
        ]
    ].copy()
    unit_integrated = unit_wide.merge(facility_lookup, on="unit_code", how="left")
    facility_integrated = (
        unit_integrated.groupby(
            [
                "network_code",
                "interval",
                "timestamp",
                "facility_code",
                "facility_name",
                "network_region",
                "latitude",
                "longitude",
            ],
            dropna=False,
        )
        .agg(
            {
                "power_mw": "sum",
                "emissions_t": "sum",
                "unit_code": lambda values: ",".join(
                    sorted(values.dropna().astype(str).unique())
                ),
                "fueltech_id": lambda values: ",".join(
                    sorted(values.dropna().astype(str).unique())
                ),
                "capacity_registered": "sum",
            }
        )
        .reset_index()
        .rename(
            columns={
                "unit_code": "unit_codes",
                "fueltech_id": "fueltech_ids",
                "capacity_registered": "total_capacity_registered",
            }
        )
    )

    market_long = _timeseries_rows(market_payload, "network_region")
    require_columns(
        market_long,
        ["network_code", "metric", "interval", "network_region", "timestamp", "value"],
        "market time-series",
    )
    market_wide = (
        market_long.pivot_table(
            index=["network_code", "interval", "network_region", "timestamp"],
            columns="metric",
            values="value",
            aggfunc="first",
        )
        .reset_index()
        .rename(columns={"price": "market_price", "demand": "market_demand"})
    )
    market_wide.columns.name = None
    require_columns(market_wide, ["market_price", "market_demand"], "market wide")

    return facility_integrated.merge(
        market_wide[
            ["timestamp", "network_region", "market_price", "market_demand"]
        ],
        on=["timestamp", "network_region"],
        how="left",
    )


def materialize_publishing_frame(integrated: pd.DataFrame) -> pd.DataFrame:
    """Apply the historical 13-column filtering, typing, deduplication, and sort."""

    require_columns(integrated, PUBLISHING_COLUMNS, "integrated OpenElectricity data")
    result = integrated.dropna(
        subset=[
            "facility_code",
            "facility_name",
            "network_region",
            "latitude",
            "longitude",
        ]
    )[PUBLISHING_COLUMNS].copy()
    result["timestamp"] = pd.to_datetime(result["timestamp"], errors="coerce")
    numeric_columns = [
        "latitude",
        "longitude",
        "power_mw",
        "emissions_t",
        "market_price",
        "market_demand",
        "total_capacity_registered",
    ]
    for column in numeric_columns:
        result[column] = pd.to_numeric(result[column], errors="coerce")
    result["total_capacity_registered"] = result[
        "total_capacity_registered"
    ].fillna(0)
    result = result.dropna(
        subset=[
            "timestamp",
            "latitude",
            "longitude",
            "power_mw",
            "emissions_t",
            "market_price",
            "market_demand",
        ]
    )
    result = result.drop_duplicates(
        subset=["timestamp", "facility_code"], keep="last"
    )
    result = result.sort_values(["timestamp", "facility_code"]).reset_index(drop=True)
    validate_publishing_frame(result)
    return result


def validate_publishing_frame(frame: pd.DataFrame) -> None:
    """Fail on drift in the historical MQTT publishing data contract."""

    if frame.columns.tolist() != PUBLISHING_COLUMNS:
        raise DataContractError(
            "OpenElectricity publishing schema drift: expected exactly 13 columns"
        )
    if frame.isna().any().any():
        raise DataContractError("OpenElectricity publishing frame contains missing values")
    if frame.duplicated(subset=["timestamp", "facility_code"]).any():
        raise DataContractError(
            "OpenElectricity publishing frame contains duplicate facility-time rows"
        )
    timestamps = pd.to_datetime(frame["timestamp"], errors="coerce")
    if timestamps.isna().any():
        raise DataContractError("OpenElectricity publishing timestamps are invalid")
    start = pd.Timestamp(DATE_START, tz="Australia/Sydney")
    end = pd.Timestamp(DATE_END, tz="Australia/Sydney")
    comparable = timestamps
    if comparable.dt.tz is None:
        comparable = comparable.dt.tz_localize("Australia/Sydney")
    if not comparable.empty and ((comparable < start).any() or (comparable >= end).any()):
        raise DataContractError("OpenElectricity publishing timestamps are outside the baseline window")
    expected_order = frame.sort_values(["timestamp", "facility_code"]).index.tolist()
    if expected_order != frame.index.tolist():
        raise DataContractError(
            "OpenElectricity publishing frame is not in event-time/facility order"
        )
