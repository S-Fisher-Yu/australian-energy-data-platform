from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
from types import SimpleNamespace

import nbformat
import pytest

from scripts.run_validation import (
    BLOCKED,
    EXPLAINED_DIFFERENCE,
    MATCH,
    NOTEBOOK_ORDER,
    PROJECT_NAME,
    TEST_STAGE_SPECS,
    Checkpoint,
    StageResult,
    ValidationSummary,
    classify_checkpoint,
    render_markdown_report,
    write_validation_outputs,
)


def test_validation_stages_follow_the_approved_order() -> None:
    assert [stage.name for stage in TEST_STAGE_SPECS] == [
        "configuration",
        "batch_abs",
        "batch_facilities",
        "spatial_warehouse",
        "postgresql_postgis",
        "openelectricity",
        "mqtt_streaming",
        "interactive_dashboard",
    ]


def test_test_stage_subprocess_uses_project_scoped_pytest_temp(
    monkeypatch, tmp_path
) -> None:
    import scripts.run_validation as validation

    calls: list[list[str]] = []

    def run_tests(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="1 passed", stderr="")

    monkeypatch.setattr(
        validation,
        "TEST_STAGE_SPECS",
        (validation.TestStageSpec("configuration", "tests/test_config.py"),),
    )
    monkeypatch.setattr(validation.subprocess, "run", run_tests)

    result = validation.run_test_stages(tmp_path)

    expected_temp = tmp_path / "logs" / "validation_pytest" / "configuration"
    assert calls == [
        [
            validation.sys.executable,
            "-m",
            "pytest",
            "tests/test_config.py",
            "-q",
            f"--basetemp={expected_temp}",
            "-p",
            "no:cacheprovider",
        ]
    ]
    assert result[0].command == (
        "python",
        "-m",
        "pytest",
        "tests/test_config.py",
        "-q",
    )


def test_full_suite_subprocess_uses_project_scoped_pytest_temp(
    monkeypatch, tmp_path
) -> None:
    import scripts.run_validation as validation

    calls: list[list[str]] = []

    def run_tests(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout="1 passed", stderr="")

    monkeypatch.setattr(validation.subprocess, "run", run_tests)

    result = validation.run_full_suite_stage(tmp_path)

    expected_temp = (
        tmp_path / "logs" / "validation_pytest" / "post_rebuild_full_suite"
    )
    assert calls == [
        [
            validation.sys.executable,
            "-m",
            "pytest",
            "tests",
            "-q",
            f"--basetemp={expected_temp}",
            "-p",
            "no:cacheprovider",
        ]
    ]
    assert result.command == ("python", "-m", "pytest", "tests", "-q")


def test_validation_advisory_lock_unlocks_when_the_body_fails(
    monkeypatch,
) -> None:
    import scripts.run_validation as validation

    statements: list[tuple[str, dict[str, int]]] = []

    class Result:
        def __init__(self, value):
            self.value = value

        def scalar_one(self):
            return self.value

    class Connection:
        closed = False

        def execute(self, statement, parameters):
            sql = str(statement)
            statements.append((sql, parameters))
            return Result("pg_try_advisory_lock" in sql)

        def close(self):
            self.closed = True

    class Engine:
        disposed = False

        def __init__(self):
            self.connection = Connection()

        def connect(self):
            return self.connection

        def dispose(self):
            self.disposed = True

    engine = Engine()
    verified: list[object] = []
    monkeypatch.setattr(validation, "connect_project_database", lambda settings: engine)
    monkeypatch.setattr(validation, "verify_project_connection", verified.append)

    with pytest.raises(ValueError, match="body failed"):
        with validation.validation_run_lock(object()):
            raise ValueError("body failed")

    assert verified == [engine]
    assert [sql for sql, _ in statements] == [
        "SELECT pg_try_advisory_lock(:lock_key)",
        "SELECT pg_advisory_unlock(:lock_key)",
    ]
    assert statements[0][1] == statements[1][1]
    assert engine.connection.closed is True
    assert engine.disposed is True


