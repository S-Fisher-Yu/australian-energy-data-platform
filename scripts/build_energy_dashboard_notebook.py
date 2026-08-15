"""Build the interactive energy dashboard notebook."""

import hashlib
from pathlib import Path

import nbformat as nbf


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = (
    PROJECT_ROOT
    / "notebooks"
    / "streaming"
    / "05_interactive_energy_dashboard.ipynb"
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
# MQTT subscription and interactive energy map

This notebook presents the interactive energy dashboard: a live facility map
with marker clustering, Power/Emissions switching, region and fuel filters,
connection status, latest regional market values, summary counts, popups, and a
Stop Subscription action.

The database lookup deliberately remains shallow. It reads the six-column
`energy_core.facility_metadata_mv`, normalizes station names with lowercase and
strip only, and sets a match flag. MQTT records are not enriched with database
fields because the historical baseline did not perform that enrichment.
"""
    ),
    code(
        """
import os
from pathlib import Path

from IPython.display import display

from australian_energy.batch.database import connect_project_database
from australian_energy.streaming.dashboard import (
    DashboardState,
    build_dashboard,
    load_facility_metadata,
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

settings = Settings.from_env(PROJECT_ROOT / ".env")
RUN_LIVE_SUBSCRIBER = (
    os.getenv("ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER", "0") == "1"
)
configuration = {
    "database": settings.postgres_db,
    "schema": "energy_core",
    "metadata_view": "facility_metadata_mv",
    "broker": settings.mqtt_broker,
    "port": settings.mqtt_port,
    "topic": settings.mqtt_topic,
    "live_subscription_enabled": RUN_LIVE_SUBSCRIBER,
}
configuration
"""
    ),
    markdown(
        """
## 1. Read the facility metadata contract

This is a read-only query against the dedicated local project database. The
materialized view is used only to build the historical normalized-name set; its
state, coordinates, fuel, and capacity values are not copied into MQTT records.
"""
    ),
    code(
        """
engine = connect_project_database(settings)
metadata = load_facility_metadata(engine)
metadata_station_names = set(metadata["station_name_norm"].dropna())

assert metadata.shape == (874, 7)
assert metadata_station_names
{
    "metadata_rows": len(metadata),
    "metadata_columns": len(metadata.columns) - 1,
    "normalized_station_names": len(metadata_station_names),
}
"""
    ),
    markdown(
        """
## 2. Build the map and controls

The default view is useful before any message arrives: it shows the Australian
map, explicit waiting state, metric control, filters, and stop action. Incoming
public MQTT JSON is validated before it can update widget state. Popup text is
HTML-escaped, while the original map fields and metrics remain unchanged.
"""
    ),
    code(
        """
state = DashboardState(database_station_names=metadata_station_names)
dashboard = build_dashboard(
    state,
    {
        "broker": settings.mqtt_broker,
        "port": settings.mqtt_port,
        "keepalive": 60,
        "topic": settings.mqtt_topic,
    },
)
dashboard.database_engine = engine
display(dashboard.widget)
"""
    ),
    markdown(
        """
## 3. Explicit live subscription

Normal Run All is network-inert. To subscribe, launch the notebook with
`ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER=1`. The client waits for both the broker
connection response and topic subscription response before reporting success.
The five-second render throttle, latest-record replacement, market summary, and
filter options match the historical behavior.
"""
    ),
    code(
        """
if RUN_LIVE_SUBSCRIBER:
    dashboard.start_subscription()
    print("MQTT dashboard subscriber connected and subscribed.")
else:
    print(
        "Live subscription disabled; set "
        "ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER=1 for an intentional live run."
    )
"""
    ),
    markdown(
        """
## 4. Stop action and resource cleanup

The red button calls the same function below. It disconnects MQTT, stops the
network loop, disposes the database engine, and deliberately leaves the current
markers visible for inspection.
"""
    ),
    code(
        """
def stop_dashboard():
    dashboard.stop_subscription()
    print("MQTT and database resources closed; current map retained.")


print("Use the Stop Subscription button or call stop_dashboard() when finished.")
"""
    ),
    markdown(
        """
## Baseline caveats

- The historical public broker uses unauthenticated plaintext MQTT on port 1883.
- QoS 0 does not prove end-to-end subscriber delivery.
- Name matching is lowercase/strip equality only and does not enrich payloads.
- Fuel filtering preserves the historical substring test.
- The map uses public OpenStreetMap tiles and therefore needs network access for
  the basemap even when MQTT is disabled.
"""
    ),
]

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
nbf.write(notebook, OUTPUT_PATH)
print(OUTPUT_PATH)
