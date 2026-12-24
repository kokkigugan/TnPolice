"""PostgreSQL 16 security & maintenance CLI for INVESTIGATE-AI.

Usage:
  python scripts/db_maintenance.py status
  python scripts/db_maintenance.py backup
  python scripts/db_maintenance.py vacuum
  python scripts/db_maintenance.py create-restricted-role
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.config import APP_DATA_DIR  # noqa: E402
from scripts.setup_postgres import DB_NAME, PG_BIN, PG_PASS, PG_PORT  # noqa: E402

BACKUP_DIR = APP_DATA_DIR / "db_backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def run_encrypted_backup() -> dict:
    """Dump PostgreSQL database with pg_dump and encrypt with Fernet+DPAPI local key."""
    from backend.security import _get_fernet

    pg_dump = PG_BIN / "pg_dump.exe"
    if not pg_dump.exists():
        raise FileNotFoundError(f"pg_dump.exe not found at {pg_dump}")

    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_file = BACKUP_DIR / f"tnpolice_backup_{ts}.sql.enc"
    env = os.environ.copy()
    env["PGPASSWORD"] = PG_PASS

    proc = subprocess.run(
        [str(pg_dump), "-h", "127.0.0.1", "-p", str(PG_PORT), "-U", "postgres", "-d", DB_NAME, "--no-owner"],
        env=env,
        capture_output=True,
        check=True,
    )
    encrypted = _get_fernet().encrypt(proc.stdout)
    out_file.write_bytes(encrypted)
    sha = hashlib.sha256(encrypted).hexdigest()
    (out_file.with_suffix(out_file.suffix + ".sha256")).write_text(f"{sha}  {out_file.name}\n", encoding="utf-8")
    return {"ok": True, "file_name": out_file.name, "path": str(out_file), "size_bytes": len(encrypted), "sha256": sha}


def run_vacuum() -> None:
    import psycopg
    conn = psycopg.connect(
        f"host=127.0.0.1 port={PG_PORT} user=postgres password={PG_PASS} dbname={DB_NAME}",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("VACUUM ANALYZE;")
        print("VACUUM ANALYZE completed.")
    finally:
        conn.close()


def create_restricted_role(role_name: str = "tn_app_user", role_password: str | None = None) -> dict:
    """Create a least-privilege DB role that has INSERT+SELECT ONLY on audit_log (cannot DROP TRIGGER)."""
    import secrets
    import psycopg

    pw = role_password or secrets.token_urlsafe(20)
    conn = psycopg.connect(
        f"host=127.0.0.1 port={PG_PORT} user=postgres password={PG_PASS} dbname={DB_NAME}",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute(f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role_name}') THEN CREATE ROLE {role_name} LOGIN PASSWORD '{pw}'; END IF; END $$;")
            cur.execute(f"GRANT CONNECT ON DATABASE \"{DB_NAME}\" TO {role_name};")
            cur.execute(f"GRANT USAGE ON SCHEMA public TO {role_name};")
            cur.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role_name};")
            cur.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role_name};")
            # STRICT: Least privilege on audit_log — NO UPDATE, NO DELETE, NO TRUNCATE!
            cur.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM {role_name};")
            cur.execute(f"GRANT SELECT, INSERT ON audit_log TO {role_name};")
        print(f"Created/updated restricted role '{role_name}' (INSERT/SELECT only on audit_log).")
        return {"role": role_name, "note": "Configure TN_DATABASE_URL to connect as this role in production."}
    finally:
        conn.close()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "backup":
        print(run_encrypted_backup())
    elif cmd == "vacuum":
        run_vacuum()
    elif cmd == "create-restricted-role":
        print(create_restricted_role())
    else:
        import psycopg
        conn = psycopg.connect(f"host=127.0.0.1 port={PG_PORT} user=postgres password={PG_PASS} dbname={DB_NAME}")
        with conn.cursor() as cur:
            cur.execute("SELECT pg_size_pretty(pg_database_size(current_database()));")
            print("DB Size:", cur.fetchone()[0])
        conn.close()
