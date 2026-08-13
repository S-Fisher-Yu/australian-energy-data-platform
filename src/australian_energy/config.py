"""Secret-safe runtime configuration for the energy data platform."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


PROJECT_DATABASE_NAME = "australian_energy_portfolio"

def _read_port(name: str, default: int) -> int:
    raw_value = os.getenv(name, str(default))
    try:
        port = int(raw_value)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error
    if not 1 <= port <= 65535:
        raise ValueError(f"{name} must be between 1 and 65535")
    return port


def _load_local_env(path: Path) -> None:
    if not path.is_file():
        return
    from dotenv import load_dotenv

    load_dotenv(dotenv_path=path, override=False)


@dataclass(frozen=True)
class Settings:
    """Immutable settings loaded from environment variables and local `.env`."""

    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str = field(repr=False)
    openelectricity_api_key: str | None = field(default=None, repr=False)
    mqtt_broker: str = "broker.hivemq.com"
    mqtt_port: int = 1883
    mqtt_topic: str = "australian-energy/facility"

    @classmethod
    def from_env(cls, env_file: str | Path = ".env") -> "Settings":
        _load_local_env(Path(env_file))

        password = os.getenv("POSTGRES_PASSWORD", "").strip()
        if not password:
            raise ValueError("Missing required environment variable: POSTGRES_PASSWORD")

        database = os.getenv("POSTGRES_DB", PROJECT_DATABASE_NAME).strip()
        if database != PROJECT_DATABASE_NAME:
            raise ValueError(
                "POSTGRES_DB must be australian_energy_portfolio for this project"
            )

        api_key = os.getenv("OPENELECTRICITY_API_KEY", "").strip() or None
        return cls(
            postgres_host=os.getenv("POSTGRES_HOST", "localhost").strip(),
            postgres_port=_read_port("POSTGRES_PORT", 5432),
            postgres_db=database,
            postgres_user=os.getenv("POSTGRES_USER", "postgres").strip(),
            postgres_password=password,
            openelectricity_api_key=api_key,
            mqtt_broker=os.getenv("MQTT_BROKER", "broker.hivemq.com").strip(),
            mqtt_port=_read_port("MQTT_PORT", 1883),
            mqtt_topic=os.getenv(
                "MQTT_TOPIC", "australian-energy/facility"
            ).strip(),
        )
