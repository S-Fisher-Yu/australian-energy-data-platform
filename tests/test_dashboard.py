from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode
import pytest
import json

from australian_energy.streaming.dashboard import (
    DashboardState,
    build_dashboard,
    load_facility_metadata,
    normalize_payload,
    record_is_visible,
)
from australian_energy.batch.database import connect_project_database
from australian_energy.config import Settings
from australian_energy.quality import DataContractError


def payload_fixture() -> dict:
    return {
        "timestamp": "2026-05-01T00:00:00+10:00",
        "facility_code": "FAC1",
        "facility_name": "Fixture Wind",
        "network_region": "VIC1",
        "latitude": "-37.8",
        "longitude": "145.0",
        "power_mw": "3.0",
        "display_power_mw": "3.0",
        "emissions_t": "0.0",
        "market_price": "40.0",
        "market_demand": "5000.0",
        "unit_codes": "U3",
        "fueltech_ids": "wind, battery_charging",
        "total_capacity_registered": "12.5",
    }


def test_normalize_payload_converts_numeric_fields_and_sets_shallow_match() -> None:
    record = normalize_payload(
        payload_fixture(), database_station_names={"fixture wind"}
    )

    assert record == {
        "timestamp": "2026-05-01T00:00:00+10:00",
        "facility_code": "FAC1",
        "facility_name": "Fixture Wind",
        "network_region": "VIC1",
        "latitude": -37.8,
        "longitude": 145.0,
        "power_mw": 3.0,
        "display_power_mw": 3.0,
        "emissions_t": 0.0,
        "market_price": 40.0,
        "market_demand": 5000.0,
        "unit_codes": "U3",
        "fueltech_ids": "wind, battery_charging",
        "total_capacity_registered": 12.5,
        "_matched_in_database": True,
    }


def test_normalize_payload_uses_power_when_display_power_is_absent() -> None:
    payload = payload_fixture()
    del payload["display_power_mw"]

    assert normalize_payload(payload)["display_power_mw"] == 3.0


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda payload: payload.pop("facility_code"), "facility_code"),
        (lambda payload: payload.__setitem__("latitude", "invalid"), "latitude"),
        (lambda payload: payload.__setitem__("longitude", 181), "longitude"),
        (lambda payload: payload.__setitem__("market_price", float("nan")), "market_price"),
        (lambda payload: payload.__setitem__("timestamp", "not-a-date"), "timestamp"),
        (lambda payload: payload.__setitem__("fueltech_ids", ""), "fueltech_ids"),
    ],
)
def test_normalize_payload_rejects_malformed_messages(mutation, message) -> None:
    payload = payload_fixture()
    mutation(payload)

    with pytest.raises(DataContractError, match=message):
        normalize_payload(payload)


def test_record_is_visible_reproduces_region_and_fuel_filters() -> None:
    record = normalize_payload(payload_fixture())

    assert record_is_visible(record, "ALL", "ALL")
    assert record_is_visible(record, "VIC1", "wind")
    assert record_is_visible(record, "VIC1", "battery_charging")
    assert not record_is_visible(record, "NSW1", "ALL")
    assert not record_is_visible(record, "ALL", "solar_utility")


def test_dashboard_state_replaces_latest_record_and_updates_collections() -> None:
    state = DashboardState(database_station_names={"fixture wind"})
    first = payload_fixture()
    second = deepcopy(first)
    second.update(
        {
            "timestamp": "2026-05-01T00:05:00+10:00",
            "power_mw": 4.5,
            "display_power_mw": 4.5,
            "market_price": 45,
        }
    )

    first_render_due = state.ingest(first, now=100)
    second_render_due = state.ingest(second, now=102)

    assert first_render_due is True
    assert second_render_due is False
    assert state.message_count == 2
    assert state.matched_count == 2
    assert len(state.latest_records) == 1
    assert state.latest_records["FAC1"]["power_mw"] == 4.5
    assert state.known_regions == {"VIC1"}
    assert state.known_fuels == {"wind", "battery_charging"}
    assert state.latest_market_by_region == {
        "VIC1": {"market_price": 45.0, "market_demand": 5000.0}
    }


def test_dashboard_state_applies_five_second_render_throttle() -> None:
    state = DashboardState(render_interval_seconds=5)

    assert state.ingest(payload_fixture(), now=100)
    assert not state.ingest(payload_fixture(), now=104.999)
    assert state.ingest(payload_fixture(), now=105)


