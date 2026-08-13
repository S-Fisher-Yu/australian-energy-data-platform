"""ABS Data by Region acquisition, cleaning, and baseline validation."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

from australian_energy.quality import (
    DataContractError,
    assert_no_fully_empty_columns,
    require_columns,
    validate_shape,
)


ABS_TABLE1_SHAPE = (29_090, 127)
ABS_TABLE2_SHAPE = (5_470, 115)
ABS_VALID_YEARS = frozenset({2011, *range(2016, 2025)})
SUBMITTED_STATE_ORDER = (
    "New South Wales",
    "Victoria",
    "Queensland",
    "South Australia",
    "Western Australia",
    "Tasmania",
    "Northern Territory",
    "Australian Capital Territory",
)


def _require_http_url(url: str, label: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{label} must be an absolute HTTP(S) URL")


def discover_abs_workbook_url(page_url: str, target_code: str) -> str:
    """Return the single XLSX link matching the declared ABS product code."""

    _require_http_url(page_url, "ABS methodology page")
    response = requests.get(page_url, timeout=60)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    xlsx_links = {
        urljoin(page_url, anchor["href"])
        for anchor in soup.find_all("a", href=True)
        if ".xlsx" in anchor["href"].lower()
    }
    matches = sorted(link for link in xlsx_links if target_code in link)
    if len(matches) != 1:
        raise ValueError(
            f"Expected a single XLSX link for {target_code}; observed {len(matches)}"
        )
    return matches[0]


def download_file(url: str, destination: str | Path) -> Path:
    """Download one bounded source artifact to the requested local path."""

    _require_http_url(url, "Download URL")
    output_path = Path(destination)
    response = requests.get(url, timeout=120)
    response.raise_for_status()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(response.content)
    return output_path


def _standardize_column_names(columns: pd.Index) -> pd.Index:
    return (
        columns.astype(str)
        .str.strip()
        .str.lower()
        .str.replace(r"[^\w\s]", "", regex=True)
        .str.replace(r"\s+", "_", regex=True)
    )


def _replace_abs_missing_symbol(value: object) -> object:
    if isinstance(value, str) and re.fullmatch(r"\s*-\s*", value):
        return np.nan
    return value


def clean_abs_table(
    workbook: str | Path,
    sheet_name: str,
    header_row: int = 6,
) -> pd.DataFrame:
    """Extract the submitted ABS cleaning behavior for one workbook sheet."""

    frame = pd.read_excel(workbook, sheet_name=sheet_name, header=header_row)
    frame.columns = _standardize_column_names(frame.columns)
    require_columns(frame, ["code", "label", "year"], sheet_name)
    frame = frame.map(_replace_abs_missing_symbol)

    frame["year"] = pd.to_numeric(frame["year"], errors="coerce")
    frame = frame[frame["year"].isin(ABS_VALID_YEARS)].copy()
    frame["code"] = frame["code"].astype(str).str.strip()
    frame["label"] = frame["label"].astype(str).str.strip()

    key_columns = {"code", "label", "year"}
    for column in frame.columns:
        if column not in key_columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")

    frame["year"] = frame["year"].astype("Int64")
    return frame.reset_index(drop=True)


def prepare_submitted_state_business_eda(
    table1: pd.DataFrame, year: int = 2024
) -> pd.DataFrame:
    """Preserve the submitted label-only state selection, including overlaps."""

    required = ["code", "label", "year", "total_number_of_businesses"]
    require_columns(table1, required, "ABS Table 1 EDA")
    selected = table1.loc[
        (table1["year"] == year) & table1["label"].isin(SUBMITTED_STATE_ORDER),
        required,
    ].copy()
    selected["label"] = pd.Categorical(
        selected["label"], categories=SUBMITTED_STATE_ORDER, ordered=True
    )
    return selected.sort_values("label").reset_index(drop=True)


def validate_abs_baseline(
    table1: pd.DataFrame,
    table2: pd.DataFrame,
    *,
    expected_table1: tuple[int, int] = ABS_TABLE1_SHAPE,
    expected_table2: tuple[int, int] = ABS_TABLE2_SHAPE,
) -> dict[str, int]:
    """Validate exact baseline shapes, duplicate counts, and empty columns."""

    validate_shape(table1, *expected_table1, label="ABS Table 1")
    validate_shape(table2, *expected_table2, label="ABS Table 2")

    table1_duplicates = int(table1.duplicated().sum())
    table2_duplicates = int(table2.duplicated().sum())
    if table1_duplicates or table2_duplicates:
        raise DataContractError(
            "ABS duplicate rows detected: "
            f"Table 1={table1_duplicates}, Table 2={table2_duplicates}"
        )

    assert_no_fully_empty_columns(table1, "ABS Table 1")
    assert_no_fully_empty_columns(table2, "ABS Table 2")
    table1_empty = int(table1.isna().all().sum())
    table2_empty = int(table2.isna().all().sum())

    return {
        "table1_rows": len(table1),
        "table1_columns": len(table1.columns),
        "table2_rows": len(table2),
        "table2_columns": len(table2.columns),
        "total_rows": len(table1) + len(table2),
        "table1_duplicates": table1_duplicates,
        "table2_duplicates": table2_duplicates,
        "table1_fully_empty_columns": table1_empty,
        "table2_fully_empty_columns": table2_empty,
    }
