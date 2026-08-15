"""PostgreSQL/PostGIS persistence with project-scoped safety checks."""

from __future__ import annotations

from collections.abc import Iterator
import math
from pathlib import Path
from typing import Mapping

import pandas as pd
from sqlalchemy import URL, Engine, create_engine, text

from australian_energy.config import PROJECT_DATABASE_NAME, Settings


ENERGY_CORE_SCHEMA = "energy_core"
ALLOWED_REPLACEMENT_TABLES = frozenset(
    {
        "std_nger",
        "std_ps",
        "std_abs1_states",
        "std_abs2_states",
        "int_nger_ps",
        "abs2_state_agg",
        "final_integrated",
    }
)

DEFAULT_GEOMETRY_TABLES = {
    "std_nger": ("lon", "lat"),
    "std_ps": ("lon", "lat"),
    "int_nger_ps": ("COALESCE(lon, ps_lon)", "COALESCE(lat, ps_lat)"),
    "final_integrated": ("COALESCE(lon, ps_lon)", "COALESCE(lat, ps_lat)"),
}


class DatabaseSafetyError(RuntimeError):
    """Raised before a database operation can escape the project boundary."""


def assert_project_database(settings: Settings) -> None:
    """Reject settings that do not target the dedicated project database."""

    if settings.postgres_db != PROJECT_DATABASE_NAME:
        raise DatabaseSafetyError(
            f"Database operations require {PROJECT_DATABASE_NAME!r}; "
            "the configured target was rejected"
        )


def build_connection_url(settings: Settings, *, database: str | None = None) -> URL:
    """Build a SQLAlchemy URL whose normal string form redacts the password."""

    target_database = database or settings.postgres_db
    if target_database not in {PROJECT_DATABASE_NAME, "postgres"}:
        raise DatabaseSafetyError("Unsupported PostgreSQL connection target")
    return URL.create(
        drivername="postgresql+psycopg2",
        username=settings.postgres_user,
        password=settings.postgres_password,
        host=settings.postgres_host,
        port=settings.postgres_port,
        database=target_database,
    )


def connect_project_database(settings: Settings) -> Engine:
    """Create an engine for the dedicated project database without logging its URL."""

    assert_project_database(settings)
    return create_engine(
        build_connection_url(settings),
        pool_pre_ping=True,
        future=True,
    )


def create_project_database(settings: Settings) -> bool:
    """Create the dedicated database if absent; never drop or replace a database."""

    assert_project_database(settings)
    admin_engine = create_engine(
        build_connection_url(settings, database="postgres"),
        isolation_level="AUTOCOMMIT",
        pool_pre_ping=True,
        future=True,
    )
    try:
        with admin_engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :database_name"),
                {"database_name": PROJECT_DATABASE_NAME},
            ).scalar_one_or_none()
            if exists is not None:
                return False
            connection.execute(text(f"CREATE DATABASE {PROJECT_DATABASE_NAME}"))
            return True
    finally:
        admin_engine.dispose()


def verify_project_connection(engine: Engine) -> str:
    """Verify the live connection before any project-scoped mutation."""

    with engine.connect() as connection:
        database_name = connection.execute(text("SELECT current_database()"))
        observed = database_name.scalar_one()
    if observed != PROJECT_DATABASE_NAME:
        raise DatabaseSafetyError(
            f"Connected database must be {PROJECT_DATABASE_NAME!r}; operation rejected"
        )
    return observed


def verify_postgis(engine: Engine) -> str:
    """Return the installed PostGIS version after verifying the database target."""

    verify_project_connection(engine)
    with engine.connect() as connection:
        result = connection.execute(text("SELECT PostGIS_Version()"))
        return str(result.scalar_one())


def _iter_sql_statements(path: Path) -> Iterator[str]:
    for statement in path.read_text(encoding="utf-8").split(";"):
        stripped = statement.strip()
        if stripped:
            yield stripped


