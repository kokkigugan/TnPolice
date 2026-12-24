"""Initialize and start a local, user-space PostgreSQL 16 cluster (FR-11.1, FR-14.1).

Binds strictly to 127.0.0.1:5432 so no separate server or admin rights are required,
and no other machine on the network can connect (Section 16 Security).
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

LOCAL_PG_ROOT = Path(os.getenv("TN_PG_HOME", str(Path(os.environ.get("LOCALAPPDATA", Path.home())) / "TnPoliceInvestigate")))
PG_BIN = LOCAL_PG_ROOT / "pgsql" / "bin"
PG_DATA = LOCAL_PG_ROOT / "pgdata"
PG_LOG = LOCAL_PG_ROOT / "pg_server.log"
PG_PORT = int(os.getenv("TN_PG_PORT", "5432"))
DB_NAME = os.getenv("TN_DB_NAME", "tnpolice_investigate")
PG_PASS = os.getenv("TN_PG_PASSWORD", "tnpolice_local")


def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.8)
        return s.connect_ex((host, port)) == 0


def ensure_postgres_running() -> bool:
    if is_port_open("127.0.0.1", PG_PORT):
        print(f"PostgreSQL already listening on 127.0.0.1:{PG_PORT}")
        ensure_database_exists()
        return True

    initdb = PG_BIN / "initdb.exe"
    pg_ctl = PG_BIN / "pg_ctl.exe"
    if not pg_ctl.exists():
        print(f"ERROR: Portable PostgreSQL binaries not found at {PG_BIN}")
        return False

    if not (PG_DATA / "PG_VERSION").exists():
        PG_DATA.mkdir(parents=True, exist_ok=True)
        pw_file = LOCAL_PG_ROOT / ".pgpass_init"
        pw_file.write_text(PG_PASS, encoding="utf-8")
        try:
            print("Initializing local PostgreSQL 16 cluster...")
            subprocess.run(
                [
                    str(initdb),
                    "-D", str(PG_DATA),
                    "-U", "postgres",
                    "-A", "scram-sha-256",
                    "--pwfile", str(pw_file),
                    "-E", "UTF8",
                    "--locale=C",
                ],
                check=True,
            )
        finally:
            pw_file.unlink(missing_ok=True)

        # Harden postgresql.conf: localhost ONLY (Section 16 Security)
        conf_path = PG_DATA / "postgresql.conf"
        conf = conf_path.read_text(encoding="utf-8")
        conf += (
            f"\n# TnPolice Local-Only Security Hardening\n"
            f"listen_addresses = '127.0.0.1'\n"
            f"port = {PG_PORT}\n"
            f"log_statement = 'none'\n"
        )
        conf_path.write_text(conf, encoding="utf-8")

    print("Starting local PostgreSQL 16 service on 127.0.0.1...")
    subprocess.run(
        [str(pg_ctl), "-D", str(PG_DATA), "-l", str(PG_LOG), "-o", f"-p {PG_PORT} -h 127.0.0.1", "start"],
        check=True,
    )
    for _ in range(30):
        if is_port_open("127.0.0.1", PG_PORT):
            break
        time.sleep(0.4)
    ensure_database_exists()
    print(f"PostgreSQL 16 READY on 127.0.0.1:{PG_PORT} (DB: {DB_NAME})")
    return True


def ensure_database_exists() -> None:
    import psycopg
    conn = psycopg.connect(
        f"host=127.0.0.1 port={PG_PORT} user=postgres password={PG_PASS} dbname=postgres",
        autocommit=True,
    )
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (DB_NAME,))
            if not cur.fetchone():
                cur.execute(f'CREATE DATABASE "{DB_NAME}" ENCODING \'UTF8\'')
                print(f"Created database '{DB_NAME}'")
    finally:
        conn.close()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "stop":
        pg_ctl = PG_BIN / "pg_ctl.exe"
        if pg_ctl.exists() and (PG_DATA / "PG_VERSION").exists():
            subprocess.run([str(pg_ctl), "-D", str(PG_DATA), "stop", "-m", "fast"], check=False)
        sys.exit(0)
    ok = ensure_postgres_running()
    sys.exit(0 if ok else 1)
