"""Run finite Australian Energy Data Platform validation and write evidence."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Sequence
import uuid

import nbformat
import pandas as pd
from paho.mqtt import client as mqtt
from sqlalchemy import text

from australian_energy.batch.database import (
    create_or_refresh_facility_metadata_view,
    energy_core_table_summary,
    connect_project_database,
    verify_project_connection,
)
from australian_energy.streaming.dashboard import (
    DashboardState,
    build_dashboard,
    load_facility_metadata,
)
from australian_energy.streaming.mqtt_publisher import (
    mqtt_reason_code_value,
    publish_round,
)
from australian_energy.config import Settings


MATCH = "MATCH"
EXPLAINED_DIFFERENCE = "EXPLAINED DIFFERENCE"
BLOCKED = "BLOCKED BY MISSING ACCESS"
PROJECT_NAME = "Australian Energy Data Platform"
VALIDATION_ADVISORY_LOCK_KEY = 533920260815


@dataclass(frozen=True)
class TestStageSpec:
    name: str
    test_path: str


TEST_STAGE_SPECS = (
    TestStageSpec("configuration", "tests/test_config.py"),
    TestStageSpec("batch_abs", "tests/test_abs_pipeline.py"),
    TestStageSpec("batch_facilities", "tests/test_facility_pipeline.py"),
    TestStageSpec("spatial_warehouse", "tests/test_integration_contracts.py"),
    TestStageSpec("postgresql_postgis", "tests/test_energy_core_schema.py"),
    TestStageSpec("openelectricity", "tests/test_openelectricity_pipeline.py"),
    TestStageSpec("mqtt_streaming", "tests/test_mqtt_publisher.py"),
    TestStageSpec("interactive_dashboard", "tests/test_dashboard.py"),
)


NOTEBOOK_ORDER = (
    "notebooks/batch/01_abs_business_data.ipynb",
    "notebooks/batch/02_emissions_and_power_stations.ipynb",
    "notebooks/batch/03_spatial_energy_warehouse.ipynb",
    "notebooks/streaming/04_openelectricity_stream.ipynb",
    "notebooks/streaming/05_interactive_energy_dashboard.ipynb",
)

SPATIAL_NOTEBOOK_REQUIRED_INPUTS = (
    "NGER_FINAL.csv",
    "PS_FINAL.csv",
    "abs_table1_cleaned.csv",
    "abs_table2_cleaned.csv",
)


@contextmanager
def validation_run_lock(settings: Settings):
    """Hold one database-scoped lock for the complete validation lifecycle."""
    engine = connect_project_database(settings)
    connection = None
    acquired = False
    try:
        verify_project_connection(engine)
        connection = engine.connect()
        acquired = bool(
            connection.execute(
                text("SELECT pg_try_advisory_lock(:lock_key)"),
                {"lock_key": VALIDATION_ADVISORY_LOCK_KEY},
            ).scalar_one()
        )
        if not acquired:
            raise RuntimeError(
                "another validation run is already active for this project"
            )
        yield
    finally:
        if connection is not None:
            try:
                if acquired:
                    connection.execute(
                        text("SELECT pg_advisory_unlock(:lock_key)"),
                        {"lock_key": VALIDATION_ADVISORY_LOCK_KEY},
                    )
            finally:
                connection.close()
        engine.dispose()


@dataclass(frozen=True)
class StageResult:
    name: str
    command: tuple[str, ...]
    status: str
    return_code: int | None
    duration_seconds: float
    detail: str


@dataclass(frozen=True)
class Checkpoint:
    stage: str
    name: str
    expected: Any
    observed: Any
    status: str
    note: str | None
    evidence: str


@dataclass(frozen=True)
class NotebookResult:
    notebook: str
    status: str
    executed_code_cells: int
    error_outputs: int
    output: str | None
    note: str | None


@dataclass(frozen=True)
class ValidationSummary:
    generated_at: str
    project: str
    mode: str
    stages: tuple[StageResult, ...]
    checkpoints: tuple[Checkpoint, ...]
    notebooks: tuple[NotebookResult, ...]


def classify_checkpoint(
    expected: Any,
    observed: Any,
    *,
    difference_note: str | None = None,
    blocked_note: str | None = None,
) -> tuple[str, str | None]:
    """Return one of the three approved evidence classifications."""

    if observed is None:
        if not blocked_note:
            raise ValueError("blocked_note is required when observed evidence is absent")
        return BLOCKED, blocked_note
    if observed == expected:
        return MATCH, None
    if not difference_note:
        raise ValueError("difference_note is required for a non-matching checkpoint")
    return EXPLAINED_DIFFERENCE, difference_note


def _checkpoint(
    stage: str,
    name: str,
    expected: Any,
    observed: Any,
    evidence: str,
    *,
    difference_note: str | None = None,
    blocked_note: str | None = None,
) -> Checkpoint:
    status, note = classify_checkpoint(
        expected,
        observed,
        difference_note=difference_note,
        blocked_note=blocked_note,
    )
    return Checkpoint(stage, name, expected, observed, status, note, evidence)


def _last_nonempty_line(stdout: str, stderr: str) -> str:
    lines = [line.strip() for line in (stdout + "\n" + stderr).splitlines() if line.strip()]
    return lines[-1][:300] if lines else "No process output"


def _pytest_runtime_arguments(project_root: Path, stage_name: str) -> list[str]:
    pytest_root = project_root / "logs" / "validation_pytest"
    pytest_root.mkdir(parents=True, exist_ok=True)
    return [
        f"--basetemp={pytest_root / stage_name}",
        "-p",
        "no:cacheprovider",
    ]


def run_test_stages(project_root: Path) -> tuple[StageResult, ...]:
    """Run the approved focused test files in deterministic stage order."""

    results: list[StageResult] = []
    for spec in TEST_STAGE_SPECS:
        display_command = ("python", "-m", "pytest", spec.test_path, "-q")
        started = time.monotonic()
        actual_command = [sys.executable, "-m", "pytest", spec.test_path, "-q"]
        actual_command.extend(_pytest_runtime_arguments(project_root, spec.name))
        completed = subprocess.run(
            actual_command,
            cwd=project_root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
        results.append(
            StageResult(
                name=spec.name,
                command=display_command,
                status="COMPLETED" if completed.returncode == 0 else "FAILED",
                return_code=completed.returncode,
                duration_seconds=round(time.monotonic() - started, 3),
                detail=_last_nonempty_line(completed.stdout, completed.stderr),
            )
        )
    return tuple(results)


def run_full_suite_stage(project_root: Path) -> StageResult:
    """Re-run every finite test after notebook execution and database rebuild."""

    display_command = ("python", "-m", "pytest", "tests", "-q")
    started = time.monotonic()
    actual_command = [sys.executable, "-m", "pytest", "tests", "-q"]
    actual_command.extend(
        _pytest_runtime_arguments(project_root, "post_rebuild_full_suite")
    )
    completed = subprocess.run(
        actual_command,
        cwd=project_root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    return StageResult(
        name="post_rebuild_full_suite",
        command=display_command,
        status="COMPLETED" if completed.returncode == 0 else "FAILED",
        return_code=completed.returncode,
        duration_seconds=round(time.monotonic() - started, 3),
        detail=_last_nonempty_line(completed.stdout, completed.stderr),
    )


def _read_csv_shape(path: Path) -> list[int] | None:
    if not path.is_file():
        return None
    frame = pd.read_csv(path, low_memory=False)
    return [int(frame.shape[0]), int(frame.shape[1])]


def _collect_database_observations(settings: Settings) -> dict[str, Any]:
    engine = connect_project_database(settings)
    try:
        summary = energy_core_table_summary(engine).set_index("table_name")
        final = summary.loc["final_integrated"]
        with engine.connect() as connection:
            match_rows = connection.execute(
                text(
                    "SELECT match_quality, COUNT(*)::bigint "
                    "FROM energy_core.int_nger_ps GROUP BY match_quality"
                )
            ).all()
            abs_coverage = connection.execute(
                text(
                    "SELECT "
                    "COUNT(*) FILTER (WHERE abs_total_businesses IS NOT NULL)::bigint, "
                    "COUNT(*) FILTER (WHERE abs2_total_number_of_businesses IS NOT NULL)::bigint "
                    "FROM energy_core.final_integrated"
                )
            ).one()
            metadata_rows = connection.execute(
                text("SELECT COUNT(*)::bigint FROM energy_core.facility_metadata_mv")
            ).scalar_one()
        match_counts = {str(name): int(count) for name, count in match_rows}
        return {
            "exact_matches": match_counts.get("exact", 0),
            "core_word_matches": match_counts.get("core_word", 0),
            "final_database_shape": [
                int(final["row_count"]),
                int(final["column_count"]),
            ],
            "geometry_coverage": [
                int(final["row_count"]),
                int(final["geometry_count"]),
            ],
            "abs_coverage": [int(abs_coverage[0]), int(abs_coverage[1])],
            "metadata_rows": int(metadata_rows),
        }
    finally:
        engine.dispose()


def _collect_openelectricity_observations(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    frame = pd.read_csv(path, low_memory=False)
    timestamps = pd.to_datetime(frame["timestamp"], errors="raise")
    return {
        "shape": [int(frame.shape[0]), int(frame.shape[1])],
        "facilities": int(frame["facility_code"].nunique()),
        "regions": int(frame["network_region"].nunique()),
        "window": [timestamps.min().isoformat(), timestamps.max().isoformat()],
        "publishing_rows": int(len(frame)),
    }


def collect_checkpoints(
    project_root: Path,
    settings: Settings,
    *,
    smoke_evidence: dict[str, int] | None = None,
    smoke_blocked_note: str = "bounded network smoke was not enabled",
) -> tuple[Checkpoint, ...]:
    """Collect submitted-versus-observed checkpoints without changing data."""

    processed_batch = project_root / "data" / "processed" / "batch"
    processed_streaming = project_root / "data" / "processed" / "streaming"
    checkpoints: list[Checkpoint] = []

    file_specs = (
        (
            "batch_abs",
            "ABS Table 1 shape",
            [29_090, 127],
            processed_batch / "abs_table1_cleaned.csv",
        ),
        (
            "batch_abs",
            "ABS Table 2 shape",
            [5_470, 115],
            processed_batch / "abs_table2_cleaned.csv",
        ),
        (
            "batch_facilities",
            "NGER rows and columns",
            [4_877, 16],
            processed_batch / "NGER_FINAL.csv",
        ),
        (
            "batch_facilities",
            "Power Station rows and columns",
            [36, 8],
            processed_batch / "PS_FINAL.csv",
        ),
    )
    for stage, name, expected, path in file_specs:
        observed = _read_csv_shape(path)
        checkpoints.append(
            _checkpoint(
                stage,
                name,
                expected,
                observed,
                path.relative_to(project_root).as_posix(),
                blocked_note=f"missing ignored local artifact: {path.name}",
            )
        )

    database_observations: dict[str, Any] | None
    database_error: str | None = None
    try:
        database_observations = _collect_database_observations(settings)
    except Exception as error:  # report a blocked read without exposing connection data
        database_observations = None
        database_error = f"database read unavailable ({type(error).__name__})"

    database_specs = (
        (
            "spatial_warehouse",
            "Exact NGER-Power Station matches",
            0,
            "exact_matches",
        ),
        (
            "spatial_warehouse",
            "Core-word NGER-Power Station matches",
            0,
            "core_word_matches",
        ),
        (
            "postgresql_postgis",
            "Final PostgreSQL table shape",
            [4_913, 155],
            "final_database_shape",
        ),
        (
            "postgresql_postgis",
            "Final geometry coverage",
            [4_913, 4_913],
            "geometry_coverage",
        ),
        (
            "spatial_warehouse",
            "ABS1 and ABS2 non-null row coverage",
            [2_295, 4_877],
            "abs_coverage",
        ),
        ("postgresql_postgis", "Facility metadata view rows", 874, "metadata_rows"),
    )
    for stage, name, expected, key in database_specs:
        observed = database_observations.get(key) if database_observations else None
        checkpoints.append(
            _checkpoint(
                stage,
                name,
                expected,
                observed,
                "energy_core PostgreSQL/PostGIS read-only query",
                blocked_note=database_error or "database read unavailable",
            )
        )

    streaming_path = processed_streaming / "cleaned_data.csv"
    streaming = _collect_openelectricity_observations(streaming_path)
    streaming_blocked = "missing ignored local OpenElectricity materialization"
    source_revision = (
        "The submitted run selected the then-current operating roster; the "
        "2026-08-08 rerun used the same logic after facility statuses changed."
    )
    streaming_specs = (
        ("Historical materialization shape", [710_406, 13], "shape", source_revision),
        ("Historical facility count", 353, "facilities", source_revision),
        ("NEM region count", 5, "regions", None),
        (
            "Historical date window",
            ["2026-05-01T00:00:00+10:00", "2026-05-07T23:55:00+10:00"],
            "window",
            None,
        ),
        ("Publishing rows", 710_406, "publishing_rows", source_revision),
    )
    for name, expected, key, note in streaming_specs:
        observed = streaming.get(key) if streaming else None
        checkpoints.append(
            _checkpoint(
                "openelectricity",
                name,
                expected,
                observed,
                streaming_path.relative_to(project_root).as_posix(),
                difference_note=note,
                blocked_note=streaming_blocked,
            )
        )

    smoke_specs = (
        ("mqtt_streaming", "MQTT smoke count", 3, "mqtt_smoke_count"),
        (
            "interactive_dashboard",
            "Dashboard received messages",
            3,
            "dashboard_received_messages",
        ),
        (
            "interactive_dashboard",
            "Dashboard active markers",
            3,
            "dashboard_active_markers",
        ),
    )
    for stage, name, expected, key in smoke_specs:
        observed = smoke_evidence.get(key) if smoke_evidence else None
        checkpoints.append(
            _checkpoint(
                stage,
                name,
                expected,
                observed,
                "isolated public MQTT /smoke/ topic and local dashboard state",
                blocked_note=smoke_blocked_note,
            )
        )
    return tuple(checkpoints)


def _connect_publisher(settings: Settings, timeout_seconds: float = 10) -> Any:
    connected = threading.Event()
    outcome: dict[str, int | None] = {"reason_code": None}

    def on_connect(client, userdata, flags, reason_code, properties) -> None:
        outcome["reason_code"] = mqtt_reason_code_value(reason_code)
        connected.set()

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"energy-validation-publisher-{uuid.uuid4().hex[:10]}",
    )
    client.on_connect = on_connect
    result = client.connect(settings.mqtt_broker, settings.mqtt_port, 60)
    if result != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError(f"MQTT connect returned code {result}")
    client.loop_start()
    if not connected.wait(timeout_seconds):
        client.disconnect()
        client.loop_stop()
        raise TimeoutError("MQTT publisher connection acknowledgement timed out")
    if outcome["reason_code"] != 0:
        client.disconnect()
        client.loop_stop()
        raise ConnectionError("MQTT publisher connection was rejected")
    return client


def run_bounded_e2e_smoke(project_root: Path, settings: Settings) -> dict[str, int]:
    """Publish three unique facilities and verify receipt by the real dashboard."""

    csv_path = project_root / "data" / "processed" / "streaming" / "cleaned_data.csv"
    frame = pd.read_csv(csv_path, low_memory=False)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="raise")
    smoke_frame = (
        frame.sort_values(["timestamp", "facility_code"])
        .drop_duplicates("facility_code", keep="first")
        .head(3)
        .reset_index(drop=True)
    )
    if smoke_frame["facility_code"].nunique() != 3:
        raise RuntimeError("The bounded smoke requires three unique facilities")

    topic = f"{settings.mqtt_topic}/smoke/validation-{uuid.uuid4().hex[:12]}"
    engine = connect_project_database(settings)
    metadata = load_facility_metadata(engine)
    state = DashboardState(
        database_station_names=set(metadata["station_name_norm"].dropna())
    )
    dashboard = build_dashboard(
        state,
        {
            "broker": settings.mqtt_broker,
            "port": settings.mqtt_port,
            "keepalive": 60,
            "topic": topic,
        },
    )
    dashboard.database_engine = engine
    publisher = None
    try:
        dashboard.start_subscription(timeout_seconds=10)
        publisher = _connect_publisher(settings)
        published = publish_round(
            publisher,
            smoke_frame,
            topic,
            delay_seconds=0.1,
            max_messages=3,
        )
        deadline = time.monotonic() + 10
        while state.message_count < 3 and time.monotonic() < deadline:
            time.sleep(0.1)
        if state.message_count != 3:
            raise TimeoutError(
                f"Dashboard received {state.message_count} of 3 smoke messages"
            )
        dashboard.refresh_filter_options()
        dashboard.refresh_map()
        dashboard.update_status_boxes()
        active_markers = len(dashboard.marker_cluster.markers)
        if active_markers != 3:
            raise RuntimeError(
                f"Dashboard rendered {active_markers} of 3 expected markers"
            )
        return {
            "mqtt_smoke_count": int(published.published),
            "dashboard_received_messages": int(state.message_count),
            "dashboard_active_markers": int(active_markers),
        }
    finally:
        if publisher is not None:
            try:
                publisher.disconnect()
            finally:
                publisher.loop_stop()
        dashboard.stop_subscription()


def _notebook_result_from_output(
    project_root: Path, notebook: str, output_path: Path
) -> NotebookResult:
    document = nbformat.read(output_path, as_version=4)
    code_cells = [cell for cell in document.cells if cell.cell_type == "code"]
    errors = [
        output
        for cell in code_cells
        for output in cell.get("outputs", [])
        if output.output_type == "error"
    ]
    return NotebookResult(
        notebook=notebook,
        status="COMPLETED" if not errors else "FAILED",
        executed_code_cells=sum(cell.execution_count is not None for cell in code_cells),
        error_outputs=len(errors),
        output=output_path.relative_to(project_root).as_posix(),
        note=None if not errors else "executed notebook contains error output",
    )


def _drop_energy_core_facility_metadata_view_for_rebuild(
    settings: Settings,
) -> bool:
    """Remove only the known dependent view after dedicated-database verification."""

    engine = connect_project_database(settings)
    try:
        verify_project_connection(engine)
        with engine.begin() as connection:
            exists = connection.execute(
                text("SELECT to_regclass('energy_core.facility_metadata_mv')")
            ).scalar_one()
            if exists is None:
                return False
            connection.execute(
                text("DROP MATERIALIZED VIEW energy_core.facility_metadata_mv")
            )
        return True
    finally:
        engine.dispose()


def _restore_energy_core_facility_metadata_view_after_failed_rebuild(
    project_root: Path,
    settings: Settings,
) -> None:
    """Restore the project metadata view without masking a notebook failure."""

    engine = connect_project_database(settings)
    try:
        create_or_refresh_facility_metadata_view(
            engine,
            project_root / "sql" / "003_facility_metadata_view.sql",
        )
    finally:
        engine.dispose()


def run_finite_notebooks(
    project_root: Path,
    settings: Settings,
    *,
    allow_project_table_replacement: bool,
    run_publisher_smoke: bool,
) -> tuple[NotebookResult, ...]:
    """Execute notebooks to ignored outputs, gating the table-replacing notebook."""

    output_dir = project_root / "logs" / "validation_notebooks"
    output_dir.mkdir(parents=True, exist_ok=True)
    jupyter_root = project_root / "logs" / "validation_jupyter"
    environment = os.environ.copy()
    environment.update(
        {
            "JUPYTER_CONFIG_DIR": str(jupyter_root / "config"),
            "JUPYTER_DATA_DIR": str(jupyter_root / "data"),
            "JUPYTER_RUNTIME_DIR": str(jupyter_root / "runtime"),
            "IPYTHONDIR": str(jupyter_root / "ipython"),
            "MPLCONFIGDIR": str(jupyter_root / "matplotlib"),
            "ENERGY_PLATFORM_RUN_HISTORICAL_RETRIEVAL": "0",
            "ENERGY_PLATFORM_RUN_CONTINUOUS_REPLAY": "0",
            "ENERGY_PLATFORM_RUN_DASHBOARD_SUBSCRIBER": "0",
            "ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT": (
                "1" if allow_project_table_replacement else "0"
            ),
            "ENERGY_PLATFORM_RUN_MQTT_SMOKE": (
                "1" if run_publisher_smoke else "0"
            ),
        }
    )
    if run_publisher_smoke:
        environment["ENERGY_PLATFORM_MQTT_SMOKE_TOPIC"] = (
            f"{settings.mqtt_topic}/smoke/notebook-validation-{uuid.uuid4().hex[:10]}"
        )

    results: list[NotebookResult] = []
    for notebook in NOTEBOOK_ORDER:
        is_spatial_notebook = notebook.endswith(
            "03_spatial_energy_warehouse.ipynb"
        )
        if is_spatial_notebook and not allow_project_table_replacement:
            results.append(
                NotebookResult(
                    notebook=notebook,
                    status="APPROVAL REQUIRED",
                    executed_code_cells=0,
                    error_outputs=0,
                    output=None,
                    note=(
                        "explicit approval is required because this notebook replaces "
                        "the seven allowlisted project tables"
                    ),
                )
            )
            continue
        view_removed = False
        if is_spatial_notebook:
            input_dir = project_root / "data" / "processed" / "batch"
            missing_inputs = [
                input_dir / name
                for name in SPATIAL_NOTEBOOK_REQUIRED_INPUTS
                if not (input_dir / name).is_file()
            ]
            if missing_inputs:
                missing = ", ".join(path.name for path in missing_inputs)
                results.append(
                    NotebookResult(
                        notebook=notebook,
                        status="FAILED",
                        executed_code_cells=0,
                        error_outputs=1,
                        output=None,
                        note=f"required local batch inputs are missing: {missing}",
                    )
                )
                continue
            view_removed = _drop_energy_core_facility_metadata_view_for_rebuild(
                settings
            )
        source = project_root / notebook
        output_name = source.stem + ".executed.ipynb"
        command = [
            sys.executable,
            "-m",
            "jupyter",
            "nbconvert",
            "--to",
            "notebook",
            "--execute",
            str(source),
            "--output",
            output_name,
            "--output-dir",
            str(output_dir),
            "--ExecutePreprocessor.timeout=600",
        ]
        output_path = output_dir / output_name
        try:
            completed = subprocess.run(
                command,
                cwd=project_root,
                env=environment,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=900,
                check=False,
            )
            if completed.returncode == 0 and output_path.is_file():
                result = _notebook_result_from_output(
                    project_root, notebook, output_path
                )
            else:
                result = NotebookResult(
                    notebook=notebook,
                    status="FAILED",
                    executed_code_cells=0,
                    error_outputs=1,
                    output=(
                        output_path.relative_to(project_root).as_posix()
                        if output_path.is_file()
                        else None
                    ),
                    note=_last_nonempty_line(completed.stdout, completed.stderr),
                )
        except Exception as error:
            result = NotebookResult(
                notebook=notebook,
                status="FAILED",
                executed_code_cells=0,
                error_outputs=1,
                output=None,
                note=f"notebook execution failed ({type(error).__name__}: {error})",
            )
        if is_spatial_notebook and view_removed and result.status == "FAILED":
            try:
                _restore_energy_core_facility_metadata_view_after_failed_rebuild(
                    project_root, settings
                )
            except Exception as recovery_error:
                result = NotebookResult(
                    notebook=result.notebook,
                    status=result.status,
                    executed_code_cells=result.executed_code_cells,
                    error_outputs=result.error_outputs,
                    output=result.output,
                    note=(
                        f"{result.note}; metadata view recovery failed "
                        f"({type(recovery_error).__name__}: {recovery_error})"
                    ),
                )
        results.append(result)
    return tuple(results)


def blocked_notebook_results(note: str) -> tuple[NotebookResult, ...]:
    return tuple(
        NotebookResult(notebook, "NOT RUN", 0, 0, None, note)
        for notebook in NOTEBOOK_ORDER
    )


def _display(value: Any) -> str:
    if value is None:
        return "Not observed"
    if isinstance(value, (dict, list, tuple)):
        return "`" + json.dumps(value, ensure_ascii=False, sort_keys=True) + "`"
    return f"`{value}`"


def render_markdown_report(summary: ValidationSummary) -> str:
    """Render the public validation report without machine-local paths or secrets."""

    lines = [
        "# Validation Report",
        "",
        f"Project: `{summary.project}`",
        "",
        f"Generated: `{summary.generated_at}`",
        "",
        f"Mode: `{summary.mode}`",
        "",
        "The only checkpoint labels used are `MATCH`, `EXPLAINED DIFFERENCE`, "
        "and `BLOCKED BY MISSING ACCESS`. A blocked check is never reported as a pass.",
        "",
        "## Ordered focused-test stages",
        "",
        "| Stage | Status | Command | Result | Duration (s) |",
        "|---|---|---|---|---:|",
    ]
    for stage in summary.stages:
        command = " ".join(stage.command).replace("|", "\\|")
        detail = stage.detail.replace("|", "\\|")
        lines.append(
            f"| `{stage.name}` | {stage.status} | `{command}` | {detail} | "
            f"{stage.duration_seconds:.3f} |"
        )

    lines.extend(
        [
            "",
            "## Submitted-versus-observed checkpoints",
            "",
            "| Stage | Checkpoint | Expected | Observed | Classification | Note | Evidence |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for checkpoint in summary.checkpoints:
        note = (checkpoint.note or "-").replace("|", "\\|")
        evidence = checkpoint.evidence.replace("|", "\\|")
        lines.append(
            f"| `{checkpoint.stage}` | {checkpoint.name} | "
            f"{_display(checkpoint.expected)} | {_display(checkpoint.observed)} | "
            f"**{checkpoint.status}** | {note} | `{evidence}` |"
        )

    lines.extend(
        [
            "",
            "## Finite notebook execution",
            "",
            "| Notebook | Status | Executed code cells | Error outputs | Ignored output | Note |",
            "|---|---|---:|---:|---|---|",
        ]
    )
    for notebook in summary.notebooks:
        note = (notebook.note or "-").replace("|", "\\|")
        output = f"`{notebook.output}`" if notebook.output else "-"
        lines.append(
            f"| `{notebook.notebook}` | {notebook.status} | "
            f"{notebook.executed_code_cells} | {notebook.error_outputs} | {output} | {note} |"
        )

    counts = {
        MATCH: sum(item.status == MATCH for item in summary.checkpoints),
        EXPLAINED_DIFFERENCE: sum(
            item.status == EXPLAINED_DIFFERENCE for item in summary.checkpoints
        ),
        BLOCKED: sum(item.status == BLOCKED for item in summary.checkpoints),
    }
    lines.extend(
        [
            "",
            "## Reconciliation summary",
            "",
            f"- MATCH: {counts[MATCH]}",
            f"- EXPLAINED DIFFERENCE: {counts[EXPLAINED_DIFFERENCE]}",
            f"- BLOCKED BY MISSING ACCESS: {counts[BLOCKED]}",
            "",
            "OpenElectricity row/facility differences are attributable to the "
            "submitted current-operating-roster selection being rerun after source "
            "status changes. No rows were fabricated to force the historical checkpoint.",
            "",
        ]
    )
    return "\n".join(lines)


def write_validation_outputs(
    summary: ValidationSummary, json_path: Path, report_path: Path
) -> None:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(asdict(summary), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    report_path.write_text(render_markdown_report(summary), encoding="utf-8")


def _validation_output_paths(
    project_root: Path,
    summary: ValidationSummary,
    *,
    failed: bool,
) -> tuple[Path, Path]:
    if failed:
        generated_at = datetime.fromisoformat(summary.generated_at)
        run_directory = (
            project_root
            / "logs"
            / "validation_failed"
            / (
                generated_at.strftime("%Y%m%dT%H%M%SZ")
                + f"-{uuid.uuid4().hex[:12]}"
            )
        )
    else:
        run_directory = project_root / "docs"
    return (
        run_directory / "validation_summary.json",
        run_directory / "validation_report.md",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--network-smoke",
        action="store_true",
        help="run one bounded three-message public MQTT dashboard smoke",
    )
    parser.add_argument(
        "--execute-notebooks",
        action="store_true",
        help="execute finite notebooks to ignored logs/validation_notebooks outputs",
    )
    parser.add_argument(
        "--allow-project-table-replacement",
        action="store_true",
        help="allow Notebook 03 to replace only the seven allowlisted project tables",
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="collect checkpoints without rerunning the ordered focused test stages",
    )
    return parser


def _run_validation(args, project_root: Path, settings: Settings) -> int:
    stages = () if args.skip_tests else run_test_stages(project_root)
    smoke_evidence: dict[str, int] | None = None
    smoke_note = "bounded network smoke was not enabled"
    if args.network_smoke:
        started = time.monotonic()
        try:
            smoke_evidence = run_bounded_e2e_smoke(project_root, settings)
            stages += (
                StageResult(
                    "bounded_e2e_smoke",
                    ("python", "scripts/run_validation.py", "--network-smoke"),
                    "COMPLETED",
                    0,
                    round(time.monotonic() - started, 3),
                    "3 messages received and 3 active markers",
                ),
            )
        except Exception as error:
            smoke_note = f"bounded network smoke unavailable ({type(error).__name__})"
            stages += (
                StageResult(
                    "bounded_e2e_smoke",
                    ("python", "scripts/run_validation.py", "--network-smoke"),
                    "FAILED",
                    1,
                    round(time.monotonic() - started, 3),
                    smoke_note,
                ),
            )
    else:
        stages += (
            StageResult(
                "bounded_e2e_smoke",
                ("python", "scripts/run_validation.py", "--network-smoke"),
                BLOCKED,
                None,
                0.0,
                smoke_note,
            ),
        )

    if args.execute_notebooks:
        notebooks = run_finite_notebooks(
            project_root,
            settings,
            allow_project_table_replacement=args.allow_project_table_replacement,
            run_publisher_smoke=args.network_smoke,
        )
    else:
        notebooks = blocked_notebook_results(
            "notebook execution was not enabled for this validation run"
        )
    if not args.skip_tests:
        stages += (run_full_suite_stage(project_root),)

    checkpoints = collect_checkpoints(
        project_root,
        settings,
        smoke_evidence=smoke_evidence,
        smoke_blocked_note=smoke_note,
    )

    mode_parts = ["focused-tests"]
    if args.network_smoke:
        mode_parts.append("bounded-network-smoke")
    if args.execute_notebooks:
        mode_parts.append("finite-notebooks")
    summary = ValidationSummary(
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        project=PROJECT_NAME,
        mode=" + ".join(mode_parts),
        stages=stages,
        checkpoints=checkpoints,
        notebooks=notebooks,
    )
    failed = any(stage.status == "FAILED" for stage in stages) or any(
        notebook.status == "FAILED" for notebook in notebooks
    )
    json_path, report_path = _validation_output_paths(
        project_root,
        summary,
        failed=failed,
    )
    write_validation_outputs(summary, json_path, report_path)
    print(
        json.dumps(
            {
                "mode": summary.mode,
                "stages": len(stages),
                "checkpoints": len(checkpoints),
                "match": sum(item.status == MATCH for item in checkpoints),
                "explained_difference": sum(
                    item.status == EXPLAINED_DIFFERENCE for item in checkpoints
                ),
                "blocked": sum(item.status == BLOCKED for item in checkpoints),
                "failed": failed,
            },
            sort_keys=True,
        )
    )
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    project_root = Path(__file__).resolve().parents[1]
    settings = Settings.from_env(project_root / ".env")
    with validation_run_lock(settings):
        return _run_validation(args, project_root, settings)


if __name__ == "__main__":
    raise SystemExit(main())
