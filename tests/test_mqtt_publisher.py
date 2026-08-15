from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode
import pytest

from australian_energy.streaming.mqtt_publisher import (
    PUBLISH_DELAY_SECONDS,
    REPLAY_DELAY_SECONDS,
    mqtt_reason_code_value,
    publish_round,
    record_to_payload,
    run_continuous_replay,
)


def publishing_fixture() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "timestamp": "2026-05-01T00:05:00+10:00",
                "facility_code": "FAC2",
                "facility_name": "Fixture Wind",
                "network_region": "VIC1",
                "latitude": -37.8,
                "longitude": 145.0,
                "power_mw": 3.5,
                "emissions_t": 0.0,
                "market_price": 45.0,
                "market_demand": 5100.0,
                "unit_codes": "U3",
                "fueltech_ids": "wind",
                "total_capacity_registered": 0.0,
            },
            {
                "timestamp": "2026-05-01T00:00:00+10:00",
                "facility_code": "FAC2",
                "facility_name": "Fixture Wind",
                "network_region": "VIC1",
                "latitude": -37.8,
                "longitude": 145.0,
                "power_mw": 3.0,
                "emissions_t": 0.0,
                "market_price": 40.0,
                "market_demand": 5000.0,
                "unit_codes": "U3",
                "fueltech_ids": "wind",
                "total_capacity_registered": 0.0,
            },
            {
                "timestamp": "2026-05-01T00:00:00+10:00",
                "facility_code": "FAC1",
                "facility_name": "Fixture Gas and Solar",
                "network_region": "NSW1",
                "latitude": -33.8,
                "longitude": 151.2,
                "power_mw": 3.0,
                "emissions_t": 0.3,
                "market_price": 50.0,
                "market_demand": 7000.0,
                "unit_codes": "U1,U2",
                "fueltech_ids": "gas_ccgt,solar_utility",
                "total_capacity_registered": 15.0,
            },
        ]
    )


class PublishInfo:
    def __init__(self, rc: int = 0) -> None:
        self.rc = rc
        self.waited = False

    def wait_for_publish(self, timeout: float | None = None) -> None:
        assert timeout == 10
        self.waited = True

    def is_published(self) -> bool:
        return self.waited and self.rc == 0


class FakeClient:
    def __init__(self, result_codes: list[int] | None = None) -> None:
        self.calls: list[dict] = []
        self.result_codes = iter(result_codes or [])

    def publish(self, **kwargs):
        self.calls.append(kwargs)
        return PublishInfo(next(self.result_codes, 0))


def test_mqtt_reason_code_value_supports_paho_v2_callback_objects() -> None:
    success = ReasonCode(PacketTypes.CONNACK, identifier=0)

    assert mqtt_reason_code_value(success) == 0
    assert mqtt_reason_code_value(5) == 5


def test_record_to_payload_is_json_serializable_and_preserves_contract() -> None:
    row = publishing_fixture().iloc[2]

    result = record_to_payload(row)

    assert result == {
        "timestamp": "2026-05-01T00:00:00+10:00",
        "facility_code": "FAC1",
        "facility_name": "Fixture Gas and Solar",
        "network_region": "NSW1",
        "latitude": -33.8,
        "longitude": 151.2,
        "power_mw": 3.0,
        "display_power_mw": 3.0,
        "emissions_t": 0.3,
        "market_price": 50.0,
        "market_demand": 7000.0,
        "unit_codes": "U1,U2",
        "fueltech_ids": "gas_ccgt,solar_utility",
        "total_capacity_registered": 15.0,
    }
    assert json.loads(json.dumps(result)) == result


def test_publish_round_orders_events_honors_topic_delay_and_bound() -> None:
    client = FakeClient()
    sleeps: list[float] = []

    summary = publish_round(
        client,
        publishing_fixture(),
        "australian-energy/facility/test",
        PUBLISH_DELAY_SECONDS,
        max_messages=2,
        sleep_fn=sleeps.append,
    )

    assert summary.attempted == 2
    assert summary.published == 2
    assert summary.failed == 0
    assert summary.last_event_timestamp == "2026-05-01T00:00:00+10:00"
    assert [call["topic"] for call in client.calls] == [
        "australian-energy/facility/test",
        "australian-energy/facility/test",
    ]
    payloads = [json.loads(call["payload"]) for call in client.calls]
    assert [payload["facility_code"] for payload in payloads] == ["FAC1", "FAC2"]
    assert all(call["qos"] == 0 and call["retain"] is False for call in client.calls)
    assert sleeps == [0.1, 0.1]


def test_publish_round_writes_secret_free_state_and_log(tmp_path) -> None:
    client = FakeClient()
    state_path = tmp_path / "publisher_state.json"
    log_path = tmp_path / "published_messages.csv"

    summary = publish_round(
        client,
        publishing_fixture(),
        "australian-energy/facility/test",
        0,
        max_messages=2,
        state_path=state_path,
        log_path=log_path,
        round_number=3,
        sleep_fn=lambda _: None,
    )

    state = json.loads(state_path.read_text(encoding="utf-8"))
    log = pd.read_csv(log_path)
    assert state == {
        "last_published_index": 1,
        "last_published_timestamp": "2026-05-01T00:00:00+10:00",
        "total_published": 2,
        "last_run_at": summary.finished_at,
        "topic": "australian-energy/facility/test",
    }
    assert log[["round_number", "row_index", "message_number"]].to_dict(
        orient="records"
    ) == [
        {"round_number": 3, "row_index": 0, "message_number": 1},
        {"round_number": 3, "row_index": 1, "message_number": 2},
    ]
    serialized = state_path.read_text(encoding="utf-8") + log_path.read_text(
        encoding="utf-8"
    )
    assert "password" not in serialized.lower()
    assert "api_key" not in serialized.lower()


