"""Build the OpenElectricity and MQTT streaming notebook."""

import hashlib
from pathlib import Path

import nbformat as nbf


PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_PATH = (
    PROJECT_ROOT
    / "notebooks"
    / "streaming"
    / "04_openelectricity_stream.ipynb"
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
# OpenElectricity acquisition and MQTT publisher

This notebook reconstructs the submitted May 2026 OpenElectricity pipeline and
its 13-column publishing contract. The API key is read only from the
project-local `.env`, sent only in the Authorization header, and never printed,
stored in a URL, or written to a cache.

The strict historical request is `[2026-05-01, 2026-05-08)` at five-minute
resolution. OpenElectricity documents an eight-day maximum for five-minute
queries and at most 30 facility codes per request; the submitted conservative
batch size of 29 is preserved.
"""
    ),
    code(
        """
import json
import os
from pathlib import Path
import threading
import uuid

import pandas as pd
import paho.mqtt.client as mqtt

from australian_energy.streaming.openelectricity_pipeline import (
    DATE_END,
    DATE_START,
    INTERVAL,
    OpenElectricityClient,
    flatten_facility_records,
    integrate_facility_timeseries,
    materialize_publishing_frame,
    validate_publishing_frame,
)
from australian_energy.streaming.mqtt_publisher import (
    mqtt_reason_code_value,
    publish_round,
    run_continuous_replay,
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

RAW_DIR = PROJECT_ROOT / "data" / "raw" / "streaming"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed" / "streaming"
FIXTURE_DIR = PROJECT_ROOT / "tests" / "fixtures"
settings = Settings.from_env(PROJECT_ROOT / ".env")

RUN_HISTORICAL_RETRIEVAL = (
    os.getenv("ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL", "0") == "1"
)
configuration = {
    "window": f"[{DATE_START}, {DATE_END})",
    "interval": INTERVAL,
    "api_key_configured": bool(settings.openelectricity_api_key),
    "historical_retrieval_enabled": RUN_HISTORICAL_RETRIEVAL,
}
configuration
"""
    ),
    markdown(
        """
## 1. Bounded acquisition or fixture mode

Successful live responses are cached under the ignored `data/raw/streaming`
directory before transformation. Historical retrieval is an explicit opt-in;
normal notebook execution uses sanitized synthetic fixtures to exercise the
identical parser and transformation path without making network requests.
"""
    ),
    code(
        """
if RUN_HISTORICAL_RETRIEVAL:
    if not settings.openelectricity_api_key:
        raise RuntimeError(
            "Configure OPENELECTRICITY_API_KEY in the project-local .env; "
            "never paste it into the notebook or chat."
        )
    client = OpenElectricityClient(
        api_key=settings.openelectricity_api_key,
        cache_dir=RAW_DIR,
    )
    facilities_payload = client.fetch_facilities()
    facility_units = flatten_facility_records(facilities_payload)
    operating_codes = (
        facility_units.loc[
            (facility_units["network_id"] == "NEM")
            & (facility_units["status_id"] == "operating"),
            "facility_code",
        ]
        .dropna()
        .drop_duplicates()
        .tolist()
    )
    facility_timeseries_payload = client.fetch_facility_timeseries(operating_codes)
    market_payload = client.fetch_market_timeseries()
    data_mode = "live historical API/cache"
else:
    def load_fixture(name):
        return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))

    facilities_payload = load_fixture("openelectricity_facilities.json")
    facility_timeseries_payload = load_fixture(
        "openelectricity_facility_timeseries.json"
    )
    market_payload = load_fixture("openelectricity_market.json")
    facility_units = flatten_facility_records(facilities_payload)
    data_mode = "sanitized synthetic fixtures"

{"data_mode": data_mode, "facility_unit_rows": len(facility_units)}
"""
    ),
    markdown(
        """
## 2. Deterministic facility and market integration

The submitted transformation pivots unit-level power and emissions, joins unit
metadata, sums units to the facility-time grain, concatenates unique unit and
fueltech identifiers, and then left-joins regional market price and demand.
"""
    ),
    code(
        """
integrated = integrate_facility_timeseries(
    facility_units,
    facility_timeseries_payload,
    market_payload,
)

pd.DataFrame(
    {
        "rows": [len(facility_units), len(integrated)],
        "columns": [len(facility_units.columns), len(integrated.columns)],
    },
    index=["facility-unit metadata", "facility-time + market"],
)
"""
    ),
    markdown(
        """
## 3. Submitted 13-column publishing contract

Rows without map metadata or required dynamic/market values are removed,
missing registered capacity is filled with zero, duplicate timestamp/facility
pairs keep the last record, and the result is sorted by timestamp then facility
code. The validator prohibits silent schema drift, remaining missing values,
duplicates, out-of-window timestamps, and ordering drift.
"""
    ),
    code(
        """
publishing_frame = materialize_publishing_frame(integrated)
validate_publishing_frame(publishing_frame)

assert publishing_frame.shape[1] == 13
if data_mode == "sanitized synthetic fixtures":
    assert publishing_frame.shape == (4, 13)
    assert publishing_frame["facility_code"].nunique() == 2

