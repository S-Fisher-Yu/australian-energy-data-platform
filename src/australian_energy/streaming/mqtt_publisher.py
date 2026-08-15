"""Ordered and bounded MQTT publishing for the energy platform."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any

import pandas as pd

from australian_energy.streaming.openelectricity_pipeline import (
    PUBLISHING_COLUMNS,
    validate_publishing_frame,
)
from australian_energy.quality import DataContractError, require_columns


PUBLISH_DELAY_SECONDS = 0.1
REPLAY_DELAY_SECONDS = 60


@dataclass(frozen=True)
class PublishRecord:
    row_index: int
    event_timestamp: str
    message_number: int
    facility_code: str
    topic: str
    published_at: str


@dataclass(frozen=True)
class PublishSummary:
    attempted: int
    published: int
    failed: int
    start_index: int | None
    last_index: int | None
    last_event_timestamp: str | None
    topic: str
    started_at: str
    finished_at: str
    records: tuple[PublishRecord, ...]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def mqtt_reason_code_value(reason_code: Any) -> int:
    """Return the numeric value used by both Paho v1 and v2 callbacks."""

    value = getattr(reason_code, "value", reason_code)
    try:
        return int(value)
    except (TypeError, ValueError) as error:
        raise TypeError("Unsupported MQTT reason-code object") from error


def record_to_payload(row: pd.Series) -> dict[str, str | float]:
    """Convert one validated publishing row to the historical MQTT payload."""

    require_columns(
        pd.DataFrame([row]), PUBLISHING_COLUMNS, "MQTT publishing record"
    )
    timestamp = pd.Timestamp(row["timestamp"])
    if pd.isna(timestamp):
        raise DataContractError("MQTT publishing record has an invalid timestamp")
    power = float(row["power_mw"])
    display_power = row.get("display_power_mw", power)
    if pd.isna(display_power):
        display_power = power
    return {
        "timestamp": timestamp.isoformat(),
        "facility_code": str(row["facility_code"]),
        "facility_name": str(row["facility_name"]),
        "network_region": str(row["network_region"]),
        "latitude": float(row["latitude"]),
        "longitude": float(row["longitude"]),
        "power_mw": power,
        "display_power_mw": float(display_power),
        "emissions_t": float(row["emissions_t"]),
        "market_price": float(row["market_price"]),
        "market_demand": float(row["market_demand"]),
        "unit_codes": str(row["unit_codes"]),
        "fueltech_ids": str(row["fueltech_ids"]),
        "total_capacity_registered": float(row["total_capacity_registered"]),
    }


def _validate_publish_options(
    topic: str, delay_seconds: float, max_messages: int | None
) -> None:
    if not topic.strip() or "#" in topic or "+" in topic:
        raise ValueError("A concrete MQTT publish topic is required")
    if delay_seconds < 0 or delay_seconds > 60:
        raise ValueError("delay_seconds must be between 0 and 60")
    if max_messages is not None and max_messages <= 0:
        raise ValueError("max_messages must be positive when provided")


def _write_state(path: Path, summary: PublishSummary) -> None:
    previous_total = 0
    if path.is_file():
        previous = json.loads(path.read_text(encoding="utf-8"))
        previous_total = int(previous.get("total_published", 0))
    state = {
        "last_published_index": summary.last_index,
        "last_published_timestamp": summary.last_event_timestamp,
        "total_published": previous_total + summary.published,
        "last_run_at": summary.finished_at,
        "topic": summary.topic,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    temporary.replace(path)


def _append_log(path: Path, records: tuple[PublishRecord, ...], round_number: int) -> None:
    if not records:
        return
    log = pd.DataFrame(
        [
            {
                "published_at": record.published_at,
                "round_number": round_number,
                "row_index": record.row_index,
                "message_number": record.message_number,
                "timestamp": record.event_timestamp,
                "facility_code": record.facility_code,
                "topic": record.topic,
            }
            for record in records
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    log.to_csv(path, mode="a" if path.is_file() else "w", header=not path.is_file(), index=False)


def publish_round(
    client: Any,
    frame: pd.DataFrame,
    topic: str,
    delay_seconds: float,
    max_messages: int | None = None,
    *,
    state_path: str | Path | None = None,
    log_path: str | Path | None = None,
    round_number: int = 1,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> PublishSummary:
    """Publish one event-time ordered round with an optional message bound."""

    _validate_publish_options(topic, delay_seconds, max_messages)
    require_columns(frame, PUBLISHING_COLUMNS, "MQTT publishing frame")
    ordered = frame.copy()
    ordered["timestamp"] = pd.to_datetime(ordered["timestamp"], errors="coerce")
    ordered = ordered.sort_values(["timestamp", "facility_code"]).reset_index(drop=True)
    validate_publishing_frame(ordered)
    if max_messages is not None:
        ordered = ordered.iloc[:max_messages].copy()

    started_at = _utc_now()
    records: list[PublishRecord] = []
    attempted = 0
    failed = 0
    for row_index, row in ordered.iterrows():
        attempted += 1
        payload = record_to_payload(row)
        result = client.publish(
            topic=topic,
            payload=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            qos=0,
            retain=False,
        )
        published = False
        if getattr(result, "rc", 1) == 0:
            result.wait_for_publish(timeout=10)
            published = bool(result.is_published())
        if published:
            records.append(
                PublishRecord(
                    row_index=int(row_index),
                    event_timestamp=str(payload["timestamp"]),
                    message_number=len(records) + 1,
                    facility_code=str(payload["facility_code"]),
                    topic=topic,
                    published_at=_utc_now(),
                )
            )
        else:
            failed += 1
        sleep_fn(delay_seconds)

    finished_at = _utc_now()
    published_records = tuple(records)
    summary = PublishSummary(
        attempted=attempted,
        published=len(published_records),
        failed=failed,
        start_index=0 if attempted else None,
        last_index=published_records[-1].row_index if published_records else None,
        last_event_timestamp=(
            published_records[-1].event_timestamp if published_records else None
        ),
        topic=topic,
        started_at=started_at,
        finished_at=finished_at,
        records=published_records,
    )
    if state_path is not None:
        _write_state(Path(state_path), summary)
    if log_path is not None:
        _append_log(Path(log_path), published_records, round_number)
    return summary


def run_continuous_replay(
    client: Any,
    frame: pd.DataFrame,
    topic: str,
    *,
    enabled: bool = False,
    publish_delay_seconds: float = PUBLISH_DELAY_SECONDS,
    replay_delay_seconds: float = REPLAY_DELAY_SECONDS,
    max_messages: int | None = None,
    max_rounds: int | None = None,
    state_path: str | Path | None = None,
    log_path: str | Path | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[PublishSummary]:
    """Replay only after explicit enablement; optionally bound rounds for tests."""

    if not enabled:
        raise ValueError("Continuous replay must be explicitly enabled")
    if max_messages is None or max_rounds is None:
        raise ValueError(
            "Enabled replay requires finite max_messages and max_rounds"
        )
    if replay_delay_seconds < 0:
        raise ValueError("replay_delay_seconds cannot be negative")
    if max_rounds is not None and max_rounds <= 0:
        raise ValueError("max_rounds must be positive when provided")

    summaries: list[PublishSummary] = []
    round_number = 1
    while max_rounds is None or round_number <= max_rounds:
        summaries.append(
            publish_round(
                client,
                frame,
                topic,
                publish_delay_seconds,
                max_messages=max_messages,
                state_path=state_path,
                log_path=log_path,
                round_number=round_number,
                sleep_fn=sleep_fn,
            )
        )
        round_number += 1
        if max_rounds is None or round_number <= max_rounds:
            sleep_fn(replay_delay_seconds)
    return summaries
