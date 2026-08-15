"""State and UI contracts for the MQTT energy dashboard."""

from __future__ import annotations

from collections.abc import Mapping, Set
from dataclasses import dataclass, field
import html
import json
import math
import threading
import time
from typing import Any

from ipyleaflet import (
    LayersControl,
    Map,
    Marker,
    MarkerCluster,
    basemaps,
)
import ipywidgets as widgets
import pandas as pd
import paho.mqtt.client as mqtt
from sqlalchemy import Engine

from australian_energy.batch.database import verify_project_connection
from australian_energy.streaming.mqtt_publisher import mqtt_reason_code_value
from australian_energy.quality import DataContractError, require_columns


RENDER_INTERVAL_SECONDS = 5
METADATA_COLUMNS = (
    "station_name",
    "state",
    "lat",
    "lon",
    "fuel_source",
    "capacity_mw",
)
REQUIRED_PAYLOAD_FIELDS = (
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
)
NUMERIC_PAYLOAD_FIELDS = (
    "latitude",
    "longitude",
    "power_mw",
    "emissions_t",
    "market_price",
    "market_demand",
    "total_capacity_registered",
)


def normalize_station_name(value: Any) -> str:
    """Reproduce the historical lowercase-and-strip station-name key."""

    return str(value).lower().strip()


def load_facility_metadata(engine: Engine) -> pd.DataFrame:
    """Load the six-column facility metadata view contract."""

    verify_project_connection(engine)
    query = (
        "SELECT station_name, state, lat, lon, fuel_source, capacity_mw "
        "FROM energy_core.facility_metadata_mv"
    )
    metadata = pd.read_sql_query(query, engine)
    require_columns(metadata, METADATA_COLUMNS, "facility metadata view")
    result = metadata.loc[:, METADATA_COLUMNS].copy()
    result["station_name_norm"] = result["station_name"].map(
        normalize_station_name
    )
    return result


def _required_text(payload: Mapping[str, Any], field_name: str) -> str:
    if field_name not in payload:
        raise DataContractError(f"MQTT payload is missing required field: {field_name}")
    value = payload[field_name]
    if value is None or not str(value).strip():
        raise DataContractError(f"MQTT payload field {field_name} cannot be empty")
    return str(value).strip()


def _finite_float(payload: Mapping[str, Any], field_name: str) -> float:
    if field_name not in payload:
        raise DataContractError(f"MQTT payload is missing required field: {field_name}")
    try:
        value = float(payload[field_name])
    except (TypeError, ValueError) as error:
        raise DataContractError(
            f"MQTT payload field {field_name} must be numeric"
        ) from error
    if not math.isfinite(value):
        raise DataContractError(
            f"MQTT payload field {field_name} must be finite"
        )
    return value


def normalize_payload(
    payload: Mapping[str, Any],
    database_station_names: Set[str] | None = None,
) -> dict[str, str | float | bool]:
    """Validate and standardize one untrusted public MQTT payload."""

    if not isinstance(payload, Mapping):
        raise DataContractError("MQTT payload must be a JSON object")
    missing = [field for field in REQUIRED_PAYLOAD_FIELDS if field not in payload]
    if missing:
        raise DataContractError(f"MQTT payload is missing required fields: {missing}")

    timestamp = _required_text(payload, "timestamp")
    if pd.isna(pd.to_datetime(timestamp, errors="coerce")):
        raise DataContractError("MQTT payload field timestamp must be a valid date")

    numeric = {
        field_name: _finite_float(payload, field_name)
        for field_name in NUMERIC_PAYLOAD_FIELDS
    }
    if not -90 <= numeric["latitude"] <= 90:
        raise DataContractError("MQTT payload field latitude is outside bounds")
    if not -180 <= numeric["longitude"] <= 180:
        raise DataContractError("MQTT payload field longitude is outside bounds")

    facility_name = _required_text(payload, "facility_name")
    database_names = database_station_names or frozenset()
    display_power = payload.get("display_power_mw", numeric["power_mw"])
    if display_power is None:
        display_power = numeric["power_mw"]
    display_power_value = _finite_float(
        {"display_power_mw": display_power}, "display_power_mw"
    )

    return {
        "timestamp": timestamp,
        "facility_code": _required_text(payload, "facility_code"),
        "facility_name": facility_name,
        "network_region": _required_text(payload, "network_region"),
        "latitude": numeric["latitude"],
        "longitude": numeric["longitude"],
        "power_mw": numeric["power_mw"],
        "display_power_mw": display_power_value,
        "emissions_t": numeric["emissions_t"],
        "market_price": numeric["market_price"],
        "market_demand": numeric["market_demand"],
        "unit_codes": _required_text(payload, "unit_codes"),
        "fueltech_ids": _required_text(payload, "fueltech_ids"),
        "total_capacity_registered": numeric["total_capacity_registered"],
        "_matched_in_database": (
            normalize_station_name(facility_name) in database_names
        ),
    }