def test_publish_round_records_failed_acknowledgement() -> None:
    summary = publish_round(
        FakeClient(result_codes=[1]),
        publishing_fixture(),
        "australian-energy/facility/test",
        0,
        max_messages=1,
        sleep_fn=lambda _: None,
    )

    assert summary.attempted == 1
    assert summary.published == 0
    assert summary.failed == 1
    assert summary.last_event_timestamp is None


def test_continuous_replay_requires_explicit_enable_and_uses_sixty_seconds() -> None:
    with pytest.raises(ValueError, match="explicitly enabled"):
        run_continuous_replay(
            FakeClient(),
            publishing_fixture(),
            "australian-energy/facility/test",
            enabled=False,
            max_rounds=1,
        )

    sleeps: list[float] = []
    client = FakeClient()
    summaries = run_continuous_replay(
        client,
        publishing_fixture(),
        "australian-energy/facility/test",
        enabled=True,
        publish_delay_seconds=PUBLISH_DELAY_SECONDS,
        replay_delay_seconds=REPLAY_DELAY_SECONDS,
        max_messages=1,
        max_rounds=2,
        sleep_fn=sleeps.append,
    )

    assert len(summaries) == 2
    assert len(client.calls) == 2
    assert sleeps == [0.1, 60, 0.1]


def test_replay_rejects_unbounded_execution() -> None:
    def fail_if_replay_starts(_: float) -> None:
        raise AssertionError("unbounded replay started")

    with pytest.raises(ValueError, match="finite max_messages and max_rounds"):
        run_continuous_replay(
            FakeClient(),
            publishing_fixture(),
            "australian-energy/facility/test",
            enabled=True,
            max_messages=None,
            max_rounds=None,
            sleep_fn=fail_if_replay_starts,
        )


@pytest.mark.parametrize("invalid", [0, -1])
def test_publish_round_rejects_nonpositive_message_bounds(invalid: int) -> None:
    with pytest.raises(ValueError, match="max_messages"):
        publish_round(
            FakeClient(),
            publishing_fixture(),
            "australian-energy/facility/test",
            0.1,
            max_messages=invalid,
        )


def test_notebook_preserves_baseline_but_disables_network_actions_by_default() -> None:
    notebook_path = (
        Path(__file__).resolve().parents[1]
        / "notebooks"
        / "streaming"
        / "04_openelectricity_stream.ipynb"
    )
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    source = "\n".join(
        "".join(cell.get("source", [])) for cell in notebook["cells"]
    )

    assert 'MQTT_BROKER = "broker.hivemq.com"' in source
    assert "MQTT_PORT = 1883" in source
    assert "PUBLISH_DELAY_SECONDS = 0.1" in source
    assert "REPLAY_DELAY_SECONDS = 60" in source
    assert "ENERGY_PLATFORM_RUN_MQTT_SMOKE" in source
    assert "ENERGY_PLATFORM_MQTT_SMOKE_TOPIC" in source
    assert "ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY" in source
    assert "REPLAY_MAX_MESSAGES" in source
    assert "REPLAY_MAX_ROUNDS" in source
    assert "max_messages=3" in source
    assert "enabled=RUN_CONTINUOUS_REPLAY" in source


def test_streaming_notebook_config_uses_and_validates_the_runtime_mqtt_topic(
    monkeypatch,
) -> None:
    project_root = Path(__file__).resolve().parents[1]
    notebook = json.loads(
        (
            project_root
            / "notebooks"
            / "streaming"
            / "04_openelectricity_stream.ipynb"
        ).read_text(encoding="utf-8")
    )
    configuration_cell = next(
        "".join(cell.get("source", []))
        for cell in notebook["cells"]
        if cell.get("cell_type") == "code"
        and "MQTT_SMOKE_TOPIC_OVERRIDE =" in "".join(cell.get("source", []))
    )
    pure_configuration = configuration_cell.split("\nhistorical_csv =", 1)[0]

    monkeypatch.setenv("MQTT_TOPIC", "portfolio/custom-energy")
    monkeypatch.setenv(
        "ENERGY_PLATFORM_MQTT_SMOKE_TOPIC",
        "portfolio/custom-energy/smoke/controlled",
    )
    monkeypatch.setenv("ENERGY_PLATFORM_RUN_MQTT_SMOKE", "1")
    monkeypatch.setenv("ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY", "0")
    monkeypatch.delenv("ENERGY_PLATFORM_REPLAY_MAX_MESSAGES", raising=False)
    monkeypatch.delenv("ENERGY_PLATFORM_REPLAY_MAX_ROUNDS", raising=False)
    namespace = {"os": os}
    exec(pure_configuration, namespace)

    assert namespace["MQTT_TOPIC"] == "portfolio/custom-energy"
    assert namespace["MQTT_SMOKE_TOPIC_OVERRIDE"] == (
        "portfolio/custom-energy/smoke/controlled"
    )

    monkeypatch.setenv(
        "ENERGY_PLATFORM_MQTT_SMOKE_TOPIC",
        "australian-energy/facility/smoke/wrong-base",
    )
    with pytest.raises(RuntimeError, match="base /smoke/ namespace"):
        exec(pure_configuration, {"os": os})
