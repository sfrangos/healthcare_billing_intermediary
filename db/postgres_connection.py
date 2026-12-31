import os
import sys
from contextlib import contextmanager
from ipaddress import ip_address
from typing import Any, Generator

try:
    import psycopg  # psycopg v3
except ImportError:
    try:
        import psycopg2 as psycopg  # psycopg2 fallback
    except ImportError as exc:
        raise ImportError(
            "No PostgreSQL driver found. Install one with:\n"
            "  pip install psycopg[binary]\n"
            "or\n"
            "  pip install psycopg2-binary"
        ) from exc


def build_connection_kwargs() -> dict:
    """Require verified TLS unless the connection is explicitly local."""
    kwargs = {
        "host": os.getenv("PGHOST", "localhost"),
        "port": int(os.getenv("PGPORT", "5432")),
        "dbname": os.getenv("PGDATABASE", "postgres"),
        "user": os.getenv("PGUSER", "postgres"),
        "password": os.getenv("PGPASSWORD", ""),
    }
    sslmode = os.getenv("PGSSLMODE")
    host = kwargs["host"]
    address = os.getenv("PGHOSTADDR")
    local = host in ("localhost", "127.0.0.1", "::1") or (host.startswith("/") and "," not in host)
    if address:
        try:
            local = local and ip_address(address).is_loopback
        except ValueError:
            local = False
    if not local or os.getenv("PGSERVICE"):
        if sslmode and sslmode != "verify-full":
            raise ValueError("Remote PostgreSQL connections require PGSSLMODE=verify-full.")
        sslmode = "verify-full"
        kwargs["gssencmode"] = "disable"
    if sslmode:
        kwargs["sslmode"] = sslmode
    return kwargs


def connect_to_postgres() -> Any:
    return psycopg.connect(**build_connection_kwargs())


@contextmanager
def postgres_connection() -> Generator[Any, None, None]:
    """Open a connection and close it on exit. Changes are not committed."""
    conn = connect_to_postgres()
    try:
        yield conn
    finally:
        conn.close()


def test_connection() -> str | None:
    """Connect and return the server version."""
    with postgres_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version();")
            row = cur.fetchone()
            return row[0] if row else None


def main() -> int:
    try:
        test_connection()
    except (OSError, ValueError, psycopg.Error):
        print("Connection failed. Check PostgreSQL settings and TLS.", file=sys.stderr)
        return 1
    print("Connected to PostgreSQL successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