def record_is_visible(
    record: Mapping[str, Any], region: str, fuel: str
) -> bool:
    """Apply the historical region equality and fuel substring filters."""

    if region != "ALL" and record["network_region"] != region:
        return False
    if fuel != "ALL" and fuel not in str(record["fueltech_ids"]):
        return False
    return True


@dataclass
class DashboardState:
    """Mutable subscriber state kept separate from Jupyter widgets."""

    database_station_names: set[str] = field(default_factory=set)
    render_interval_seconds: float = RENDER_INTERVAL_SECONDS
    latest_records: dict[str, dict[str, Any]] = field(default_factory=dict)
    markers: dict[str, Any] = field(default_factory=dict)
    known_regions: set[str] = field(default_factory=set)
    known_fuels: set[str] = field(default_factory=set)
    latest_market_by_region: dict[str, dict[str, float]] = field(
        default_factory=dict
    )
    last_render_time: float | None = None
    message_count: int = 0
    matched_count: int = 0
    subscriber_running: bool = True

    def ingest(self, payload: Mapping[str, Any], *, now: float | None = None) -> bool:
        """Update latest-record state and report whether a render is due."""

        record = normalize_payload(payload, self.database_station_names)
        facility_code = str(record["facility_code"])
        self.latest_records[facility_code] = record
        region = str(record["network_region"])
        self.known_regions.add(region)
        self.known_fuels.update(
            fuel.strip()
            for fuel in str(record["fueltech_ids"]).split(",")
            if fuel.strip()
        )
        self.latest_market_by_region[region] = {
            "market_price": float(record["market_price"]),
            "market_demand": float(record["market_demand"]),
        }
        self.message_count += 1
        if bool(record["_matched_in_database"]):
            self.matched_count += 1

        current_time = time.time() if now is None else now
        render_due = (
            self.last_render_time is None
            or current_time - self.last_render_time >= self.render_interval_seconds
        )
        if render_due:
            self.last_render_time = current_time
        return render_due

    def visible_records(self, region: str = "ALL", fuel: str = "ALL") -> list[dict]:
        """Return current facility records allowed by both filters."""

        return [
            record
            for record in self.latest_records.values()
            if record_is_visible(record, region, fuel)
        ]


@dataclass(frozen=True)
class MqttDashboardConfig:
    broker: str
    port: int
    topic: str
    keepalive: int = 60

    @classmethod
    def from_mapping(cls, values: Mapping[str, Any]) -> "MqttDashboardConfig":
        broker = str(values.get("broker", "")).strip()
        topic = str(values.get("topic", "")).strip()
        try:
            port = int(values.get("port", 1883))
            keepalive = int(values.get("keepalive", 60))
        except (TypeError, ValueError) as error:
            raise ValueError("MQTT port and keepalive must be integers") from error
        if not broker:
            raise ValueError("MQTT broker cannot be empty")
        if not topic or "+" in topic or "#" in topic:
            raise ValueError("Dashboard requires one concrete MQTT topic")
        if not 1 <= port <= 65535:
            raise ValueError("MQTT port must be between 1 and 65535")
        if not 1 <= keepalive <= 3600:
            raise ValueError("MQTT keepalive must be between 1 and 3600 seconds")
        return cls(broker=broker, port=port, topic=topic, keepalive=keepalive)


