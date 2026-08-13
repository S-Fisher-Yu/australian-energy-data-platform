from __future__ import annotations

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
    monkeypatch.setattr(validation.subprocess, "run", run_notebook)

    results = validation.run_finite_notebooks(
        tmp_path,
        object(),
        allow_project_table_replacement=True,
        run_publisher_smoke=False,
    )

    assert captured_environment["ENERGY_PLATFORM_ALLOW_TABLE_REPLACEMENT"] == "1"
    assert results[0].status == "COMPLETED"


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