def test_validation_advisory_lock_denies_a_concurrent_run(monkeypatch) -> None:
    import scripts.run_validation as validation

    statements: list[str] = []

    class Result:
        def scalar_one(self):
            return False

    class Connection:
        closed = False

        def execute(self, statement, parameters):
            statements.append(str(statement))
            return Result()

        def close(self):
            self.closed = True

    class Engine:
        disposed = False

        def __init__(self):
            self.connection = Connection()

        def connect(self):
            return self.connection

        def dispose(self):
            self.disposed = True

    engine = Engine()
    monkeypatch.setattr(validation, "connect_project_database", lambda settings: engine)
    monkeypatch.setattr(validation, "verify_project_connection", lambda engine: None)

    with pytest.raises(RuntimeError, match="validation run is already active"):
        with validation.validation_run_lock(object()):
            raise AssertionError("concurrent run entered the protected body")

    assert statements == ["SELECT pg_try_advisory_lock(:lock_key)"]
    assert engine.connection.closed is True
    assert engine.disposed is True


def test_failed_validation_output_directories_have_collision_safe_suffixes(
    tmp_path,
) -> None:
    import scripts.run_validation as validation

    summary = ValidationSummary(
        generated_at="2026-08-08T00:00:00+00:00",
        project=PROJECT_NAME,
        mode="focused-tests",
        stages=(),
        checkpoints=(),
        notebooks=(),
    )

    first = validation._validation_output_paths(tmp_path, summary, failed=True)
    second = validation._validation_output_paths(tmp_path, summary, failed=True)

    assert first[0].parent != second[0].parent
    assert first[0].parent.name.startswith("20260808T000000Z-")
    assert second[0].parent.name.startswith("20260808T000000Z-")


def test_validation_uses_the_portfolio_identity_and_notebook_paths() -> None:
    assert PROJECT_NAME == "Australian Energy Data Platform"
    assert NOTEBOOK_ORDER == (
        "notebooks/batch/01_abs_business_data.ipynb",
        "notebooks/batch/02_emissions_and_power_stations.ipynb",
        "notebooks/batch/03_spatial_energy_warehouse.ipynb",
        "notebooks/streaming/04_openelectricity_stream.ipynb",
        "notebooks/streaming/05_interactive_energy_dashboard.ipynb",
    )


def test_checkpoint_classification_uses_only_approved_labels() -> None:
    assert classify_checkpoint(10, 10) == (MATCH, None)
    assert classify_checkpoint(10, 9, difference_note="source revision") == (
        EXPLAINED_DIFFERENCE,
        "source revision",
    )
    assert classify_checkpoint(
        10, None, blocked_note="network smoke was not enabled"
    ) == (BLOCKED, "network smoke was not enabled")


def test_checkpoint_difference_requires_an_explanation() -> None:
    try:
        classify_checkpoint(10, 9)
    except ValueError as error:
        assert "difference_note" in str(error)
    else:
        raise AssertionError("an unexplained mismatch must be rejected")


def test_report_never_describes_a_blocked_check_as_passed(tmp_path) -> None:
    summary = ValidationSummary(
        generated_at="2026-08-08T00:00:00+00:00",
        project="Australian Energy Data Platform",
        mode="offline",
        stages=(
            StageResult(
                name="configuration",
                command=("python", "-m", "pytest"),
                status="COMPLETED",
                return_code=0,
                duration_seconds=0.1,
                detail="1 passed",
            ),
        ),
        checkpoints=(
            Checkpoint(
                stage="interactive_dashboard",
                name="MQTT smoke count",
                expected=3,
                observed=None,
                status=BLOCKED,
                note="network smoke was not enabled",
                evidence="explicit --network-smoke run",
            ),
        ),
        notebooks=(),
    )

    report = render_markdown_report(summary)

    assert "Australian Energy Data Platform" in report
    assert "BLOCKED BY MISSING ACCESS" in report
    assert "network smoke was not enabled" in report
    assert "PASS" not in report

    json_path = tmp_path / "summary.json"
    report_path = tmp_path / "report.md"
    write_validation_outputs(summary, json_path, report_path)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["checkpoints"][0]["status"] == BLOCKED
    assert report_path.read_text(encoding="utf-8") == report