publishing_frame
"""
    ),
    code(
        """
if data_mode == "live historical API/cache":
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    output_path = PROCESSED_DIR / "cleaned_data.csv"
    publishing_frame.to_csv(output_path, index=False)
    print(f"Historical publishing frame saved: {output_path}")
else:
    print(
        "Fixture validation passed; cleaned_data.csv was not written because "
        "this is not the historical API result."
    )
"""
    ),
    markdown(
        """
## 4. Submitted and current historical checkpoints

The submitted executed notebook reported 353 facilities, 710,406 rows, 13
columns, five NEM regions, and timestamps from 2026-05-01 00:00 through
2026-05-07 23:55 at UTC+10. The bounded 2026-08-08 rerun produced 340
facilities and 684,884 rows for the same time window and regions. The
reconstruction log attributes the difference to source-register revision: the
submitted logic selects historical records using each run date's *current*
operating-facility roster. The current values are disclosed rather than patched
to force the historical row count.
"""
    ),
    markdown(
        """
## 5. MQTT baseline configuration and ordered publisher input

The submitted public HiveMQ endpoint, base topic, 0.1-second inter-message
delay, and 60-second replay delay are preserved. At the current 684,884 rows,
the configured delay alone makes one full round approximately 19.0 hours; no
full round is claimed here.

Network publishing is disabled by default. A smoke run requires
`ENERGY_PLATFORM_RUN_MQTT_SMOKE=1` and publishes exactly three records to a unique
topic suffix. Continuous full replay requires the separate, explicit
`ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1` opt-in plus finite message and round
limits. All external actions remain disabled until their documented switches are
set explicitly.
"""
    ),
    code(
        """
MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
MQTT_KEEPALIVE = 60
MQTT_TOPIC = os.getenv(
    "MQTT_TOPIC", "australian-energy/facility"
).strip()
PUBLISH_DELAY_SECONDS = 0.1
REPLAY_DELAY_SECONDS = 60

RUN_BOUNDED_MQTT_SMOKE = (
    os.getenv("ENERGY_PLATFORM_RUN_MQTT_SMOKE", "0") == "1"
)
MQTT_SMOKE_TOPIC_OVERRIDE = os.getenv(
    "ENERGY_PLATFORM_MQTT_SMOKE_TOPIC", ""
).strip()
RUN_CONTINUOUS_REPLAY = (
    os.getenv("ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY", "0") == "1"
)
REPLAY_MAX_MESSAGES_TEXT = os.getenv(
    "ENERGY_PLATFORM_REPLAY_MAX_MESSAGES", ""
).strip()
REPLAY_MAX_ROUNDS_TEXT = os.getenv(
    "ENERGY_PLATFORM_REPLAY_MAX_ROUNDS", ""
).strip()
REPLAY_MAX_MESSAGES = int(REPLAY_MAX_MESSAGES_TEXT) if REPLAY_MAX_MESSAGES_TEXT else None
REPLAY_MAX_ROUNDS = int(REPLAY_MAX_ROUNDS_TEXT) if REPLAY_MAX_ROUNDS_TEXT else None
if RUN_BOUNDED_MQTT_SMOKE and RUN_CONTINUOUS_REPLAY:
    raise RuntimeError("Choose either the bounded smoke or continuous replay")
if RUN_CONTINUOUS_REPLAY and (
    REPLAY_MAX_MESSAGES is None or REPLAY_MAX_ROUNDS is None
):
    raise RuntimeError(
        "Continuous replay requires finite message and round limits"
    )
if REPLAY_MAX_MESSAGES is not None and REPLAY_MAX_MESSAGES <= 0:
    raise RuntimeError("Replay message limit must be positive")
if REPLAY_MAX_ROUNDS is not None and REPLAY_MAX_ROUNDS <= 0:
    raise RuntimeError("Replay round limit must be positive")
if MQTT_SMOKE_TOPIC_OVERRIDE and (
    not MQTT_SMOKE_TOPIC_OVERRIDE.startswith(f"{MQTT_TOPIC}/smoke/")
    or "+" in MQTT_SMOKE_TOPIC_OVERRIDE
    or "#" in MQTT_SMOKE_TOPIC_OVERRIDE
):
    raise RuntimeError("MQTT smoke topic override must use the base /smoke/ namespace")

historical_csv = PROCESSED_DIR / "cleaned_data.csv"
if historical_csv.is_file():
    publisher_frame = pd.read_csv(historical_csv)
    publisher_source = "verified local historical CSV"
else:
    publisher_frame = publishing_frame.copy()
    publisher_source = data_mode

publisher_frame["timestamp"] = pd.to_datetime(
    publisher_frame["timestamp"], errors="coerce"
)
publisher_frame = publisher_frame.sort_values(
    ["timestamp", "facility_code"]
).reset_index(drop=True)
validate_publishing_frame(publisher_frame)

