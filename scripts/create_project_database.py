"""Create and initialize the dedicated local PostgreSQL/PostGIS database."""

from __future__ import annotations

from pathlib import Path

from australian_energy.batch.database import (
    connect_project_database,
    create_project_database,
    initialize_energy_core_database,
    verify_postgis,
    verify_project_connection,
)
from australian_energy.config import Settings


def main() -> None:
    settings = Settings.from_env()
    created = create_project_database(settings)
    engine = connect_project_database(settings)
    try:
        initialize_energy_core_database(
            engine, Path(__file__).resolve().parents[1] / "sql"
        )
        database_name = verify_project_connection(engine)
        postgis_version = verify_postgis(engine)
    finally:
        engine.dispose()

    creation_status = "created" if created else "already existed"
    print(f"Database {database_name}: {creation_status}.")
    print("Schema energy_core is available.")
    print(f"PostGIS version: {postgis_version}")


if __name__ == "__main__":
    main()
