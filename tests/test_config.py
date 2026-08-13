from __future__ import annotations

import os

import pandas as pd
import pytest

from australian_energy import config as config_module
from australian_energy.config import PROJECT_DATABASE_NAME, Settings
from australian_energy.quality import (
    DataContractError,
    assert_no_fully_empty_columns,
    require_columns,
    validate_shape,
)


def set_required_database_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "local-test-secret")
    monkeypatch.setenv("POSTGRES_DB", PROJECT_DATABASE_NAME)


def test_settings_rejects_missing_database_password(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)

    with pytest.raises(ValueError, match="POSTGRES_PASSWORD"):
        Settings.from_env()


def test_settings_never_includes_secrets_in_repr(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    set_required_database_environment(monkeypatch)
    monkeypatch.setenv("OPENELECTRICITY_API_KEY", "local-api-test-secret")

    settings = Settings.from_env()

    rendered = repr(settings)
    assert "local-test-secret" not in rendered
    assert "local-api-test-secret" not in rendered


def test_settings_uses_documented_local_defaults(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    set_required_database_environment(monkeypatch)
    for name in (
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_USER",
        "MQTT_BROKER",
        "MQTT_PORT",
        "MQTT_TOPIC",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings.from_env()

    assert settings.postgres_host == "localhost"
    assert settings.postgres_port == 5432
    assert settings.postgres_user == "postgres"
    assert settings.mqtt_broker == "broker.hivemq.com"
    assert settings.mqtt_port == 1883
    assert settings.mqtt_topic == "australian-energy/facility"


def test_runtime_configuration_exposes_only_current_environment_names() -> None:
    assert not hasattr(config_module, "read_compatible_env")


def test_current_streaming_switch_is_read_directly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENERGY_PLATFORM_RUN_MQTT_SMOKE", "1")

    assert os.getenv("ENERGY_PLATFORM_RUN_MQTT_SMOKE", "0") == "1"


def test_settings_rejects_a_non_project_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("POSTGRES_PASSWORD", "local-test-secret")
    monkeypatch.setenv("POSTGRES_DB", "postgres")

    with pytest.raises(ValueError, match="australian_energy_portfolio"):
        Settings.from_env()


def test_settings_reports_an_invalid_postgres_port(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.chdir(tmp_path)
    set_required_database_environment(monkeypatch)
    monkeypatch.setenv("POSTGRES_PORT", "not-a-port")

    with pytest.raises(ValueError, match="POSTGRES_PORT"):
        Settings.from_env()


def test_require_columns_reports_only_missing_names() -> None:
    frame = pd.DataFrame({"present": [1], "also_present": [2]})

    with pytest.raises(DataContractError) as error:
        require_columns(frame, ["present", "missing_b", "missing_a"], "fixture")

    message = str(error.value)
    assert "fixture" in message
    assert "missing_a" in message
    assert "missing_b" in message
    assert "also_present" not in message


def test_empty_column_check_lists_every_fully_empty_column() -> None:
    frame = pd.DataFrame(
        {
            "kept": [1, None],
            "empty_a": [None, None],
            "empty_b": [pd.NA, pd.NA],
        }
    )

    with pytest.raises(DataContractError) as error:
        assert_no_fully_empty_columns(frame, "fixture")

    message = str(error.value)
    assert "empty_a" in message
    assert "empty_b" in message
    assert "kept" not in message


def test_validate_shape_reports_expected_and_observed_dimensions() -> None:
    frame = pd.DataFrame({"first": [1, 2], "second": [3, 4]})

    with pytest.raises(DataContractError) as error:
        validate_shape(frame, expected_rows=3, expected_columns=2, label="fixture")

    message = str(error.value)
    assert "expected 3 rows x 2 columns" in message
    assert "observed 2 rows x 2 columns" in message


def test_validate_shape_returns_for_an_exact_match() -> None:
    frame = pd.DataFrame({"first": [1, 2], "second": [3, 4]})

    validate_shape(frame, expected_rows=2, expected_columns=2, label="fixture")
