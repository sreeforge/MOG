"""Host-integrated, single-tenant PostgreSQL application. No listener or migrations."""
from contextlib import contextmanager
import re
import time

from capacity import api, store

# Both role capability and table ownership matter. The tenant setting is a
# defense against accidental query omissions, never a sandbox for arbitrary SQL.
CHECK = """
SELECT current_user = 'mog_api' AND session_user = current_user
   AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND
                   (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication))
   AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = current_user::regrole)
   AND NOT has_schema_privilege(current_user, 'mog', 'CREATE')
   AND NOT has_any_column_privilege(current_user, 'mog.members', 'INSERT,UPDATE')
   AND NOT has_table_privilege(current_user, 'mog.members', 'DELETE,TRUNCATE,TRIGGER')
   AND NOT EXISTS (
       SELECT 1 FROM unnest(ARRAY['studies','audit','outbox']) AS x(t)
       WHERE has_any_column_privilege(current_user, ('mog.' || t)::regclass, 'UPDATE')
          OR has_table_privilege(current_user, ('mog.' || t)::regclass, 'DELETE,TRUNCATE,TRIGGER'))
   AND NOT EXISTS (
       SELECT 1 FROM unnest(ARRAY['members','sessions','budget','studies','audit','outbox']) AS x(t)
       WHERE NOT row_security_active(('mog.' || t)::regclass))
   AND (SELECT version FROM mog.schema_version) = 2 AS ready
"""


class Statements:
    """Translate only the static qmark statements issued by capacity.store."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, values=()):
        if "%" in sql or sql.count("?") != len(values):
            raise api.Unavailable
        return self.conn.execute(sql.replace("?", "%s"), values) if values else self.conn.execute(sql)


def identity(conn, tenant, env):
    def role(subject):
        if not isinstance(subject, str) or not subject or len(subject) > 256 or "\0" in subject:
            return None
        row = conn.execute("SELECT role FROM mog.members WHERE tenant=%s AND actor=%s",
                           (tenant, subject)).fetchone()
        return row["role"] if row else None

    actor = env.get("REMOTE_USER")
    granted = role(actor)
    store.need(granted in ("analyst", "reader", "advisor"), 401, "identity-required")
    initiator = actor
    if granted == "advisor":
        initiator = env.get("mog.initiator")
        store.need(role(initiator) == "analyst", 403, "delegation-required")
    return tenant, actor, granted, initiator


def scope(conn, tenant):
    # One bounded transaction per tenant at a time. Cross-host retry decisions
    # and quota consumption thus observe the previous committed result.
    conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    conn.execute("SET LOCAL search_path = pg_catalog, mog, pg_temp")
    conn.execute("SET LOCAL statement_timeout = '5s'")
    conn.execute("SET LOCAL lock_timeout = '2s'")
    conn.execute("SET LOCAL idle_in_transaction_session_timeout = '10s'")
    conn.execute("SET LOCAL row_security = on")
    conn.execute("SELECT set_config('mog.tenant', %s, true)", (tenant,))
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (tenant,))
    if conn.execute(CHECK).fetchone()["ready"] is not True:
        raise api.Unavailable


class PostgresApplication(api.Application):
    """Pass a trusted factory returning a fresh, idle psycopg 3 connection per request."""

    def __init__(self, origin, tenant, connect, clock=time.time):
        self.configure(origin, clock)
        if self.local or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", tenant):
            raise ValueError("HTTPS origin and one server-owned tenant required")
        self.tenant = tenant
        self.connect = connect

    def replace_grant(self, *args, **kwargs):
        raise RuntimeError("membership belongs to the separate database administrator")

    @contextmanager
    def transaction(self, env):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as exc:
            raise api.Unavailable from exc
        try:
            with self.connect() as conn:
                if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                    raise api.Unavailable
                conn.row_factory = dict_row
                with conn.transaction():
                    scope(conn, self.tenant)
                    actor = identity(conn, self.tenant, env)
                    yield store.Transaction(Statements(conn), actor, int(self.clock()))
        except psycopg.Error as exc:
            raise api.Unavailable from exc
