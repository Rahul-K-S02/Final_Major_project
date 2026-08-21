"""
GeneRisk — Turso (cloud SQLite / libSQL) connection helper
============================================================
Replaces the old local `./data/clinvar.db` file. ClinVar annotations and
GWAS Catalog effect sizes now live in a Turso database reachable over
HTTPS from anywhere — no file ships with the deployment.

Free tier: https://turso.tech  (5GB storage, 500M row reads/month, no card)
"""
import os

import libsql
from dotenv import load_dotenv

load_dotenv()

TURSO_URL = os.getenv("TURSO_DATABASE_URL")
TURSO_TOKEN = os.getenv("TURSO_AUTH_TOKEN")

_client = None


def turso_configured() -> bool:
    return bool(TURSO_URL and TURSO_TOKEN)


def get_client():
    global _client

    if _client is None:
        if not turso_configured():
            raise RuntimeError(
                "TURSO_DATABASE_URL / TURSO_AUTH_TOKEN not set."
            )

        _client = libsql.connect(
            database=TURSO_URL,
            auth_token=TURSO_TOKEN,
        )

    return _client


def _is_retryable_connection_error(exc: Exception) -> bool:
    """Whether a libSQL/Turso request can be retried on a fresh connection.

    Long-running data imports can spend several minutes parsing source files
    between database calls, which is longer than the lifetime of a stream.
    """
    message = str(exc).lower()
    return any(marker in message for marker in (
        "stream not found",
        "connection error",
        "connection was forcibly closed",
        "connection reset",
        "timed out",
    ))


def _reconnect():
    global _client
    _client = None
    return get_client()


def query(sql: str, args: tuple = ()) -> list[dict]:
    try:
        cursor = get_client().execute(sql, args)
    except Exception as exc:
        if not _is_retryable_connection_error(exc):
            raise
        cursor = _reconnect().execute(sql, args)
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def execute(sql: str, args: tuple = ()) -> None:
    client = get_client()
    try:
        client.execute(sql, args)
        client.commit()
    except Exception as exc:
        if not _is_retryable_connection_error(exc):
            raise
        client = _reconnect()
        client.execute(sql, args)
        client.commit()


def executemany(sql: str, rows: list[tuple]) -> None:
    client = get_client()
    try:
        client.executemany(sql, rows)
        client.commit()
    except Exception as exc:
        if not _is_retryable_connection_error(exc):
            raise
        client = _reconnect()
        client.executemany(sql, rows)
        client.commit()
