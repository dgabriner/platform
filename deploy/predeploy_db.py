"""Database step of the Render pre-deploy (deploy/predeploy.sh). Does not build the Flask app.

* REQUIRE_DB_ENGINE=postgresql (set in render.yaml) refuses a DATABASE_URL that is not Postgres,
  so a missing database link can never fall back to the image's SQLite default.
* On Postgres, CREATE EXTENSION IF NOT EXISTS postgis (Render Postgres 13+ supports it, and the
  database owner may create it). Safe to run on every deploy.
* On SQLite (local dry runs) the extension step is skipped.
"""
import os
import sys

POSTGIS_SQL = "CREATE EXTENSION IF NOT EXISTS postgis"


def main() -> int:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from platform_app.core.config import normalize_db_url

    url = normalize_db_url(os.environ.get("DATABASE_URL", ""))
    engine_name = "postgresql" if url.startswith("postgresql") else (url.split(":", 1)[0] or "unset")
    want = (os.environ.get("REQUIRE_DB_ENGINE") or "").strip().lower()
    if want and want != engine_name:
        print(f"predeploy: REQUIRE_DB_ENGINE={want} but DATABASE_URL is {engine_name}; stopping",
              file=sys.stderr)
        return 1
    if engine_name != "postgresql":
        print(f"predeploy: {engine_name} database, PostGIS step skipped")
        return 0
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(POSTGIS_SQL))
            version = conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'postgis'")).scalar()
    finally:
        engine.dispose()
    print(f"predeploy: PostGIS {version} ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