def test_failed_validation_preserves_public_snapshot_and_writes_ignored_evidence(
    monkeypatch, tmp_path
) -> None:
    import scripts.run_validation as validation

    project_root = tmp_path / "project"
    (project_root / "scripts").mkdir(parents=True)
    docs_dir = project_root / "docs"
    docs_dir.mkdir()
    public_report = docs_dir / "validation_report.md"
    public_summary = docs_dir / "validation_summary.json"
    public_report.write_text("last successful report", encoding="utf-8")
    public_summary.write_text('{"status": "last successful"}\n', encoding="utf-8")
    failed_stage = StageResult(
        name="configuration",
        command=("python", "-m", "pytest"),
        status="FAILED",
        return_code=1,
        duration_seconds=0.1,
        detail="test failed",
    )
    completed_stage = StageResult(
        name="post_rebuild_full_suite",
        command=("python", "-m", "pytest", "tests", "-q"),
        status="COMPLETED",
        return_code=0,
        duration_seconds=0.1,
        detail="1 passed",
    )

    @contextmanager
    def unlocked(settings):
        yield

    monkeypatch.setattr(
        validation,
        "__file__",
        str(project_root / "scripts" / "run_validation.py"),
    )
    monkeypatch.setattr(
        validation.Settings,
        "from_env",
        classmethod(lambda cls, path: object()),
    )
    monkeypatch.setattr(validation, "validation_run_lock", unlocked)
    monkeypatch.setattr(validation, "run_test_stages", lambda root: (failed_stage,))
    monkeypatch.setattr(
        validation, "run_full_suite_stage", lambda root: completed_stage
    )
    monkeypatch.setattr(
        validation,
        "collect_checkpoints",
        lambda root, settings, **kwargs: (),
    )

    return_code = validation.main([])

    assert return_code == 1
    assert public_report.read_text(encoding="utf-8") == "last successful report"
    assert public_summary.read_text(encoding="utf-8") == (
        '{"status": "last successful"}\n'
    )
    failed_root = project_root / "logs" / "validation_failed"
    runs = list(failed_root.iterdir())
    assert len(runs) == 1
    failed_payload = json.loads(
        (runs[0] / "validation_summary.json").read_text(encoding="utf-8")
    )
    assert failed_payload["stages"][0]["status"] == "FAILED"
    assert (runs[0] / "validation_report.md").is_file()


def test_main_holds_the_validation_lock_through_output_rendering(
    monkeypatch, tmp_path
) -> None:
    import scripts.run_validation as validation

    project_root = tmp_path / "project"
    (project_root / "scripts").mkdir(parents=True)
    events: list[str] = []
    completed_stage = StageResult(
        name="configuration",
        command=("python", "-m", "pytest"),
        status="COMPLETED",
        return_code=0,
        duration_seconds=0.1,
        detail="1 passed",
    )

    @contextmanager
    def validation_lock(settings):
        events.append("lock-enter")
        yield
        events.append("lock-exit")

    monkeypatch.setattr(
        validation,
        "__file__",
        str(project_root / "scripts" / "run_validation.py"),
    )
    monkeypatch.setattr(
        validation.Settings,
        "from_env",
        classmethod(lambda cls, path: object()),
    )
    monkeypatch.setattr(
        validation, "validation_run_lock", validation_lock, raising=False
    )
    monkeypatch.setattr(
        validation,
        "run_test_stages",
        lambda root: events.append("focused-tests") or (completed_stage,),
    )
    monkeypatch.setattr(
        validation,
        "run_full_suite_stage",
        lambda root: events.append("full-suite") or completed_stage,
    )
    monkeypatch.setattr(
        validation,
        "collect_checkpoints",
        lambda root, settings, **kwargs: (),
    )
    monkeypatch.setattr(
        validation,
        "write_validation_outputs",
        lambda *args: events.append("write-outputs"),
    )

    assert validation.main([]) == 0
    assert events == [
        "lock-enter",
        "focused-tests",
        "full-suite",
        "write-outputs",
        "lock-exit",
    ]


