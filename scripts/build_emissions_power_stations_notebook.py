"""Build the public emissions and power station notebook."""

import hashlib
from pathlib import Path

import nbformat as nbf


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = (
    PROJECT_ROOT
    / "notebooks"
    / "batch"
    / "02_emissions_and_power_stations.ipynb"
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
# NGER emissions and power station pipeline

This notebook reconstructs the historical acquisition, cleaning, augmentation,
validation, and exploratory analysis path for the Clean Energy Regulator (CER)
NGER and Power Station sources.

The original raw geocoding caches are absent. The strict baseline therefore
uses the two authoritative historical augmented snapshots copied into the
ignored local data directory. It does **not** re-query a geocoding service,
does not require a geocoding API key, and never embeds credentials. Official
download and cleaning logic remains available in
`australian_energy.batch.facility_pipeline` for auditable reruns.
"""
    ),
    code(
        """
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

from australian_energy.batch.facility_pipeline import (
    NGER_SOURCES,
    POWER_STATION_SOURCE,
    load_baseline_augmented_data,
)

PROJECT_ROOT = next(
    (
        candidate
        for candidate in (Path.cwd(), *Path.cwd().parents)
        if (candidate / "pyproject.toml").is_file()
    ),
    None,
)
if PROJECT_ROOT is None:
    raise RuntimeError("Run this notebook with the project root as the working directory")

DATA_DIR = PROJECT_ROOT / "data" / "processed" / "batch"
FIGURE_PATH = DATA_DIR / "nger_power_station_baseline.png"
"""
    ),
    markdown(
        """
## 1. Official acquisition routes

The dated baseline covers ten NGER reporting years from 2014–15 through
2023–24 plus the CER Power Station register. The public module discovers the
preferred XLSX link from each official CER page with bounded network timeouts.
This cell documents the routes without downloading files during the baseline
notebook run.
"""
    ),
    code(
        """
source_routes = pd.DataFrame(
    [
        {
            "dataset": f"NGER {source.reporting_year}",
            "official_page": source.page_url,
        }
        for source in NGER_SOURCES
    ]
    + [
        {
            "dataset": "Power stations and projects by status",
            "official_page": POWER_STATION_SOURCE.page_url,
        }
    ]
)

assert len(source_routes) == 11
source_routes
"""
    ),
    markdown(
        """
## 2. Historical cleaning and augmentation contract

The reconstructed cleaning module preserves the historical behavior:

- coalesce annual column-name variants into a stable schema;
- normalize pseudo-missing values, numeric types, states, and whitespace;
- derive missing emissions intensity as total emissions divided by MWh;
- remove `Corporate Total` and incomplete generation records;
- clean and deduplicate the approved Power Station sheet; and
- attach coordinates only from a complete, persistent cache.

Because the original cache itself is missing, the final augmented CSVs are the
strongest available baseline evidence. They are private local inputs and remain
excluded from Git.
"""
    ),
    code(
        """
nger, power_stations = load_baseline_augmented_data(DATA_DIR)

expected_shapes = {
    "NGER_FINAL": (4_877, 16),
    "PS_FINAL": (36, 8),
}
actual_shapes = {
    "NGER_FINAL": nger.shape,
    "PS_FINAL": power_stations.shape,
}
assert actual_shapes == expected_shapes

pd.DataFrame(
    {
        "rows": [nger.shape[0], power_stations.shape[0]],
        "columns": [nger.shape[1], power_stations.shape[1]],
        "duplicate_rows": [nger.duplicated().sum(), power_stations.duplicated().sum()],
        "missing_coordinates": [
            nger[["lat", "lon"]].isna().any(axis=1).sum(),
            power_stations[["lat", "lon"]].isna().any(axis=1).sum(),
        ],
    },
    index=["NGER", "Power Station"],
)
"""
    ),
    markdown(
        """
## 3. Baseline validation checkpoints

These yearly counts are copied from the historical executed output and asserted
against the local snapshot. State coverage is also made explicit so schema or
content drift fails visibly.
"""
    ),
    code(
        """
expected_year_counts = {
    "2014-2015": 346,
    "2015-2016": 401,
    "2016-2017": 405,
    "2017-2018": 425,
    "2018-2019": 492,
    "2019-2020": 513,
    "2020-2021": 537,
    "2021-2022": 561,
    "2022-2023": 573,
    "2023-2024": 624,
}

year_counts = nger["reporting_year"].value_counts().sort_index()
assert year_counts.to_dict() == expected_year_counts
assert sorted(nger["state"].dropna().unique().tolist()) == [
    "ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA"
]
assert sorted(power_stations["state"].dropna().unique().tolist()) == [
    "ACT", "NSW", "QLD", "SA", "TAS", "VIC", "WA"
]

year_counts.rename("rows").to_frame()
"""
    ),
    code(
        """
missingness = pd.DataFrame(
    {
        "NGER missing": nger.isna().sum(),
        "NGER missing %": (nger.isna().mean() * 100).round(2),
    }
)
missingness[missingness["NGER missing"] > 0]
"""
    ),
    markdown(
        """
## 4. Bounded exploratory analysis

The historical notebook used interactive bubble maps. For a stable portfolio
artifact, the same augmented coordinates and size measures are rendered as a
portable coordinate scatter: total emissions for the latest NGER year and
installed capacity for the Power Station snapshot. This changes presentation,
not the baseline data or measures.
"""
    ),
    code(
        """
latest_year = nger["reporting_year"].max()
latest = nger.loc[nger["reporting_year"] == latest_year].copy()

nger_sizes = (
    latest["total_emissions_tco2e"].clip(lower=0)
    / latest["total_emissions_tco2e"].clip(lower=0).max()
    * 700
    + 8
)
station_sizes = (
    power_stations["capacity_mw"].clip(lower=0)
    / power_stations["capacity_mw"].clip(lower=0).max()
    * 700
    + 12
)

figure, axes = plt.subplots(1, 2, figsize=(14, 6), constrained_layout=True)

axes[0].scatter(
    latest["lon"],
    latest["lat"],
    s=nger_sizes,
    alpha=0.42,
    color="#c2410c",
    edgecolor="white",
    linewidth=0.35,
)
axes[0].set_title(f"NGER total emissions — {latest_year}")
axes[0].set_xlabel("Longitude")
axes[0].set_ylabel("Latitude")

axes[1].scatter(
    power_stations["lon"],
    power_stations["lat"],
    s=station_sizes,
    alpha=0.55,
    color="#0f766e",
    edgecolor="white",
    linewidth=0.5,
)
axes[1].set_title("Approved Power Station installed capacity")
axes[1].set_xlabel("Longitude")
axes[1].set_ylabel("Latitude")

for axis in axes:
    axis.set_xlim(112, 154)
    axis.set_ylim(-44, -10)
    axis.grid(alpha=0.2)
    axis.set_facecolor("#f8fafc")

figure.suptitle("Australian energy facilities — historical augmented baseline", fontsize=14)
figure.savefig(FIGURE_PATH, dpi=160, bbox_inches="tight")
plt.show()
"""
    ),
    code(
        """
summary = pd.DataFrame(
    {
        "metric": [
            "NGER reporting years",
            "NGER facilities/records",
            "Latest-year total emissions (tCO2-e)",
            "Power Station records",
            "Power Station capacity (MW)",
        ],
        "value": [
            nger["reporting_year"].nunique(),
            len(nger),
            round(latest["total_emissions_tco2e"].sum(), 2),
            len(power_stations),
            round(power_stations["capacity_mw"].sum(), 2),
        ],
    }
)
summary
"""
    ),
    markdown(
        """
## Reproduction boundary

This notebook confirms the historical augmented results and exposes their data
contracts. A fresh end-to-end geocoding run is intentionally outside the strict
baseline because the original query cache is unavailable and re-querying would
introduce cost, rate-limit, result-drift, and credential risks. That choice and
other questionable historical operations are tracked in
`docs/reconstruction_log.md` for the later review phase.
"""
    ),
]

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
nbf.write(notebook, OUTPUT_PATH)
print(OUTPUT_PATH)