publisher_configuration = {
    "broker": MQTT_BROKER,
    "port": MQTT_PORT,
    "base_topic": MQTT_TOPIC,
    "publisher_source": publisher_source,
    "publishing_rows": len(publisher_frame),
    "publish_delay_seconds": PUBLISH_DELAY_SECONDS,
    "replay_delay_seconds": REPLAY_DELAY_SECONDS,
    "minimum_round_hours": round(
        len(publisher_frame) * PUBLISH_DELAY_SECONDS / 3600, 2
    ),
    "bounded_smoke_enabled": RUN_BOUNDED_MQTT_SMOKE,
    "continuous_replay_enabled": RUN_CONTINUOUS_REPLAY,
    "replay_max_messages": REPLAY_MAX_MESSAGES,
    "replay_max_rounds": REPLAY_MAX_ROUNDS,
}
publisher_configuration
"""
    ),
    markdown(
        """
## 6. Explicit MQTT connection lifecycle

The broker uses the submitted plaintext MQTT port 1883. Only public energy
records are published; no API key or database credential enters the payload,
state file, log, topic, or client configuration. This plaintext transport is a
baseline limitation recorded for later review.
"""
    ),
    code(
        """
def connect_mqtt_client(*, timeout_seconds=10):
    connected = threading.Event()
    outcome = {"reason_code": None}

    def on_connect(client, userdata, flags, reason_code, properties):
        outcome["reason_code"] = mqtt_reason_code_value(reason_code)
        connected.set()

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"australian-energy-{uuid.uuid4().hex[:12]}",
    )
    client.on_connect = on_connect
    connect_result = client.connect(MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE)
    if connect_result != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError(f"MQTT connect returned code {connect_result}")
    client.loop_start()
    if not connected.wait(timeout_seconds):
        client.disconnect()
        client.loop_stop()
        raise TimeoutError("MQTT broker connection acknowledgement timed out")
    if outcome["reason_code"] != 0:
        client.disconnect()
        client.loop_stop()
        raise ConnectionError(
            f"MQTT broker rejected the connection: {outcome['reason_code']}"
        )
    return client


def disconnect_mqtt_client(client):
    try:
        client.disconnect()
    finally:
        client.loop_stop()


print("MQTT connection helpers ready; no connection was opened by this cell.")
"""
    ),
    markdown(
        """
## 7. Bounded live-broker smoke

When explicitly enabled, this cell connects to HiveMQ, publishes the first
three event-time-ordered records at the baseline 0.1-second delay to a unique
run-specific suffix, waits for each publish acknowledgement, and disconnects.
Runtime state and the three-row audit log are stored under ignored `logs/`.
"""
    ),
    code(
        """
smoke_summary = None
if RUN_BOUNDED_MQTT_SMOKE:
    smoke_topic = MQTT_SMOKE_TOPIC_OVERRIDE or (
        f"{MQTT_TOPIC}/smoke/{uuid.uuid4().hex[:12]}"
    )
    smoke_client = connect_mqtt_client()
    try:
        smoke_summary = publish_round(
            smoke_client,
            publisher_frame,
            smoke_topic,
            PUBLISH_DELAY_SECONDS,
            max_messages=3,
            state_path=PROJECT_ROOT / "logs" / "publisher_smoke_state.json",
            log_path=PROJECT_ROOT / "logs" / "publisher_smoke_log.csv",
        )
    finally:
        disconnect_mqtt_client(smoke_client)
    assert smoke_summary.published == 3
    assert smoke_summary.failed == 0
    print(
        "Bounded MQTT smoke acknowledged:",
        {
            "attempted": smoke_summary.attempted,
            "published": smoke_summary.published,
            "failed": smoke_summary.failed,
            "topic": smoke_summary.topic,
        },
    )
else:
    print("Bounded MQTT smoke disabled; set ENERGY_PLATFORM_RUN_MQTT_SMOKE=1 to run.")
"""
    ),
    markdown(
        """
## 8. Explicit continuous replay entry point

This final cell preserves replay support while requiring finite message and
round limits. It is inert unless `RUN_CONTINUOUS_REPLAY` is true.
"""
    ),
    code(
        """
if RUN_CONTINUOUS_REPLAY:
    replay_client = connect_mqtt_client()
    try:
        run_continuous_replay(
            replay_client,
            publisher_frame,
            MQTT_TOPIC,
            enabled=RUN_CONTINUOUS_REPLAY,
            publish_delay_seconds=PUBLISH_DELAY_SECONDS,
            replay_delay_seconds=REPLAY_DELAY_SECONDS,
            max_messages=REPLAY_MAX_MESSAGES,
            max_rounds=REPLAY_MAX_ROUNDS,
            state_path=PROJECT_ROOT / "logs" / "publisher_state.json",
            log_path=PROJECT_ROOT / "logs" / "published_messages_log.csv",
        )
    except KeyboardInterrupt:
        print("Continuous MQTT replay stopped by user.")
    finally:
        disconnect_mqtt_client(replay_client)
else:
    print(
        "Continuous replay disabled; set "
        "ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY=1 with finite limits."
    )
"""
    ),
]

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
nbf.write(notebook, OUTPUT_PATH)
print(OUTPUT_PATH)