def test_public_notebooks_do_not_embed_user_specific_paths() -> None:
    project_root = Path(__file__).resolve().parents[1]
    notebooks = sorted((project_root / "notebooks").glob("**/*.ipynb"))
    public_notebooks = [
        path for path in notebooks if ".ipynb_checkpoints" not in path.parts
    ]

    assert len(public_notebooks) == 5
    forbidden_fragments = ("C:\\Users\\", "F:\\CodexProjects\\", "/Users/", "/home/")
    for notebook in public_notebooks:
        serialized = notebook.read_text(encoding="utf-8").replace("\\\\", "\\")
        assert not any(fragment in serialized for fragment in forbidden_fragments), (
            f"{notebook.relative_to(project_root)} embeds a user-specific path"
        )


def test_approved_spatial_notebook_receives_the_replacement_flag(
    monkeypatch, tmp_path
) -> None:
    import scripts.run_validation as validation

    notebook = "notebooks/batch/03_spatial_energy_warehouse.ipynb"
    captured_environment: dict[str, str] = {}
    restored: list[tuple[Path, object]] = []
    data_dir = tmp_path / "data" / "processed" / "batch"
    data_dir.mkdir(parents=True)
    for name in (
        "NGER_FINAL.csv",
        "PS_FINAL.csv",
        "abs_table1_cleaned.csv",
        "abs_table2_cleaned.csv",
    ):
        (data_dir / name).write_text("fixture", encoding="utf-8")

    def run_notebook(command, **kwargs):
        captured_environment.update(kwargs["env"])
        output_name = command[command.index("--output") + 1]
        output_dir = Path(command[command.index("--output-dir") + 1])
        nbformat.write(nbformat.v4.new_notebook(), output_dir / output_name)
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(validation, "NOTEBOOK_ORDER", (notebook,))
    monkeypatch.setattr(
        validation,
        "_drop_energy_core_facility_metadata_view_for_rebuild",
        lambda settings: True,
    )
    monkeypatch.setattr(
        validation,
        "_restore_energy_core_facility_metadata_view_after_failed_rebuild",
        lambda root, settings: restored.append((root, settings)),
    )
    monkeypatch.setattr(validation.subprocess, "run", run_notebook)

    results = validation.run_finite_notebooks(
        tmp_path,
        object(),
        allow_project_table_replacement=True,
        run_publisher_smoke=False,
    )

    assert captured_environment["ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT"] == "1"
    assert results[0].status == "COMPLETED"
    assert restored == []


@pytest.mark.parametrize(
    "missing_name",
    (
        "NGER_FINAL.csv",
        "PS_FINAL.csv",
        "abs_table1_cleaned.csv",
        "abs_table2_cleaned.csv",
    ),
)
def test_each_missing_spatial_input_prevents_the_metadata_view_drop(
    monkeypatch, tmp_path, missing_name
) -> None:
    import scripts.run_validation as validation

    notebook = "notebooks/batch/03_spatial_energy_warehouse.ipynb"
    drops: list[object] = []
    data_dir = tmp_path / "data" / "processed" / "batch"
    data_dir.mkdir(parents=True)
    for name in (
        "NGER_FINAL.csv",
        "PS_FINAL.csv",
        "abs_table1_cleaned.csv",
        "abs_table2_cleaned.csv",
    ):
        if name != missing_name:
            (data_dir / name).write_text("fixture", encoding="utf-8")

    monkeypatch.setattr(validation, "NOTEBOOK_ORDER", (notebook,))
    monkeypatch.setattr(
        validation,
        "_drop_energy_core_facility_metadata_view_for_rebuild",
        lambda settings: drops.append(settings),
    )
    monkeypatch.setattr(
        validation.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="notebook should not run"
        ),
    )

    results = validation.run_finite_notebooks(
        tmp_path,
        object(),
        allow_project_table_replacement=True,
        run_publisher_smoke=False,
    )

    assert drops == []
    assert results[0].status == "FAILED"
    assert missing_name in results[0].note


