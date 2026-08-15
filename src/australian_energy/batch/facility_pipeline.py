"""NGER and Power Station acquisition, cleaning, and cached augmentation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

from australian_energy.quality import DataContractError, require_columns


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

NGER_CLEAN_COLUMNS = [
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

STATE_MAPPING = {
    "NEW SOUTH WALES": "NSW",
    "NSW": "NSW",
    "VICTORIA": "VIC",
    "VIC": "VIC",
    "QUEENSLAND": "QLD",
    "QLD": "QLD",
    "SOUTH AUSTRALIA": "SA",
    "SA": "SA",
    "WESTERN AUSTRALIA": "WA",
    "WA": "WA",
    "TASMANIA": "TAS",
    "TAS": "TAS",
    "NORTHERN TERRITORY": "NT",
    "NT": "NT",
    "AUSTRALIAN CAPITAL TERRITORY": "ACT",
    "ACT": "ACT",
}

FACILITY_NAME_STRIP_PATTERNS = (
    r"\bpower\s+station\b",
    r"\bsolar\s+farm\b",
    r"\bwind\s+farm\b",
    r"\benergy\s+facility\b",
    r"\bgeneration\s+facility\b",
    r"\bpower\s+plant\b",
    r"\bpower\s+project\b",
    r"\bhydro\s+power\b",
    r"\bhydropower\b",
    r"\brenewable\s+energy\b",
    r"\benergy\s+project\b",
    r"\bgas\s+turbine\b",
    r"\bcombined\s+cycle\b",
    r"\blfg\b",
)


@dataclass(frozen=True)
class OfficialSource:
    reporting_year: str | None
    page_url: str
    base_name: str
    title_patterns: tuple[str, ...]


NGER_SOURCES = (
    OfficialSource("2014-2015", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2014-15", "NGER.ID0075_1415", (r"Greenhouse and energy information", r"2014-?15")),
    OfficialSource("2015-2016", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2015-16", "NGER.ID0076_1516", (r"Greenhouse and energy information", r"2015-?16")),
    OfficialSource("2016-2017", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2016-17", "NGER.ID0077_1617", (r"Greenhouse and energy information", r"2016-?17")),
    OfficialSource("2017-2018", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2017-18", "NGER.ID0078_1718", (r"Greenhouse and energy information", r"2017-?18")),
    OfficialSource("2018-2019", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2018-19", "NGER.ID0079_1819", (r"Greenhouse and energy information", r"2018-?19")),
    OfficialSource("2019-2020", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2019-20", "NGER.ID0080_1920", (r"Greenhouse and energy information", r"2019-?20")),
    OfficialSource("2020-2021", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2020-21", "NGER.ID0081_2021", (r"Greenhouse and energy information", r"2020-?21")),
    OfficialSource("2021-2022", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2021-22", "NGER.ID0082_2122", (r"Greenhouse and energy information", r"2021-?22")),
    OfficialSource("2022-2023", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2022-23", "NGER.ID0083_2223", (r"Greenhouse and energy information", r"2022-?23")),
    OfficialSource("2023-2024", "https://cer.gov.au/markets/reports-and-data/nger-reporting-data-and-registers/electricity-sector-emissions-and-generation-data-2023-24", "NGER.ID0243_2324", (r"Greenhouse and energy information", r"2023[-–—]?24")),
)

POWER_STATION_SOURCE = OfficialSource(
    None,
    "https://cer.gov.au/markets/reports-and-data/large-scale-renewable-energy-data",
    "power-stations-and-projects-status",
    (r"Power stations and projects by status",),
)


def _require_cer_url(url: str) -> None:
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (
        hostname == "cer.gov.au" or hostname.endswith(".cer.gov.au")
    ):
        raise ValueError("Official source URL must use HTTPS on cer.gov.au")


def discover_official_download_link(
    page_url: str,
    title_patterns: list[str] | tuple[str, ...],
    filetype_preference: tuple[str, ...] = ("XLSX", "CSV"),
) -> str:
    """Discover the preferred matching download link on one official CER page."""

    _require_cer_url(page_url)
    response = requests.get(page_url, timeout=60)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    candidates: list[tuple[int, str]] = []
    preference = {kind.upper(): rank for rank, kind in enumerate(filetype_preference)}
    for anchor in soup.find_all("a", href=True):
        link_text = " ".join(anchor.get_text(" ", strip=True).split())
        if not all(re.search(pattern, link_text, flags=re.I) for pattern in title_patterns):
            continue
        detected = next(
            (
                kind.upper()
                for kind in filetype_preference
                if re.search(rf"\b{re.escape(kind)}\b", link_text, flags=re.I)
            ),
            None,
        )
        if detected is not None:
            candidates.append(
                (preference[detected], urljoin(page_url, anchor["href"]))
            )
    if not candidates:
        raise ValueError("No matching official CER download link was found")
    candidates.sort(key=lambda candidate: candidate[0])
    return candidates[0][1]


def download_official_file(url: str, destination: str | Path) -> Path:
    """Download one official source file with bounded timeout and chunking."""

    _require_cer_url(url)
    output_path = Path(destination)
    response = requests.get(url, stream=True, timeout=120)
    response.raise_for_status()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("wb") as stream:
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                stream.write(chunk)
    return output_path


def download_nger_sources(destination: str | Path) -> list[tuple[Path, str]]:
    """Download the ten historical NGER reporting-year sources."""

    output_dir = Path(destination)
    downloaded: list[tuple[Path, str]] = []
    for source in NGER_SOURCES:
        link = discover_official_download_link(
            source.page_url, source.title_patterns
        )
        suffix = ".csv" if urlparse(link).path.lower().endswith(".csv") else ".xlsx"
        path = download_official_file(link, output_dir / f"{source.base_name}{suffix}")
        downloaded.append((path, source.reporting_year or ""))
    return downloaded


def download_power_station_source(destination: str | Path) -> Path:
    """Download the historical approved Power Station source workbook."""

    link = discover_official_download_link(
        POWER_STATION_SOURCE.page_url, POWER_STATION_SOURCE.title_patterns
    )
    suffix = ".csv" if urlparse(link).path.lower().endswith(".csv") else ".xlsx"
    return download_official_file(
        link, Path(destination) / f"{POWER_STATION_SOURCE.base_name}{suffix}"
    )


def read_nger_source(path: str | Path) -> pd.DataFrame:
    """Read one historical NGER CSV or workbook source."""

    source_path = Path(path)
    suffix = source_path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(source_path)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(source_path)
    raise ValueError(f"Unsupported NGER source type: {source_path.suffix}")


def read_power_station_workbook(path: str | Path) -> pd.DataFrame:
    """Read the reference Approved sheet and three-row metadata offset."""

    return pd.read_excel(path, sheet_name="Approved", skiprows=3)


def _replace_pseudo_missing(value: object) -> object:
    if isinstance(value, str) and value in {"-", " - ", "", " "}:
        return np.nan
    return value


def _coalesce_columns(
    frame: pd.DataFrame, source_columns: list[str], target_column: str
) -> None:
    present = [column for column in source_columns if column in frame.columns]
    if not present:
        frame[target_column] = pd.NA
        return
    frame[target_column] = frame[present].bfill(axis=1).iloc[:, 0]


def _validate_reporting_year(reporting_year: str) -> int:
    match = re.fullmatch(r"(\d{4})-(\d{4})", reporting_year)
    if match is None or int(match.group(2)) != int(match.group(1)) + 1:
        raise ValueError("reporting_year must use YYYY-YYYY for consecutive years")
    return int(match.group(1))


def clean_nger(frame: pd.DataFrame, reporting_year: str) -> pd.DataFrame:
    """Clean one annual NGER frame using the historical normalization rules."""

    year_start = _validate_reporting_year(reporting_year)
    cleaned = frame.copy().map(_replace_pseudo_missing)
    cleaned["reporting_year"] = reporting_year
    cleaned["year_start"] = year_start

    aliases = {
        "reporting_entity": [
            "Reporting Entity",
            "Reporting entity",
            "Controlling corporation",
        ],
        "facility_name": ["Facility Name", "Facility name"],
        "type": ["Type"],
        "state": ["State"],
        "electricity_gj": [
            "Electricity Production GJ",
            "Electricity production GJ",
        ],
        "electricity_mwh": [
            "Electricity Production Mwh",
            "Electricity Production MWh",
            "Electricity production MWh",
        ],
        "scope1_tco2e": [
            "Scope 1 t CO2 e",
            "Total Scope 1 Emissions t CO2 e",
            "Total scope 1 emissions t CO2 e",
        ],
        "scope2_tco2e": [
            "Scope 2 t CO2 e",
            "Total Scope 2 Emissions t CO2 e",
            "Total Scope 2 Emissions t CO2 e 2",
            "Total scope 2 emissions t CO2 e",
        ],
        "total_emissions_tco2e": [
            "Total Emissions t CO2 e",
            "Total emissions t CO2 e",
        ],
        "emission_intensity_tco2e_per_mwh": [
            "Emission Intensity t Mwh",
            "Emission Intensity t CO2 e MWh",
            "Emission intensity t CO2 e MWh",
        ],
        "grid_connected": ["Grid Connected", "Grid Connected2", "Grid connected"],
        "grid": ["Grid"],
        "primary_fuel": ["Primary Fuel", "Primary fuel"],
        "important_notes": ["Important Notes", "Important notes"],
        "reporting_year": ["reporting_year"],
        "year_start": ["year_start"],
    }
    for target, sources in aliases.items():
        _coalesce_columns(cleaned, sources, target)

    text_columns = [
        "reporting_entity",
        "facility_name",
        "type",
        "state",
        "grid_connected",
        "grid",
        "primary_fuel",
        "important_notes",
        "reporting_year",
    ]
    for column in text_columns:
        cleaned[column] = cleaned[column].astype("string").str.strip()

    numeric_columns = [
        "electricity_gj",
        "electricity_mwh",
        "scope1_tco2e",
        "scope2_tco2e",
        "total_emissions_tco2e",
        "emission_intensity_tco2e_per_mwh",
        "year_start",
    ]
    for column in numeric_columns:
        cleaned[column] = pd.to_numeric(cleaned[column], errors="coerce")

    cleaned["state"] = cleaned["state"].str.upper().map(
        lambda value: STATE_MAPPING.get(value, value) if pd.notna(value) else value
    )
    cleaned = cleaned.sort_values(
        ["year_start", "state", "facility_name"], na_position="last"
    ).reset_index(drop=True)
    cleaned = cleaned.dropna(subset=["facility_name", "type"]).copy()
    cleaned["state"] = cleaned.groupby("facility_name")["state"].transform(
        lambda values: values.ffill().bfill()
    )
    missing_intensity = cleaned["emission_intensity_tco2e_per_mwh"].isna()
    cleaned.loc[missing_intensity, "emission_intensity_tco2e_per_mwh"] = (
        cleaned["total_emissions_tco2e"] / cleaned["electricity_mwh"]
    )
    cleaned = cleaned[cleaned["facility_name"] != "Corporate Total"]
    cleaned = cleaned.dropna(
        subset=[
            "electricity_mwh",
            "emission_intensity_tco2e_per_mwh",
            "electricity_gj",
        ]
    ).reset_index(drop=True)
    return cleaned[NGER_CLEAN_COLUMNS].copy()


def clean_nger_sources(
    sources: list[tuple[pd.DataFrame, str]] | tuple[tuple[pd.DataFrame, str], ...],
) -> pd.DataFrame:
    """Clean all years, then preserve cross-year state propagation."""

    annual_frames = [clean_nger(frame, year) for frame, year in sources]
    if not annual_frames:
        raise ValueError("At least one NGER source is required")
    cleaned = pd.concat(annual_frames, ignore_index=True)
    cleaned = cleaned.sort_values(
        ["year_start", "state", "facility_name"], na_position="last"
    ).reset_index(drop=True)
    cleaned["state"] = cleaned.groupby("facility_name")["state"].transform(
        lambda values: values.ffill().bfill()
    )
    return cleaned[NGER_CLEAN_COLUMNS].copy()


def clean_power_stations(frame: pd.DataFrame) -> pd.DataFrame:
    """Clean the approved Power Station sheet using historical rules."""

    cleaned = frame.copy()
    cleaned.columns = (
        cleaned.columns.astype(str)
        .str.strip()
        .str.lower()
        .str.replace(" ", "_", regex=False)
    )
    cleaned = cleaned.rename(
        columns={
            "power_station_name": "station_name",
            "installed_capacity_(mw)": "capacity_mw",
            "fuel_source_(s)": "fuel_source",
        }
    )
    columns = ["station_name", "state", "postcode", "capacity_mw", "fuel_source"]
    require_columns(cleaned, columns, "Power Station source")
    cleaned = cleaned[columns].copy()
    for column in ["station_name", "state", "fuel_source"]:
        cleaned[column] = cleaned[column].astype("string").str.strip()
    cleaned["capacity_mw"] = pd.to_numeric(cleaned["capacity_mw"], errors="coerce")
    cleaned["postcode"] = (
        pd.to_numeric(cleaned["postcode"], errors="coerce")
        .astype("Int64")
        .astype("string")
    )
    cleaned["state"] = cleaned["state"].str.upper()
    cleaned = cleaned.drop_duplicates(subset=["station_name", "state"])
    return cleaned.dropna(subset=["station_name", "state"]).reset_index(drop=True)


def _standardize_one_facility_name(raw: object) -> str:
    if pd.isna(raw):
        return ""
    normalized = re.sub(r"[^a-z0-9\s]", " ", str(raw).lower())
    for pattern in FACILITY_NAME_STRIP_PATTERNS:
        normalized = re.sub(pattern, "", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def standardize_facility_name(series: pd.Series) -> pd.Series:
    """Apply the historical integration name normalization to a Series."""

    return series.map(_standardize_one_facility_name)


def attach_cached_geocodes(
    frame: pd.DataFrame, geocoding_cache: pd.DataFrame
) -> pd.DataFrame:
    """Attach a complete persistent cache and never issue geocoding requests."""

    require_columns(frame, ["query"], "geocoding input")
    cache_columns = ["query", "formatted_address", "lat", "lon"]
    require_columns(geocoding_cache, cache_columns, "geocoding cache")
    if geocoding_cache["query"].duplicated().any():
        raise DataContractError("geocoding cache contains duplicate query rows")
    merged = frame.merge(
        geocoding_cache[cache_columns], on="query", how="left", validate="many_to_one"
    )
    missing = merged[["formatted_address", "lat", "lon"]].isna().any(axis=1)
    if missing.any():
        raise DataContractError(
            f"geocoding cache is missing complete results for {int(missing.sum())} rows"
        )
    return merged


def _require_exact_schema(
    frame: pd.DataFrame, expected_columns: list[str], label: str
) -> None:
    missing = [column for column in expected_columns if column not in frame.columns]
    extra = [column for column in frame.columns if column not in expected_columns]
    if missing or extra:
        raise DataContractError(
            f"{label} schema drift: missing={missing}, extra={extra}"
        )


def load_baseline_augmented_data(
    source_dir: str | Path,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load and validate the authoritative historical augmented snapshots."""

    directory = Path(source_dir)
    nger_path = directory / "NGER_FINAL.csv"
    power_station_path = directory / "PS_FINAL.csv"
    if not nger_path.is_file() or not power_station_path.is_file():
        raise FileNotFoundError("Both NGER_FINAL.csv and PS_FINAL.csv are required")

    nger = pd.read_csv(nger_path)
    power_stations = pd.read_csv(power_station_path, dtype={"postcode": "string"})
    _require_exact_schema(nger, NGER_BASELINE_COLUMNS, "NGER baseline snapshot")
    _require_exact_schema(
        power_stations,
        POWER_STATION_BASELINE_COLUMNS,
        "Power Station baseline snapshot",
    )

    nger_numeric = [
        "year_start",
        "electricity_gj",
        "electricity_mwh",
        "scope1_tco2e",
        "scope2_tco2e",
        "total_emissions_tco2e",
        "emission_intensity_tco2e_per_mwh",
        "lat",
        "lon",
    ]
    power_numeric = ["capacity_mw", "lat", "lon"]
    for column in nger_numeric:
        nger[column] = pd.to_numeric(nger[column], errors="coerce")
    for column in power_numeric:
        power_stations[column] = pd.to_numeric(
            power_stations[column], errors="coerce"
        )
    nger["year_start"] = nger["year_start"].astype("Int64")
    power_stations["postcode"] = power_stations["postcode"].astype("string")

    if nger[["lat", "lon"]].isna().any().any():
        raise DataContractError("NGER baseline snapshot has incomplete coordinates")
    if power_stations[["lat", "lon"]].isna().any().any():
        raise DataContractError(
            "Power Station baseline snapshot has incomplete coordinates"
        )
    return nger[NGER_BASELINE_COLUMNS], power_stations[POWER_STATION_BASELINE_COLUMNS]