def test_load_facility_metadata_uses_only_historical_view_contract(monkeypatch) -> None:
    import australian_energy.streaming.dashboard as dashboard_module

    engine = object()
    observed: dict = {}

    def fake_verify(candidate) -> str:
        assert candidate is engine
        return "australian_energy_portfolio"

    def fake_read(query, candidate):
        import pandas as pd

        observed["query"] = query
        assert candidate is engine
        return pd.DataFrame(
            [
                {
                    "station_name": "  Fixture Wind  ",
                    "state": "VIC",
                    "lat": -37.8,
                    "lon": 145.0,
                    "fuel_source": "Wind",
                    "capacity_mw": 12.5,
                }
            ]
        )

    monkeypatch.setattr(dashboard_module, "verify_project_connection", fake_verify)
    monkeypatch.setattr(dashboard_module.pd, "read_sql_query", fake_read)

    result = load_facility_metadata(engine)

    assert result.columns.tolist() == [
        "station_name",
        "state",
        "lat",
        "lon",
        "fuel_source",
        "capacity_mw",
        "station_name_norm",
    ]
    assert result.loc[0, "station_name_norm"] == "fixture wind"
    assert "energy_core.facility_metadata_mv" in observed["query"]


class FakeSubscriberClient:
    def __init__(self) -> None:
        self.disconnected = False
        self.loop_stopped = False

    def disconnect(self) -> None:
        self.disconnected = True

    def loop_stop(self) -> None:
        self.loop_stopped = True


class FakeConnectingSubscriber(FakeSubscriberClient):
    def __init__(self) -> None:
        super().__init__()
        self.on_connect = None
        self.on_subscribe = None
        self.on_message = None
        self.on_disconnect = None
        self.connect_args = None
        self.topic = None

    def connect(self, broker, port, keepalive) -> int:
        self.connect_args = (broker, port, keepalive)
        return 0

    def loop_start(self) -> None:
        self.on_connect(
            self,
            None,
            None,
            ReasonCode(PacketTypes.CONNACK, identifier=0),
            None,
        )

    def subscribe(self, topic):
        self.topic = topic
        self.on_subscribe(
            self,
            None,
            1,
            [ReasonCode(PacketTypes.SUBACK, identifier=0)],
            None,
        )
        return (0, 1)


class FakeEngine:
    def __init__(self) -> None:
        self.disposed = False

    def dispose(self) -> None:
        self.disposed = True


def test_build_dashboard_renders_markers_filters_and_metric_switch() -> None:
    state = DashboardState(database_station_names={"fixture wind"})
    dashboard = build_dashboard(
        state,
        {
            "broker": "broker.hivemq.com",
            "port": 1883,
            "keepalive": 60,
            "topic": "australian-energy/facility/test",
        },
    )
    second = payload_fixture()
    second.update(
        {
            "facility_code": "FAC2",
            "facility_name": "Fixture Solar",
            "network_region": "NSW1",
            "latitude": -33.8,
            "longitude": 151.2,
            "fueltech_ids": "solar_utility",
            "emissions_t": 0.2,
        }
    )

    dashboard.process_payload(payload_fixture(), now=100)
    dashboard.process_payload(second, now=105)

    assert len(dashboard.marker_cluster.markers) == 2
    assert dashboard.region_selector.options == ("ALL", "NSW1", "VIC1")
    assert dashboard.fuel_selector.options == (
        "ALL",
        "battery_charging",
        "solar_utility",
        "wind",
    )
    assert "Messages received: 2" in dashboard.status_box.value
    assert "Database matches: 1" in dashboard.status_box.value
    assert "Active markers: 2" in dashboard.summary_box.value

    dashboard.region_selector.value = "VIC1"
    assert len(dashboard.marker_cluster.markers) == 1
    power_marker = dashboard.marker_cluster.markers[0]
    power_popup = power_marker.popup
    dashboard.metric_selector.value = "emissions"
    marker = dashboard.marker_cluster.markers[0]
    assert marker is power_marker
    assert marker.popup is power_popup
    assert "0.00 t CO2" in marker.title
    assert "CO2 Emissions" in marker.popup.value


