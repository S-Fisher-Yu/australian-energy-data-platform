"""Reusable DataFrame contract checks."""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd


class DataContractError(ValueError):
    """Raised when an observed dataset violates a declared contract."""


def require_columns(
    frame: pd.DataFrame, columns: Iterable[str], label: str
) -> None:
    """Require every declared column and report only the missing names."""

    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise DataContractError(f"{label} is missing required columns: {missing}")


def assert_no_fully_empty_columns(frame: pd.DataFrame, label: str) -> None:
    """Reject frames that contain one or more entirely missing columns."""

    empty_columns = frame.columns[frame.isna().all()].tolist()
    if empty_columns:
        raise DataContractError(f"{label} has fully empty columns: {empty_columns}")


def validate_shape(
    frame: pd.DataFrame,
    expected_rows: int,
    expected_columns: int,
    label: str,
) -> None:
    """Require an exact DataFrame shape and include both shapes on failure."""

    observed_rows, observed_columns = frame.shape
    if (observed_rows, observed_columns) != (expected_rows, expected_columns):
        raise DataContractError(
            f"{label}: expected {expected_rows} rows x {expected_columns} columns; "
            f"observed {observed_rows} rows x {observed_columns} columns"
        )
