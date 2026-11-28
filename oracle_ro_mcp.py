#!/usr/bin/env python3
"""
oracle_ro_mcp.py — Read-only Oracle MCP server with PER-CALL connections.

The LLM passes (user, password, host, port, service) as tool arguments on
every call, so a single server instance can reach ANY Oracle database.
No credentials are fixed at startup.

Install:  pip install mcp oracledb uvicorn
Run:      python oracle_ro_mcp.py             (stdio transport)
         python oracle_ro_mcp.py http         (streamable HTTP)

HTTP env vars (see .env.example): MCP_HOST, MCP_PORT, MCP_TOKEN

Stdio client config (Claude Desktop / Cline / OpenWebUI ...):
    {
      "mcpServers": {
        "oracle-ro": {
          "command": "python3",
          "args": ["/path/to/oracle_ro_mcp.py"]
        }
      }
    }

HTTP client config (any remote MCP client):
    {
      "mcpServers": {
        "oracle-ro": {
          "url": "http://localhost:8000/mcp"
        }
      }
    }

Optional HTTP auth: set MCP_TOKEN (comma-separated tokens) in the server
environment. When set, every request to /mcp must carry
Authorization: Bearer <token> (anything else gets a 401). When unset,
the endpoint is open — put it behind a reverse proxy if that matters.

Notes:
- Uses oracledb THIN mode (pure Python, no Oracle client / Instant Client).
- Read-only is enforced in two layers: statement validation here, and
  (recommended) a dedicated read-only Oracle user on the database side.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

import oracledb
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("oracle-ro")

MAX_ROWS = 1000
DEFAULT_ROWS = 200

# Statement must start with SELECT or WITH (optionally after comments).
_ALLOWED_START = re.compile(
    r"^\s*(?:/\*.*?\*/\s*|--.*\n)*\s*(WITH|SELECT)\b", re.IGNORECASE | re.DOTALL
)
# Defense in depth: reject write/DDL/lock keywords anywhere.
# (False positives only happen inside string literals — safe direction.)
_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|CREATE|ALTER|DROP|TRUNCATE|GRANT|REVOKE|"
    r"COMMIT|ROLLBACK|SAVEPOINT|EXECUTE|CALL|LOCK|ANALYZE|RENAME|"
    r"FLASHBACK|AUDIT|NOAUDIT|PURGE|FOR\s+UPDATE)\b",
    re.IGNORECASE,
)


def _connect(user: str, password: str, host: str, port: int, service: str):
    """Open a fresh thin-mode connection. No Oracle client required."""
    return oracledb.connect(
        user=user, password=password, host=host, port=int(port), service_name=service
    )


def _check_read_only(sql: str) -> None:
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        raise ValueError("Empty SQL statement")
    if ";" in stripped:
        raise ValueError("Only a single statement is allowed (no ';')")
    if not _ALLOWED_START.match(stripped):
        raise ValueError("Only SELECT or WITH ... SELECT statements are allowed")
    if _FORBIDDEN.search(stripped):
        raise ValueError("Statement contains a forbidden keyword (read-only mode)")


def _clean(value):
    """Make a value JSON-serialisable."""
    if isinstance(value, dict):
        return {str(k): _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, timedelta)):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.hex()
    return value


def _fetch_as_dicts(cursor, limit: int) -> tuple[list[str], list[dict], bool]:
    columns = [d[0] for d in cursor.description] if cursor.description else []
    rows = cursor.fetchmany(limit)
    truncated = False
    if len(rows) == limit:
        truncated = cursor.fetchone() is not None
    data = [dict(zip(columns, (_clean(v) for v in row))) for row in rows]
    return columns, data, truncated


def _query(sql: str, user: str, password: str, host: str, service: str,
           port: int, row_limit: int, params: dict | None = None) -> str:
    _check_read_only(sql)
    limit = max(1, min(int(row_limit), MAX_ROWS))
    conn = _connect(user, password, host, port, service)
    try:
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params or [])
            columns, rows, truncated = _fetch_as_dicts(cursor, limit)
            return json.dumps(
                {"columns": columns, "rows": rows,
                 "row_count": len(rows), "truncated": truncated},
                ensure_ascii=False, default=str,
            )
        finally:
            cursor.close()
    finally:
        conn.close()


@mcp.tool()
def run_query(
    sql: str,
    user: str,
    password: str,
    host: str,
    service: str,
    port: int = 1521,
    row_limit: int = DEFAULT_ROWS,
) -> str:
    """Execute a read-only SQL query (SELECT / WITH ... SELECT) on an Oracle database.

    Args:
        sql: The SQL statement to execute.
        user: Oracle username.
        password: Oracle password.
        host: Database host name or IP address.
        service: Oracle service name (not SID).
        port: Listener port (default 1521).
        row_limit: Max rows to return (default 200, hard cap 1000).
    """
    return _query(sql, user, password, host, service, port, row_limit)


@mcp.tool()
def list_tables(
    user: str,
    password: str,
    host: str,
    service: str,
    schema: str | None = None,
    name_like: str | None = None,
    port: int = 1521,
    limit: int = DEFAULT_ROWS,
) -> str:
    """List tables visible to the connection user (ALL_TABLES).

    Args:
        user: Oracle username.
        password: Oracle password.
        host: Database host name or IP address.
        service: Oracle service name (not SID).
        schema: Optional owner/schema to filter (default: all visible).
        name_like: Optional table-name LIKE pattern, e.g. 'ORD%'.
        port: Listener port (default 1521).
        limit: Max tables to return (default 200, hard cap 1000).
    """
    sql = "SELECT owner, table_name FROM ALL_TABLES WHERE 1=1"
    params: dict = {}
    if schema:
        sql += " AND owner = :schema"
        params["schema"] = schema.upper()
    if name_like:
        sql += " AND table_name LIKE :name"
        params["name"] = name_like.upper()
    sql += " ORDER BY owner, table_name"
    return _query(sql, user, password, host, service, port, limit, params)


@mcp.tool()
def describe_table(
    table: str,
    user: str,
    password: str,
    host: str,
    service: str,
    schema: str | None = None,
    port: int = 1521,
) -> str:
    """Show columns, data types, nullability and primary key of one table.

    Args:
        table: Table name (case-insensitive).
        user: Oracle username.
        password: Oracle password.
        host: Database host name or IP address.
        service: Oracle service name (not SID).
        schema: Owner of the table (default: the connection user).
        port: Listener port (default 1521).
    """
    owner_param = schema.upper() if schema else None
    if owner_param:
        cols_sql = (
            "SELECT column_name, data_type, data_length, data_precision, "
            "data_scale, nullable FROM ALL_TAB_COLUMNS "
            "WHERE owner = :owner AND table_name = :tbl ORDER BY column_id"
        )
        pks_sql = (
            "SELECT c.constraint_name, cc.column_name FROM ALL_CONSTRAINTS c "
            "JOIN ALL_CONS_COLUMNS cc ON c.owner = cc.owner "
            "AND c.constraint_name = cc.constraint_name "
            "WHERE c.owner = :owner AND c.table_name = :tbl AND c.constraint_type = 'P' "
            "ORDER BY cc.position"
        )
    else:
        cols_sql = (
            "SELECT column_name, data_type, data_length, data_precision, "
            "data_scale, nullable FROM ALL_TAB_COLUMNS "
            "WHERE owner = USER AND table_name = :tbl ORDER BY column_id"
        )
        pks_sql = (
            "SELECT c.constraint_name, cc.column_name FROM ALL_CONSTRAINTS c "
            "JOIN ALL_CONS_COLUMNS cc ON c.owner = cc.owner "
            "AND c.constraint_name = cc.constraint_name "
            "WHERE c.owner = USER AND c.table_name = :tbl AND c.constraint_type = 'P' "
            "ORDER BY cc.position"
        )
    conn = _connect(user, password, host, port, service)
    try:
        cursor = conn.cursor()
        try:
            tbl = table.upper()
            cursor.execute(cols_sql, {"owner": owner_param, "tbl": tbl} if owner_param
                           else {"tbl": tbl})
            columns, cols, _ = _fetch_as_dicts(cursor, MAX_ROWS)
            cursor.execute(pks_sql, {"owner": owner_param, "tbl": tbl} if owner_param
                           else {"tbl": tbl})
            _, pks, _ = _fetch_as_dicts(cursor, MAX_ROWS)
            result = {
                "table": f"{owner_param or '(connection user)'}.{tbl}",
                "columns": cols,
                "primary_key": [p["COLUMN_NAME"] for p in pks],
            }
        finally:
            cursor.close()
    finally:
        conn.close()
    return json.dumps(result, ensure_ascii=False, default=str)


@mcp.tool()
def db_info(
    user: str,
    password: str,
    host: str,
    service: str,
    port: int = 1521,
) -> str:
    """Verify the connection and return database version and current user.

    Args:
        user: Oracle username.
        password: Oracle password.
        host: Database host name or IP address.
        service: Oracle service name (not SID).
        port: Listener port (default 1521).
    """
    conn = _connect(user, password, host, port, service)
    try:
        cursor = conn.cursor()
        try:
            cursor.execute(
                "SELECT product, version FROM product_component_version "
                "ORDER BY product"
            )
            _, components, _ = _fetch_as_dicts(cursor, MAX_ROWS)
            cursor.execute("SELECT user, sysdate FROM dual")
            _, info, _ = _fetch_as_dicts(cursor, 1)
            result = {
                "connected_as": info[0].get("USER") if info else None,
                "server_time": info[0].get("SYSDATE") if info else None,
                "components": components,
            }
        finally:
            cursor.close()
    finally:
        conn.close()
    return json.dumps(result, ensure_ascii=False, default=str)


def _bearer_auth_app(app, tokens):
    """ASGI wrapper requiring `Authorization: Bearer <token>` for HTTP requests.

    `tokens` is a list of accepted values; comparison is constant-time.
    Non-HTTP scopes (lifespan etc.) pass through untouched.
    """
    import hmac

    async def _401(scope, receive, send):
        body = b'{"detail":"Unauthorized"}'
        await send({
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"www-authenticate", b'Bearer realm="oracle-mcp"'),
                (b"content-length", str(len(body)).encode()),
            ],
        })
        await send({"type": "http.response.body", "body": body})

    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            headers = {
                k.decode("latin1").lower(): v.decode("latin1")
                for k, v in scope.get("headers", [])
            }
            auth = headers.get("authorization", "")
            token = auth[len("Bearer "):].strip() if auth.startswith("Bearer ") else ""
            if not any(hmac.compare_digest(token, t) for t in tokens):
                await _401(scope, receive, send)
                return
        await app(scope, receive, send)

    return wrapped


if __name__ == "__main__":
    import os
    import sys

    if len(sys.argv) > 1 and sys.argv[1].lower() == "http":
        # Streamable HTTP transport: clients connect to http://host:port/mcp
        host = os.environ.get("MCP_HOST", "0.0.0.0")
        port = int(os.environ.get("MCP_PORT", "8000"))
        mcp.settings.host = host
        mcp.settings.port = port
        mcp.settings.stateless_http = True  # safe behind load balancers / no server-side session needed

        app = mcp.streamable_http_app()
        tokens = [t.strip() for t in os.environ.get("MCP_TOKEN", "").split(",") if t.strip()]
        if tokens:
            app = _bearer_auth_app(app, tokens)
            print(f"oracle-ro MCP server on http://{host}:{port}/mcp (bearer auth: {len(tokens)} token(s))", file=sys.stderr)
        else:
            print(f"oracle-ro MCP server on http://{host}:{port}/mcp (no auth)", file=sys.stderr)

        import uvicorn
        uvicorn.run(app, host=host, port=port)
    else:
        mcp.run()  # stdio transport