def test_dashboard_schedules_a_final_refresh_after_a_throttled_burst(
    monkeypatch,
) -> None:
    import australian_energy.streaming.dashboard as dashboard_module

    timers = []

    class FakeTimer:
        def __init__(self, interval, function) -> None:
            self.interval = interval
            self.function = function
            self.started = False
            self.cancelled = False
            timers.append(self)

        def start(self) -> None:
            self.started = True

        def cancel(self) -> None:
            self.cancelled = True

        def is_alive(self) -> bool:
            return self.started and not self.cancelled

    monkeypatch.setattr(dashboard_module.threading, "Timer", FakeTimer)
    dashboard = build_dashboard(
        DashboardState(render_interval_seconds=5),
        {
            "broker": "broker.hivemq.com",
            "port": 1883,
            "topic": "australian-energy/facility/test",
        },
    )
    second = payload_fixture()
    second.update(
        {
            "facility_code": "FAC2",
            "facility_name": "Fixture Solar",
            "network_region": "NSW1",
            "latitude": -33.8,
            "longitude": 151.2,
            "fueltech_ids": "solar_utility",
        }
    )

    assert dashboard.process_payload(payload_fixture(), now=100)
    assert not dashboard.process_payload(second, now=101)
    assert len(timers) == 1
    assert timers[0].started is True
    assert timers[0].interval == pytest.approx(4)
    assert len(dashboard.marker_cluster.markers) == 1

    timers[0].function()

    assert len(dashboard.marker_cluster.markers) == 2
    assert "Messages received: 2" in dashboard.status_box.value
    assert "Active markers: 2" in dashboard.summary_box.value


def test_dashboard_escapes_untrusted_popup_text() -> None:
    dashboard = build_dashboard(
        DashboardState(),
        {
            "broker": "broker.hivemq.com",
            "port": 1883,
            "topic": "australian-energy/facility/test",
        },
    )
    payload = payload_fixture()
    payload["facility_name"] = "<script>alert(1)</script>"

    dashboard.process_payload(payload, now=100)

    popup = dashboard.marker_cluster.markers[0].popup.value
    assert "<script>" not in popup
    assert "&lt;script&gt;" in popup


def test_stop_subscription_keeps_markers_and_closes_resources() -> None:
    dashboard = build_dashboard(
        DashboardState(),
        {
            "broker": "broker.hivemq.com",
            "port": 1883,
            "topic": "australian-energy/facility/test",
        },
    )
    dashboard.process_payload(payload_fixture(), now=100)
    client = FakeSubscriberClient()
    engine = FakeEngine()
    dashboard.client = client
    dashboard.database_engine = engine

    dashboard.stop_subscription()

    assert dashboard.state.subscriber_running is False
    assert client.disconnected and client.loop_stopped
    assert engine.disposed
    assert len(dashboard.marker_cluster.markers) == 1
    assert "Current markers remain" in dashboard.status_box.value


def test_start_subscription_waits_for_connection_and_subscription(monkeypatch) -> None:
    import australian_energy.streaming.dashboard as dashboard_module

    client = FakeConnectingSubscriber()
    monkeypatch.setattr(dashboard_module.mqtt, "Client", lambda version: client)
    dashboard = build_dashboard(
        DashboardState(),
        {
            "broker": "broker.hivemq.com",
            "port": 1883,
            "keepalive": 60,
            "topic": "australian-energy/facility/test",
        },
    )

    dashboard.start_subscription(timeout_seconds=0.1)

    assert client.connect_args == ("broker.hivemq.com", 1883, 60)
    assert client.topic == "australian-energy/facility/test"
    assert "Subscribed to australian-energy/facility/test" in (
        dashboard.status_box.value
    )


@pytest.mark.database
def test_live_facility_metadata_view_matches_dashboard_contract() -> None:
    project_root = Path(__file__).resolve().parents[1]
    settings = Settings.from_env(project_root / ".env")
    engine = connect_project_database(settings)
    try:
        metadata = load_facility_metadata(engine)
    finally:
        engine.dispose()

    assert metadata.shape == (874, 7)
    assert metadata["station_name_norm"].str.len().gt(0).all()


def test_dashboard_notebook_requires_explicit_live_subscription() -> None:
    notebook_path = (
        Path(__file__).resolve().parents[1]
        / "notebooks"
        / "streaming"
        / "05_interactive_energy_dashboard.ipynb"
    )
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    source = "\n".join(
        "".join(cell.get("source", [])) for cell in notebook["cells"]
    )

    assert "ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER" in source
    assert "load_facility_metadata(engine)" in source
    assert "DashboardState(database_station_names=metadata_station_names)" in source
    assert "build_dashboard(" in source
    assert "display(dashboard.widget)" in source
    assert "dashboard.start_subscription()" in source
    assert "dashboard.stop_subscription()" in source