def test_failed_spatial_notebook_restores_the_dropped_metadata_view(
    monkeypatch, tmp_path
) -> None:
    import scripts.run_validation as validation

    notebook = "notebooks/batch/03_spatial_energy_warehouse.ipynb"
    data_dir = tmp_path / "data" / "processed" / "batch"
    data_dir.mkdir(parents=True)
    for name in (
        "NGER_FINAL.csv",
        "PS_FINAL.csv",
        "abs_table1_cleaned.csv",
        "abs_table2_cleaned.csv",
    ):
        (data_dir / name).write_text("fixture", encoding="utf-8")
    settings = object()
    restored: list[tuple[Path, object]] = []

    monkeypatch.setattr(validation, "NOTEBOOK_ORDER", (notebook,))
    monkeypatch.setattr(
        validation,
        "_drop_energy_core_facility_metadata_view_for_rebuild",
        lambda configured: True,
    )
    monkeypatch.setattr(
        validation,
        "_restore_energy_core_facility_metadata_view_after_failed_rebuild",
        lambda root, configured: restored.append((root, configured)),
        raising=False,
    )
    monkeypatch.setattr(
        validation.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="notebook failed"
        ),
    )

    results = validation.run_finite_notebooks(
        tmp_path,
        settings,
        allow_project_table_replacement=True,
        run_publisher_smoke=False,
    )

    assert results[0].status == "FAILED"
    assert results[0].note == "notebook failed"
    assert restored == [(tmp_path, settings)]


def test_failed_spatial_notebook_reports_metadata_view_recovery_failure(
    monkeypatch, tmp_path
) -> None:
    import scripts.run_validation as validation

    notebook = "notebooks/batch/03_spatial_energy_warehouse.ipynb"
    data_dir = tmp_path / "data" / "processed" / "batch"
    data_dir.mkdir(parents=True)
    for name in (
        "NGER_FINAL.csv",
        "PS_FINAL.csv",
        "abs_table1_cleaned.csv",
        "abs_table2_cleaned.csv",
    ):
        (data_dir / name).write_text("fixture", encoding="utf-8")

    def fail_recovery(root, configured):
        raise RuntimeError("recovery broke")

    monkeypatch.setattr(validation, "NOTEBOOK_ORDER", (notebook,))
    monkeypatch.setattr(
        validation,
        "_drop_energy_core_facility_metadata_view_for_rebuild",
        lambda configured: True,
    )
    monkeypatch.setattr(
        validation,
        "_restore_energy_core_facility_metadata_view_after_failed_rebuild",
        fail_recovery,
        raising=False,
    )
    monkeypatch.setattr(
        validation.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="notebook failed"
        ),
    )

    result = validation.run_finite_notebooks(
        tmp_path,
        object(),
        allow_project_table_replacement=True,
        run_publisher_smoke=False,
    )[0]

    assert result.status == "FAILED"
    assert "notebook failed" in result.note
    assert "metadata view recovery failed (RuntimeError: recovery broke)" in result.note


@pytest.mark.parametrize("existing", [True, False])
def test_controlled_rebuild_drops_only_the_known_materialized_view(
    monkeypatch, existing
) -> None:
    import scripts.run_validation as validation

    statements: list[str] = []

    class ScalarResult:
        def scalar_one(self):
            return "energy_core.facility_metadata_mv" if existing else None

    class Connection:
        def execute(self, statement):
            statements.append(str(statement))
            return ScalarResult()

    class Transaction:
        def __enter__(self):
            return Connection()

        def __exit__(self, exc_type, exc, traceback):
            return False

    class Engine:
        disposed = False

        def begin(self):
            return Transaction()

        def dispose(self):
            self.disposed = True

    engine = Engine()
    verified: list[object] = []
    monkeypatch.setattr(validation, "connect_project_database", lambda settings: engine)
    monkeypatch.setattr(validation, "verify_project_connection", verified.append)

    removed = validation._drop_energy_core_facility_metadata_view_for_rebuild(
        object()
    )

    assert removed is existing
    assert verified == [engine]
    assert statements[0] == "SELECT to_regclass('energy_core.facility_metadata_mv')"
    assert statements[1:] == (
        ["DROP MATERIALIZED VIEW energy_core.facility_metadata_mv"]
        if existing
        else []
    )
    assert engine.disposed is True
