from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from australian_energy.batch.abs_pipeline import (
    clean_abs_table,
    discover_abs_workbook_url,
    download_file,
    prepare_baseline_state_business_eda,
    validate_abs_baseline,
)
from australian_energy.quality import DataContractError


FIXTURE_WORKBOOK = Path(__file__).parent / "fixtures" / "abs_sample.xlsx"


class FakeResponse:
    def __init__(self, *, text: str = "", content: bytes = b"") -> None:
        self.text = text
        self.content = content

    def raise_for_status(self) -> None:
        return None


def test_discovery_returns_the_single_matching_xlsx_url(monkeypatch) -> None:
    html = """
    <html><body>
      <a href="/files/unrelated.xlsx">Other workbook</a>
      <a href="/downloads/14100DO0003_2011-24.xlsx">Target</a>
      <a href="/downloads/14100DO0003_2011-24.xlsx">Duplicate target link</a>
    </body></html>
    """
    monkeypatch.setattr(
        "australian_energy.batch.abs_pipeline.requests.get",
        lambda *args, **kwargs: FakeResponse(text=html),
    )

    result = discover_abs_workbook_url(
        "https://www.abs.gov.au/methodologies/example", "14100DO0003"
    )

    assert result == (
        "https://www.abs.gov.au/downloads/14100DO0003_2011-24.xlsx"
    )


@pytest.mark.parametrize(
    "links",
    [
        '<a href="/files/unrelated.xlsx">Other</a>',
        (
            '<a href="/files/14100DO0003_a.xlsx">A</a>'
            '<a href="/files/14100DO0003_b.xlsx">B</a>'
        ),
    ],
)
def test_discovery_rejects_a_non_unique_match(monkeypatch, links: str) -> None:
    monkeypatch.setattr(
        "australian_energy.batch.abs_pipeline.requests.get",
        lambda *args, **kwargs: FakeResponse(text=links),
    )

    with pytest.raises(ValueError, match="single.*14100DO0003"):
        discover_abs_workbook_url("https://www.abs.gov.au/example", "14100DO0003")


def test_download_file_writes_the_response_bytes(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        "australian_energy.batch.abs_pipeline.requests.get",
        lambda *args, **kwargs: FakeResponse(content=b"bounded-workbook-content"),
    )
    destination = tmp_path / "nested" / "workbook.xlsx"

    result = download_file("https://example.test/workbook.xlsx", destination)

    assert result == destination
    assert destination.read_bytes() == b"bounded-workbook-content"


def test_clean_abs_table_preserves_the_historical_cleaning_behavior() -> None:
    frame = clean_abs_table(FIXTURE_WORKBOOK, "Table 1")

    assert frame.columns.tolist() == [
        "code",
        "label",
        "year",
        "total_number_of_businesses_",
        "value_dollars",
    ]
    assert frame["year"].tolist() == [2011, 2016, 2024]
    assert str(frame["year"].dtype) == "Int64"
    assert frame["code"].tolist() == ["AUS", "001", "NSW"]
    assert frame["label"].tolist() == ["Australia", "Sample Region", "New South Wales"]
    assert pd.isna(frame.loc[1, "total_number_of_businesses_"])
    assert frame.loc[2, "total_number_of_businesses_"] == 500
    assert pd.isna(frame.loc[2, "value_dollars"])


def test_clean_abs_table_exposes_a_fully_empty_column_for_validation() -> None:
    frame = clean_abs_table(FIXTURE_WORKBOOK, "Table 2")

    assert frame["all_missing"].isna().all()


def test_validate_abs_baseline_returns_literal_checkpoint_counts() -> None:
    table1 = clean_abs_table(FIXTURE_WORKBOOK, "Table 1")
    table2 = clean_abs_table(FIXTURE_WORKBOOK, "Table 2").drop(
        columns="all_missing"
    )

    summary = validate_abs_baseline(
        table1,
        table2,
        expected_table1=table1.shape,
        expected_table2=table2.shape,
    )

    assert summary == {
        "table1_rows": 3,
        "table1_columns": 5,
        "table2_rows": 2,
        "table2_columns": 4,
        "total_rows": 5,
        "table1_duplicates": 0,
        "table2_duplicates": 0,
        "table1_fully_empty_columns": 0,
        "table2_fully_empty_columns": 0,
    }


def test_validate_abs_baseline_rejects_duplicate_rows() -> None:
    table1 = clean_abs_table(FIXTURE_WORKBOOK, "Table 1")
    table1 = pd.concat([table1, table1.iloc[[0]]], ignore_index=True)
    table2 = clean_abs_table(FIXTURE_WORKBOOK, "Table 2").drop(
        columns="all_missing"
    )

    with pytest.raises(DataContractError, match="duplicate"):
        validate_abs_baseline(
            table1,
            table2,
            expected_table1=table1.shape,
            expected_table2=table2.shape,
        )


def test_validate_abs_baseline_rejects_fully_empty_columns() -> None:
    table1 = clean_abs_table(FIXTURE_WORKBOOK, "Table 1")
    table2 = clean_abs_table(FIXTURE_WORKBOOK, "Table 2")

    with pytest.raises(DataContractError, match="fully empty"):
        validate_abs_baseline(
            table1,
            table2,
            expected_table1=table1.shape,
            expected_table2=table2.shape,
        )


def test_state_eda_preserves_historical_label_only_selection() -> None:
    frame = pd.DataFrame(
        [
            ("1", "New South Wales", 2024, 896_560),
            ("8", "Australian Capital Territory", 2024, 36_316),
            ("8ACTE", "Australian Capital Territory", 2024, 36_232),
            ("801", "Australian Capital Territory", 2024, 36_232),
            ("8", "Australian Capital Territory", 2023, 35_000),
            ("AUS", "Australia", 2024, 2_500_000),
        ],
        columns=["code", "label", "year", "total_number_of_businesses"],
    )

    result = prepare_baseline_state_business_eda(frame, year=2024)

    assert len(result) == 4
    assert result["label"].nunique() == 2
    assert set(result.loc[result["label"] == "Australian Capital Territory", "code"]) == {
        "8",
        "8ACTE",
        "801",
    }