class DashboardRuntime:
    """Jupyter widget surface plus an explicit MQTT connection lifecycle."""

    def __init__(
        self, state: DashboardState, mqtt_config: MqttDashboardConfig
    ) -> None:
        self.state = state
        self.mqtt_config = mqtt_config
        self.client: Any | None = None
        self.database_engine: Any | None = None
        self._connected = threading.Event()
        self._subscribed = threading.Event()
        self._connection_reason: int | None = None
        self._subscription_reason_codes: tuple[int, ...] = ()
        self._refresh_timer: threading.Timer | None = None
        self._refresh_timer_lock = threading.Lock()

        self.dashboard_map = Map(
            center=(-32.5, 145.0),
            zoom=5,
            basemap=basemaps.OpenStreetMap.Mapnik,
            layout=widgets.Layout(
                width="auto",
                min_width="36rem",
                height="40rem",
                flex="1 1 42rem",
            ),
        )
        self.dashboard_map.add(LayersControl(position="topright"))
        self.marker_cluster = MarkerCluster(markers=())
        self.dashboard_map.add(self.marker_cluster)

        self.metric_selector = widgets.ToggleButtons(
            options=(("Power", "power"), ("Emissions", "emissions")),
            value="power",
            description="Display:",
            tooltip="Switch map labels and popups between power and emissions",
        )
        self.region_selector = widgets.Dropdown(
            options=("ALL",), value="ALL", description="Region:"
        )
        self.fuel_selector = widgets.Dropdown(
            options=("ALL",), value="ALL", description="Fuel:"
        )
        self.stop_button = widgets.Button(
            description="Stop Subscription",
            button_style="danger",
            tooltip="Stop MQTT subscription and keep the current map",
            icon="stop",
        )
        self.status_box = widgets.HTML(
            value=(
                '<div role="status" aria-live="polite"><b>Status:</b> '
                "Waiting for MQTT messages...</div>"
            )
        )
        self.market_box = widgets.HTML(
            value='<div aria-live="polite"><b>Market:</b> Waiting for data...</div>'
        )
        self.summary_box = widgets.HTML(
            value='<div aria-live="polite"><b>Summary:</b> No data received yet.</div>'
        )
        self.controls = widgets.VBox(
            [
                self.metric_selector,
                self.region_selector,
                self.fuel_selector,
                self.stop_button,
                self.status_box,
                self.market_box,
                self.summary_box,
            ],
            layout=widgets.Layout(
                width="20rem",
                min_width="18rem",
                flex="0 1 20rem",
                padding="1rem",
            ),
        )
        self.widget = widgets.HBox(
            [self.dashboard_map, self.controls],
            layout=widgets.Layout(
                width="100%", flex_flow="row wrap", align_items="stretch"
            ),
        )

        self.metric_selector.observe(self._on_control_change, names="value")
        self.region_selector.observe(self._on_control_change, names="value")
        self.fuel_selector.observe(self._on_control_change, names="value")
        self.stop_button.on_click(self.stop_subscription)

    def _marker_title(self, record: Mapping[str, Any]) -> str:
        if self.metric_selector.value == "power":
            metric_text = f"{float(record['display_power_mw']):.2f} MW"
        else:
            metric_text = f"{float(record['emissions_t']):.2f} t CO2"
        return f"{record['facility_name']} | {metric_text}"

    def _popup_value(self, record: Mapping[str, Any]) -> str:
        safe = {
            key: html.escape(str(record[key]))
            for key in (
                "facility_name",
                "facility_code",
                "network_region",
                "fueltech_ids",
                "timestamp",
            )
        }
        if self.metric_selector.value == "power":
            main_label = "Power Output"
            main_metric = f"{float(record['display_power_mw']):.2f} MW"
        else:
            main_label = "CO2 Emissions"
            main_metric = f"{float(record['emissions_t']):.2f} t CO2"
        value = (
            '<section aria-label="Facility details">'
            f"<h4>{safe['facility_name']}</h4>"
            f"<b>Facility Code:</b> {safe['facility_code']}<br>"
            f"<b>Region:</b> {safe['network_region']}<br>"
            f"<b>Fuel Technology:</b> {safe['fueltech_ids']}<br>"
            f"<b>Timestamp:</b> {safe['timestamp']}<hr>"
            f"<b>{main_label}:</b> {main_metric}<br>"
            f"<b>Power:</b> {float(record['power_mw']):.2f} MW<br>"
            f"<b>CO2 Emissions:</b> {float(record['emissions_t']):.2f} t<br><hr>"
            f"<b>Market Price:</b> ${float(record['market_price']):.2f} / MWh<br>"
            f"<b>Market Demand:</b> {float(record['market_demand']):.2f} MW"
            "</section>"
        )
        return value

    def refresh_filter_options(self) -> None:
        current_region = self.region_selector.value
        current_fuel = self.fuel_selector.value
        region_options = ("ALL", *sorted(self.state.known_regions))
        fuel_options = ("ALL", *sorted(self.state.known_fuels))
        self.region_selector.options = region_options
        self.fuel_selector.options = fuel_options
        self.region_selector.value = (
            current_region if current_region in region_options else "ALL"
        )
        self.fuel_selector.value = (
            current_fuel if current_fuel in fuel_options else "ALL"
        )

    def refresh_map(self) -> None:
        visible_markers: list[Marker] = []
        for facility_code, record in self.state.latest_records.items():
            if not record_is_visible(
                record, self.region_selector.value, self.fuel_selector.value
            ):
                continue
            marker_title = self._marker_title(record)
            if facility_code not in self.state.markers:
                marker = Marker(
                    location=(record["latitude"], record["longitude"]),
                    title=marker_title,
                )
                marker.popup = widgets.HTML(value=self._popup_value(record))
                self.state.markers[facility_code] = marker
            else:
                marker = self.state.markers[facility_code]
                marker.location = (record["latitude"], record["longitude"])
                marker.title = marker_title
                marker.popup.value = self._popup_value(record)
            visible_markers.append(marker)
        self.marker_cluster.markers = tuple(visible_markers)

    def update_status_boxes(self) -> None:
        self.status_box.value = (
            '<div role="status" aria-live="polite"><b>Status:</b><br>'
            "Connected and receiving messages<br>"
            f"Messages received: {self.state.message_count}<br>"
            f"Facilities updated: {len(self.state.latest_records)}<br>"
            f"Database matches: {self.state.matched_count}</div>"
        )
        if self.state.latest_market_by_region:
            market_lines = [
                '<div aria-live="polite"><b>Latest Market Data:</b>'
            ]
            for region, market in sorted(
                self.state.latest_market_by_region.items()
            ):
                market_lines.append(
                    f"<br>{html.escape(region)}: "
                    f"${market['market_price']:.2f}/MWh, "
                    f"{market['market_demand']:.2f} MW"
                )
            market_lines.append("</div>")
            self.market_box.value = "".join(market_lines)
        self.summary_box.value = (
            '<div aria-live="polite"><b>Summary:</b><br>'
            f"Regions: {len(self.state.known_regions)}<br>"
            f"Fuel types: {len(self.state.known_fuels)}<br>"
            f"Active markers: {len(self.marker_cluster.markers)}</div>"
        )

    def _refresh_widgets(self) -> None:
        self.refresh_filter_options()
        self.refresh_map()
        self.update_status_boxes()

    def _cancel_deferred_refresh(self) -> None:
        with self._refresh_timer_lock:
            timer = self._refresh_timer
            self._refresh_timer = None
            if timer is not None and timer.is_alive():
                timer.cancel()

    def _run_deferred_refresh(self) -> None:
        with self._refresh_timer_lock:
            self._refresh_timer = None
        if not self.state.subscriber_running:
            return
        self.state.last_render_time = time.time()
        self._refresh_widgets()

    def _schedule_deferred_refresh(self, now: float | None) -> None:
        current_time = time.time() if now is None else now
        last_render_time = self.state.last_render_time or current_time
        delay = max(
            0.0,
            self.state.render_interval_seconds - (current_time - last_render_time),
        )
        with self._refresh_timer_lock:
            if self._refresh_timer is not None and self._refresh_timer.is_alive():
                return
            timer = threading.Timer(delay, self._run_deferred_refresh)
            timer.daemon = True
            self._refresh_timer = timer
            timer.start()

    def _on_control_change(self, change: Any) -> None:
        self.refresh_map()
        self.update_status_boxes()

    def process_payload(
        self, payload: Mapping[str, Any], *, now: float | None = None
    ) -> bool:
        if not self.state.subscriber_running:
            return False
        render_due = self.state.ingest(payload, now=now)
        if render_due:
            self._cancel_deferred_refresh()
            self._refresh_widgets()
        else:
            self._schedule_deferred_refresh(now)
        return render_due

    def _on_connect(
        self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any
    ) -> None:
        self._connection_reason = mqtt_reason_code_value(reason_code)
        if self._connection_reason == 0:
            client.subscribe(self.mqtt_config.topic)
            self.status_box.value = (
                '<div role="status" aria-live="polite"><b>Status:</b> '
                f"Connected. Subscribed to {html.escape(self.mqtt_config.topic)}</div>"
            )
        self._connected.set()

    def _on_subscribe(
        self,
        client: Any,
        userdata: Any,
        message_id: int,
        reason_codes: Any,
        properties: Any,
    ) -> None:
        self._subscription_reason_codes = tuple(
            mqtt_reason_code_value(reason_code) for reason_code in reason_codes
        )
        if self._subscription_reason_codes and all(
            reason_code < 128 for reason_code in self._subscription_reason_codes
        ):
            self.status_box.value = (
                '<div role="status" aria-live="polite"><b>Status:</b> '
                "Connected. Subscribed to "
                f"{html.escape(self.mqtt_config.topic)}</div>"
            )
        self._subscribed.set()

    def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
        if not self.state.subscriber_running:
            return
        try:
            payload = json.loads(message.payload.decode("utf-8"))
            self.process_payload(payload)
        except Exception as error:
            self.status_box.value = (
                '<div role="alert"><b>Status:</b> Error processing message: '
                f"{html.escape(str(error))}</div>"
            )

    def _on_disconnect(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        if self.state.subscriber_running:
            reason = mqtt_reason_code_value(reason_code)
            self.status_box.value = (
                '<div role="status" aria-live="polite"><b>Status:</b> '
                f"Disconnected. Reason code: {reason}</div>"
            )

    def start_subscription(self, *, timeout_seconds: float = 10) -> None:
        """Connect only after an explicit caller action."""

        if self.client is not None:
            raise RuntimeError("MQTT subscriber has already been created")
        self.state.subscriber_running = True
        self._connected.clear()
        self._subscribed.clear()
        self._connection_reason = None
        self._subscription_reason_codes = ()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.on_connect = self._on_connect
        client.on_subscribe = self._on_subscribe
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        self.client = client
        connect_result = client.connect(
            self.mqtt_config.broker,
            self.mqtt_config.port,
            self.mqtt_config.keepalive,
        )
        if connect_result != mqtt.MQTT_ERR_SUCCESS:
            self.client = None
            raise ConnectionError(
                f"MQTT subscriber connect returned code {connect_result}"
            )
        client.loop_start()
        if not self._connected.wait(timeout_seconds):
            self.stop_subscription()
            raise TimeoutError("MQTT subscriber connection acknowledgement timed out")
        if self._connection_reason != 0:
            reason = self._connection_reason
            self.stop_subscription()
            raise ConnectionError(f"MQTT subscriber connection rejected: {reason}")
        if not self._subscribed.wait(timeout_seconds):
            self.stop_subscription()
            raise TimeoutError("MQTT subscription acknowledgement timed out")
        if not self._subscription_reason_codes or any(
            reason_code >= 128
            for reason_code in self._subscription_reason_codes
        ):
            reasons = self._subscription_reason_codes
            self.stop_subscription()
            raise ConnectionError(f"MQTT subscription rejected: {reasons}")

    def stop_subscription(self, button: Any = None) -> None:
        """Close resources while deliberately retaining the rendered map."""

        self._cancel_deferred_refresh()
        self.state.subscriber_running = False
        if self.client is not None:
            try:
                self.client.disconnect()
            finally:
                self.client.loop_stop()
        if self.database_engine is not None:
            self.database_engine.dispose()
        self.status_box.value = (
            '<div role="status" aria-live="polite"><b>Status:</b><br>'
            "Subscription stopped.<br>Current markers remain on the map.</div>"
        )


def build_dashboard(
    state: DashboardState, mqtt_config: Mapping[str, Any]
) -> DashboardRuntime:
    """Build the historical map and controls without starting network work."""

    return DashboardRuntime(state, MqttDashboardConfig.from_mapping(mqtt_config))
