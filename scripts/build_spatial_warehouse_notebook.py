"""Build the public spatial warehouse notebook."""

import hashlib
from pathlib import Path

import nbformat as nbf


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = (
    PROJECT_ROOT
    / "notebooks"
    / "batch"
    / "03_spatial_energy_warehouse.ipynb"
)


def stable_cell_id(cell_type: str, text: str) -> str:
    payload = f"{cell_type}\0{text.strip()}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def markdown(text: str) -> nbf.NotebookNode:
    cell = nbf.v4.new_markdown_cell(text.strip())
    cell["id"] = stable_cell_id("markdown", text)
    return cell


def code(text: str) -> nbf.NotebookNode:
    cell = nbf.v4.new_code_cell(text.strip())
    cell["id"] = stable_cell_id("code", text)
    return cell


notebook = nbf.v4.new_notebook(
    metadata={
        "kernelspec": {
            "display_name": "Python 3",
            "language": "python",
            "name": "python3",
        },
        "language_info": {"name": "python", "version": "3.12"},
    }
)

notebook.cells = [
    markdown(
        """
# Spatial energy warehouse in PostgreSQL/PostGIS

This notebook reproduces the historical NGER–Power Station matching and ABS
context joins, then migrates the materialized layers from DuckDB to the
dedicated local PostgreSQL database `australian_energy_portfolio`, schema
`energy_core`.

The migration changes persistence technology only. The historical matching
order, nearest-year mapping, aggregation rules, mixed grain, and zero-match
baseline remain unchanged.
"""
    ),
    code(
        """
import os
from pathlib import Path

import pandas as pd
from sqlalchemy import text

from australian_energy.batch.database import (
    ALLOWED_REPLACEMENT_TABLES,
    energy_core_table_summary,
    connect_project_database,
    nearest_facility_distances,
)
from australian_energy.batch.integration import (
    build_batch_tables,
    rebuild_energy_core_warehouse,
)
from australian_energy.batch.facility_pipeline import (
    load_baseline_augmented_data,
)
from australian_energy.config import Settings

PROJECT_ROOT = next(
    (
        candidate
        for candidate in (Path.cwd(), *Path.cwd().parents)
        if (candidate / "pyproject.toml").is_file()
    ),
    None,
)
if PROJECT_ROOT is None:
    raise RuntimeError("Run this notebook from inside the project")

DATA_DIR = PROJECT_ROOT / "data" / "processed" / "batch"
SQL_PATH = PROJECT_ROOT / "sql" / "003_facility_metadata_view.sql"
"""
    ),
    markdown(
        """
## 1. Load the four strict-baseline inputs

The ignored local files are outputs of Notebooks 01 and 02. Their contracts are
checked again before integration; no source evidence is modified.
"""
    ),
    code(
        """
nger, power_stations = load_baseline_augmented_data(DATA_DIR)
abs1 = pd.read_csv(DATA_DIR / "abs_table1_cleaned.csv", low_memory=False)
abs2 = pd.read_csv(DATA_DIR / "abs_table2_cleaned.csv", low_memory=False)

input_summary = pd.DataFrame(
    {
        "rows": [len(nger), len(power_stations), len(abs1), len(abs2)],
        "columns": [
            len(nger.columns),
            len(power_stations.columns),
            len(abs1.columns),
            len(abs2.columns),
        ],
    },
    index=["NGER", "Power Station", "ABS Table 1", "ABS Table 2"],
)
input_summary
"""
    ),
    markdown(
        """
## 2. Standardize, match, and attach ABS context

Matching is deliberately not improved:

1. exact standardized facility name within the same state and standardized fuel;
2. first three significant words within the same state and fuel; then
3. retain unmatched NGER rows and append unused Power Station rows.

The historical result has no successful source-level facility matches. That is
an important finding, not an error to conceal.
"""
    ),
    code(
        """
tables = build_batch_tables(nger, power_stations, abs1, abs2)
integrated = tables["int_nger_ps"]
final = tables["final_integrated"]

match_counts = integrated["match_quality"].value_counts()
assert int(match_counts.get("exact", 0)) == 0
assert int(match_counts.get("core_word", 0)) == 0
assert len(integrated) == 4_913
assert final.shape == (4_913, 154)

pd.DataFrame(
    [
        {
            "table": name,
            "rows": len(frame),
            "columns": len(frame.columns),
        }
        for name, frame in tables.items()
    ]
)
"""
    ),
    code(
        """
match_counts.rename("rows").to_frame()
"""
    ),
    markdown(
        """
## 3. ABS coverage and baseline caveats

The nearest-year rule can select a future ABS year, so some facility records
receive look-ahead context. Table 2 count-like columns are summed across SA2s,
while percentage-like columns are averaged without population or employment
weights. These operations are preserved for strict reproduction and should not
be interpreted as a corrected analytical model.

The final table also mixes annual NGER records with undated Power Station-only
records, while state-year ABS context repeats across many rows. It is not a
single-grain facility-year fact table.
"""
    ),
    code(
        """
abs2_measure_columns = [
    column
    for column in final.columns
    if column.startswith("abs2_") and column != "abs2_year"
]
coverage = pd.DataFrame(
    {
        "rows": final.groupby("state_std", dropna=False).size(),
        "ABS1 coverage %": final.groupby("state_std", dropna=False)[
            "abs_total_businesses"
        ].apply(lambda values: round(values.notna().mean() * 100, 1)),
        "ABS2 coverage %": final.groupby("state_std", dropna=False)[
            abs2_measure_columns[0]
        ].apply(lambda values: round(values.notna().mean() * 100, 1)),
    }
)
coverage
"""
    ),
    markdown(
        """
## 4. Persist the seven allowlisted layers

This cell may replace only the seven documented tables inside
`australian_energy_portfolio.energy_core`. It cannot target another database,
schema, or table. PostgreSQL's 63-byte identifier limit is applied explicitly;
the in-memory analytical column names remain unchanged and any truncation
collision fails before writing.
"""
    ),
    code(
        """
settings = Settings.from_env(PROJECT_ROOT / ".env")
ALLOW_TABLE_REPLACEMENT = (
    os.getenv("ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT", "0") == "1"
)
if not ALLOW_TABLE_REPLACEMENT:
    raise RuntimeError(
        "Set ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT=1 to rebuild energy_core"
    )
engine = connect_project_database(settings)

with engine.connect() as connection:
    existing_before = set(
        connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'energy_core'"
            )
        ).scalars()
    )

unexpected = existing_before - set(ALLOWED_REPLACEMENT_TABLES)
assert not unexpected, f"Unexpected tables in the project schema: {sorted(unexpected)}"
sorted(existing_before)
"""
    ),
    code(
        """
geometry_coverage = rebuild_energy_core_warehouse(engine, tables, SQL_PATH)

assert geometry_coverage["final_integrated"] == (4_913, 4_913)
geometry_coverage
"""
    ),
    markdown(
        """
## 5. Verify PostgreSQL/PostGIS and the dashboard metadata contract

`facility_metadata_mv` was missing from the historical reference. Its definition is
reconstructed from the dashboard lookup fields: Power Station metadata has
priority, followed by the latest unique NGER facility for a normalized
name/state key.
"""
    ),
    code(
        """
database_summary = energy_core_table_summary(engine)
final_database = database_summary.set_index("table_name").loc["final_integrated"]
assert int(final_database["row_count"]) == 4_913
assert int(final_database["column_count"]) == 155
assert int(final_database["geometry_count"]) == 4_913

database_summary
"""
    ),
    code(
        """
with engine.connect() as connection:
    metadata_columns = connection.execute(
        text(
            "SELECT attribute.attname "
            "FROM pg_attribute AS attribute "
            "JOIN pg_class AS relation ON relation.oid = attribute.attrelid "
            "JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace "
            "WHERE namespace.nspname = 'energy_core' "
            "AND relation.relname = 'facility_metadata_mv' "
            "AND attribute.attnum > 0 AND NOT attribute.attisdropped "
            "ORDER BY attribute.attnum"
        )
    ).scalars().all()
    metadata_rows = connection.execute(
        text("SELECT COUNT(*) FROM energy_core.facility_metadata_mv")
    ).scalar_one()

assert metadata_columns == [
    "station_name", "state", "lat", "lon", "fuel_source", "capacity_mw"
]
{"columns": metadata_columns, "rows": metadata_rows}
"""
    ),
    code(
        """
nearest_to_sydney = nearest_facility_distances(
    engine, longitude=151.2093, latitude=-33.8688, limit=5
)
assert nearest_to_sydney["dist_km"].notna().all()
assert (nearest_to_sydney["dist_km"] >= 0).all()
nearest_to_sydney
"""
    ),
    code(
        """
engine.dispose()
print("Spatial energy warehouse verified.")
"""
    ),
]

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
nbf.write(notebook, OUTPUT_PATH)
print(OUTPUT_PATH)
