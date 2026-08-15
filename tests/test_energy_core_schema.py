from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import pandas as pd
from sqlalchemy import text

import australian_energy.batch.database as database
from australian_energy.batch.database import (
    DatabaseSafetyError,
    add_energy_core_geometry,
    assert_project_database,
    energy_core_table_summary,
    build_connection_url,
    connect_project_database,
    create_or_refresh_facility_metadata_view,
    create_project_database,
    nearest_facility_distances,
    prepare_dataframe_for_postgresql,
    replace_dataframe,
    verify_postgis,
    verify_project_connection,
)
from australian_energy.config import PROJECT_DATABASE_NAME, Settings


def test_energy_core_sql_contract_uses_only_the_portfolio_schema() -> None:
    project_root = Path(__file__).resolve().parents[1]
    schema_sql = (
        project_root / "sql" / "001_energy_core_schema.sql"
    ).read_text(encoding="utf-8")
    view_sql = (
        project_root / "sql" / "003_facility_metadata_view.sql"
    ).read_text(encoding="utf-8")

    assert "CREATE SCHEMA IF NOT EXISTS energy_core" in schema_sql
    assert "energy_core.facility_metadata_mv" in view_sql
    assert "CREATE MATERIALIZED VIEW IF NOT EXISTS energy_core.facility_metadata_mv" in view_sql


def valid_settings() -> Settings:
    return Settings(
        postgres_host="localhost",
        postgres_port=5432,
        postgres_db=PROJECT_DATABASE_NAME,
        postgres_user="postgres",
        postgres_password="local-test-secret",
    )


def configured_database_settings() -> Settings:
    try:
        return Settings.from_env()
    except ValueError as error:
        if "POSTGRES_PASSWORD" in str(error):
            pytest.skip(
                "database integration blocked: configure POSTGRES_PASSWORD in .env"
            )
        raise


def test_rebuild_rejects_non_project_database() -> None:
    settings = replace(valid_settings(), postgres_db="postgres")

    with pytest.raises(DatabaseSafetyError, match="australian_energy_portfolio"):
        assert_project_database(settings)


def test_connection_url_does_not_render_the_password() -> None:
    url = build_connection_url(valid_settings())

    rendered = str(url)
    assert "local-test-secret" not in rendered
    assert PROJECT_DATABASE_NAME in rendered


def test_database_creation_rejects_a_non_project_target_before_connecting() -> None:
    settings = replace(valid_settings(), postgres_db="other_database")

    with pytest.raises(DatabaseSafetyError, match="australian_energy_portfolio"):
        create_project_database(settings)


@pytest.mark.parametrize(
    ("schema", "table"),
    [
        ("public", "std_nger"),
        ("archive", "unrelated_table"),
    ],
)
def test_dataframe_replacement_rejects_targets_outside_the_allowlist(
    schema: str, table: str
) -> None:
    frame = pd.DataFrame({"value": [1]})

    with pytest.raises(DatabaseSafetyError, match="replacement target"):
        replace_dataframe(object(), schema, table, frame)


def test_postgresql_column_shortening_is_explicit_and_collision_safe() -> None:
    long_column = "a" * 70
    frame = pd.DataFrame({long_column: [1], "short": [2]})

    result = prepare_dataframe_for_postgresql(frame)

    assert result.columns.tolist() == ["a" * 63, "short"]
    assert frame.columns.tolist() == [long_column, "short"]

    colliding = pd.DataFrame(columns=["b" * 63 + "x", "b" * 63 + "y"])
    with pytest.raises(DatabaseSafetyError, match="collision"):
        prepare_dataframe_for_postgresql(colliding)


@pytest.mark.database
def test_project_database_schema_and_postgis_are_available() -> None:
    engine = connect_project_database(configured_database_settings())
    try:
        assert verify_project_connection(engine) == PROJECT_DATABASE_NAME
        assert verify_postgis(engine).startswith("3.6")
        with engine.connect() as connection:
            schema_exists = connection.execute(
                text(
                    "SELECT EXISTS ("
                    "SELECT 1 FROM information_schema.schemata "
                    "WHERE schema_name = 'energy_core'"
                    ")"
                )
            ).scalar_one()
            point = connection.execute(
                text(
                    "SELECT ST_AsText("
                    "ST_SetSRID(ST_MakePoint(151.2093, -33.8688), 4326)"
                    ")"
                )
            ).scalar_one()
        assert schema_exists is True
        assert point == "POINT(151.2093 -33.8688)"
    finally:
        engine.dispose()


@pytest.mark.database
@pytest.mark.baseline
def test_persisted_energy_core_spatial_and_view_contracts() -> None:
    engine = connect_project_database(configured_database_settings())
    try:
        summary = energy_core_table_summary(engine)
        if "final_integrated" not in summary["table_name"].tolist():
            pytest.skip("Energy core tables have not been persisted yet")

        final = summary.set_index("table_name").loc["final_integrated"]
        assert final["row_count"] == 4_913
        assert final["column_count"] == 155
        assert final["geometry_count"] == 4_913

        with engine.connect() as connection:
            view_columns = connection.execute(
                text(
                    "SELECT attribute.attname "
                    "FROM pg_attribute AS attribute "
                    "JOIN pg_class AS relation "
                    "ON relation.oid = attribute.attrelid "
                    "JOIN pg_namespace AS namespace "
                    "ON namespace.oid = relation.relnamespace "
                    "WHERE namespace.nspname = 'energy_core' "
                    "AND relation.relname = 'facility_metadata_mv' "
                    "AND attribute.attnum > 0 AND NOT attribute.attisdropped "
                    "ORDER BY attribute.attnum"
                )
            ).scalars().all()
        assert view_columns == [
            "station_name",
            "state",
            "lat",
            "lon",
            "fuel_source",
            "capacity_mw",
        ]

        distances = nearest_facility_distances(engine, 151.2093, -33.8688, limit=5)
        assert len(distances) == 5
        assert distances["dist_km"].notna().all()
        assert (distances["dist_km"] >= 0).all()
    finally:
        engine.dispose()


def test_database_mutation_helpers_are_project_scoped() -> None:
    with pytest.raises(DatabaseSafetyError):
        add_energy_core_geometry(object(), tables={"outside": ("lon", "lat")})
    with pytest.raises(FileNotFoundError):
        create_or_refresh_facility_metadata_view(object(), Path("missing.sql"))


@pytest.mark.parametrize("existing", [True, False])
def test_view_dependency_helper_targets_only_the_exact_project_view(
    monkeypatch, existing
) -> None:
    assert hasattr(database, "drop_facility_metadata_view_for_rebuild")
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
        def begin(self):
            return Transaction()

    engine = Engine()
    verified: list[object] = []
    monkeypatch.setattr(database, "verify_project_connection", verified.append)

    removed = database.drop_facility_metadata_view_for_rebuild(engine)

    assert removed is existing
    assert verified == [engine]
    assert statements[0] == "SELECT to_regclass('energy_core.facility_metadata_mv')"
    assert statements[1:] == (
        ["DROP MATERIALIZED VIEW energy_core.facility_metadata_mv"]
        if existing
        else []
    )