def initialize_energy_core_database(engine: Engine, sql_directory: Path) -> None:
    """Apply the bounded portfolio schema and PostGIS initializers."""

    verify_project_connection(engine)
    sql_files = (
        sql_directory / "001_energy_core_schema.sql",
        sql_directory / "002_postgis_objects.sql",
    )
    missing = [path.name for path in sql_files if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing database initializer files: {missing}")

    with engine.begin() as connection:
        for path in sql_files:
            for statement in _iter_sql_statements(path):
                connection.execute(text(statement))


def _validate_replacement_target(schema: str, table: str) -> None:
    if schema != ENERGY_CORE_SCHEMA or table not in ALLOWED_REPLACEMENT_TABLES:
        raise DatabaseSafetyError(
            f"DataFrame replacement target {schema}.{table} is outside the allowlist"
        )


def _truncate_postgresql_identifier(identifier: str) -> str:
    shortened = identifier
    while len(shortened.encode("utf-8")) > 63:
        shortened = shortened[:-1]
    return shortened


def prepare_dataframe_for_postgresql(frame: pd.DataFrame) -> pd.DataFrame:
    """Apply PostgreSQL's identifier limit explicitly and reject collisions."""

    original = [str(column) for column in frame.columns]
    shortened = [_truncate_postgresql_identifier(column) for column in original]
    if len(shortened) != len(set(shortened)):
        raise DatabaseSafetyError(
            "PostgreSQL identifier shortening would cause a column collision"
        )
    return frame.rename(columns=dict(zip(frame.columns, shortened, strict=True)))


def replace_dataframe(
    engine: Engine,
    schema: str,
    table: str,
    frame: pd.DataFrame,
) -> None:
    """Replace one allowlisted energy-core table after a live database check."""

    _validate_replacement_target(schema, table)
    verify_project_connection(engine)
    database_frame = prepare_dataframe_for_postgresql(frame)
    parameter_budget = 60_000
    chunksize = max(
        1, min(1_000, parameter_budget // max(1, len(database_frame.columns)))
    )
    with engine.begin() as connection:
        database_frame.to_sql(
            name=table,
            con=connection,
            schema=schema,
            if_exists="replace",
            index=False,
            method="multi",
            chunksize=chunksize,
        )


def add_energy_core_geometry(
    engine: Engine,
    tables: Mapping[str, tuple[str, str]] | None = None,
) -> dict[str, tuple[int, int]]:
    """Add and populate SRID 4326 points on the four historical spatial tables."""

    geometry_tables = dict(tables or DEFAULT_GEOMETRY_TABLES)
    if any(
        table not in DEFAULT_GEOMETRY_TABLES
        or expressions != DEFAULT_GEOMETRY_TABLES[table]
        for table, expressions in geometry_tables.items()
    ):
        raise DatabaseSafetyError("Geometry mutation target is outside the allowlist")
    verify_project_connection(engine)

    with engine.begin() as connection:
        existing = set(
            connection.execute(
                text(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = :schema"
                ),
                {"schema": ENERGY_CORE_SCHEMA},
            ).scalars()
        )
        missing = sorted(set(geometry_tables) - existing)
        if missing:
            raise DatabaseSafetyError(
                f"Geometry target tables do not exist in the project schema: {missing}"
            )

        coverage: dict[str, tuple[int, int]] = {}
        for table, (longitude, latitude) in geometry_tables.items():
            qualified = f'"{ENERGY_CORE_SCHEMA}"."{table}"'
            connection.execute(
                text(
                    f"ALTER TABLE {qualified} ADD COLUMN IF NOT EXISTS "
                    "geom geometry(Point, 4326)"
                )
            )
            connection.execute(
                text(
                    f"UPDATE {qualified} "
                    "SET geom = ST_SetSRID("
                    f"ST_MakePoint({longitude}, {latitude}), 4326) "
                    f"WHERE ({longitude}) IS NOT NULL AND ({latitude}) IS NOT NULL"
                )
            )
            counts = connection.execute(
                text(
                    f"SELECT COUNT(*)::bigint, COUNT(geom)::bigint FROM {qualified}"
                )
            ).one()
            coverage[table] = (int(counts[0]), int(counts[1]))
    return coverage


def create_or_refresh_facility_metadata_view(
    engine: Engine, sql_path: Path
) -> None:
    """Create or refresh the bounded facility metadata contract."""

    if not sql_path.is_file():
        raise FileNotFoundError(sql_path)
    if sql_path.name != "003_facility_metadata_view.sql":
        raise DatabaseSafetyError("Unexpected materialized-view SQL file")
    verify_project_connection(engine)
    with engine.begin() as connection:
        for statement in _iter_sql_statements(sql_path):
            connection.execute(text(statement))


def drop_facility_metadata_view_for_rebuild(engine: Engine) -> bool:
    """Drop only the exact project metadata view after database verification."""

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


def energy_core_table_summary(engine: Engine) -> pd.DataFrame:
    """Return row, column, and geometry coverage for existing project tables."""

    verify_project_connection(engine)
    records: list[dict[str, int | str | None]] = []
    with engine.connect() as connection:
        existing = connection.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = :schema ORDER BY table_name"
            ),
            {"schema": ENERGY_CORE_SCHEMA},
        ).scalars()
        for table in existing:
            if table not in ALLOWED_REPLACEMENT_TABLES:
                continue
            column_count = connection.execute(
                text(
                    "SELECT COUNT(*) FROM information_schema.columns "
                    "WHERE table_schema = :schema AND table_name = :table"
                ),
                {"schema": ENERGY_CORE_SCHEMA, "table": table},
            ).scalar_one()
            has_geometry = connection.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.columns "
                    "WHERE table_schema = :schema AND table_name = :table "
                    "AND column_name = 'geom')"
                ),
                {"schema": ENERGY_CORE_SCHEMA, "table": table},
            ).scalar_one()
            qualified = f'"{ENERGY_CORE_SCHEMA}"."{table}"'
            row_count = connection.execute(
                text(f"SELECT COUNT(*) FROM {qualified}")
            ).scalar_one()
            geometry_count = None
            if has_geometry:
                geometry_count = connection.execute(
                    text(f"SELECT COUNT(geom) FROM {qualified}")
                ).scalar_one()
            records.append(
                {
                    "table_name": table,
                    "row_count": int(row_count),
                    "column_count": int(column_count),
                    "geometry_count": (
                        int(geometry_count) if geometry_count is not None else None
                    ),
                }
            )
    return pd.DataFrame(
        records,
        columns=["table_name", "row_count", "column_count", "geometry_count"],
    )


def nearest_facility_distances(
    engine: Engine,
    longitude: float,
    latitude: float,
    *,
    limit: int = 5,
) -> pd.DataFrame:
    """Return representative PostGIS sphere distances from one bounded point."""

    if not math.isfinite(longitude) or not math.isfinite(latitude):
        raise ValueError("Coordinates must be finite")
    if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
        raise ValueError("Coordinates are outside longitude/latitude bounds")
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    verify_project_connection(engine)
    query = text(
        "SELECT COALESCE(facility_name, ps_facility_name) AS facility_name, "
        "state_std, fuel_std, "
        "ST_DistanceSphere("
        "geom, ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326)"
        ") / 1000.0 AS dist_km "
        "FROM energy_core.final_integrated "
        "WHERE geom IS NOT NULL "
        "ORDER BY dist_km LIMIT :limit"
    )
    return pd.read_sql_query(
        query,
        engine,
        params={"longitude": longitude, "latitude": latitude, "limit": limit},
    )
