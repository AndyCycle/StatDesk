"""Run pytest with a disposable PostgreSQL 16 server. Never opens a supplied database."""
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager


def docker(*args, env=None):
    return subprocess.check_output(["docker", *args], text=True, env=env, timeout=60).strip()


@contextmanager
def temporary_postgres():
    password = secrets.token_urlsafe(32)
    container = docker("run", "--rm", "--detach", "--pull=never", "--tmpfs",
                       "/var/lib/postgresql/data", "--publish", "127.0.0.1::5432",
                       "-e", "POSTGRES_PASSWORD", "postgres:16-alpine",
                       env={**os.environ, "POSTGRES_PASSWORD":password})
    try:
        addr = docker("port", container, "5432/tcp")
        assert addr.startswith("127.0.0.1:")
        import psycopg
        dsn = f"postgresql://postgres:{password}@{addr}/postgres"
        start = time.monotonic()
        while True:
            try:
                with psycopg.connect(dsn, connect_timeout=2) as db:
                    print("PostgreSQL", db.info.server_version, "loopback only", flush=True)
                break
            except psycopg.OperationalError:
                if time.monotonic()-start>40:
                    raise RuntimeError("Temporary PostgreSQL not ready") from None
                time.sleep(.4)
        os.environ["STATDESK_PG_TEST_CONTAINER"]=container
        yield dsn
    finally:
        os.environ.pop("STATDESK_PG_TEST_CONTAINER",None)
        docker("stop", "-t", "3", container)


if __name__=="__main__":
    with temporary_postgres() as db:
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
        os.environ["STATDESK_PG_FIXTURE"] = db
        import pytest
        raise SystemExit(pytest.main(sys.argv[1:]))
