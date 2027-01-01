"""Use the existing sessions, budgets, review checks and transaction boundaries."""
from contextlib import contextmanager
import re
import time

from capacity import api as transfer
from capacity.store import need
from energy import api, model
from lfe.catalog import require
from postgres import backend
from . import changes

# Run after postgres.backend.scope in the same transaction. On a replica,
# unexpected privilege, schema or configuration drift, fail closed.
CHECK = """
SELECT NOT pg_is_in_recovery()
   AND current_setting('transaction_read_only')::boolean = %s
   AND current_setting('fsync')::boolean AND current_setting('full_page_writes')::boolean
   AND current_setting('synchronous_commit') IN ('on', 'remote_apply')
   AND (NOT %s OR (btrim(current_setting('synchronous_standby_names')) <> ''
                   AND EXISTS (SELECT 1 FROM pg_stat_replication)))
   AND current_setting('server_version_num')::integer BETWEEN 170000 AND 179999
   AND current_setting('server_encoding') = 'UTF8'
   AND NOT has_database_privilege(current_user, current_database(), 'CREATE')
   AND NOT coalesce(has_schema_privilege(current_user, to_regnamespace('public'), 'CREATE'), false)
   AND NOT has_any_column_privilege(current_user, 'mog.schema_version', 'INSERT,UPDATE')
   AND NOT has_table_privilege(current_user, 'mog.schema_version', 'DELETE,TRUNCATE,TRIGGER')
   AND (SELECT count(*) FROM pg_trigger WHERE tgrelid = 'mog.members'::regclass
        AND tgname IN ('membership_change','reject_bulk_reset') AND tgenabled IN ('O','A')) = 2
   AND NOT EXISTS (
       SELECT 1 FROM unnest(ARRAY['sessions','budget','studies','outbox','audit']) AS x(t)
       WHERE NOT has_table_privilege(current_user, ('mog.' || t)::regclass, 'INSERT')
          OR NOT has_table_privilege(current_user, ('mog.' || t)::regclass, 'SELECT')
          OR has_table_privilege(current_user, ('mog.' || t)::regclass, 'TRUNCATE,TRIGGER'))
   AND has_column_privilege(current_user, 'mog.sessions', 'touched', 'UPDATE')
   AND has_table_privilege(current_user, 'mog.sessions', 'DELETE')
   AND NOT EXISTS (
       SELECT 1 FROM pg_attribute WHERE attrelid='mog.sessions'::regclass AND attnum>0
          AND NOT attisdropped AND attname <> 'touched'
          AND has_column_privilege(current_user, attrelid, attnum, 'UPDATE'))
   AND has_table_privilege(current_user, 'mog.budget', 'UPDATE')
   AND NOT has_table_privilege(current_user, 'mog.budget', 'DELETE')
   AND (SELECT version FROM mog_planning.version) = 1
   AND NOT has_schema_privilege(current_user, 'mog_planning', 'CREATE')
   AND EXISTS (SELECT 1 FROM mog_planning.workspaces
               WHERE tenant=%s AND origin=%s AND generation=%s AND case_limit=%s)
   AND NOT EXISTS (
       SELECT 1 FROM unnest(ARRAY['version','workspaces','energy_cases','energy_revisions','audit']) AS x(t)
       WHERE has_any_column_privilege(current_user, ('mog_planning.' || t)::regclass, 'UPDATE')
          OR has_table_privilege(current_user, ('mog_planning.' || t)::regclass, 'DELETE,TRUNCATE,TRIGGER')
          OR NOT has_table_privilege(current_user, ('mog_planning.' || t)::regclass, 'SELECT')
          OR (t <> 'version' AND NOT row_security_active(('mog_planning.' || t)::regclass))
          OR CASE WHEN t IN ('version','workspaces')
              THEN has_any_column_privilege(current_user, ('mog_planning.' || t)::regclass, 'INSERT')
              ELSE NOT has_table_privilege(current_user, ('mog_planning.' || t)::regclass, 'INSERT')
             END)
   AS ready
"""


class Workspace(api.Application):
    """One tenant per deployment. The generation comes from independent provisioning."""

    def __init__(self, path, origin, tenant, generation, grants, clock=time.time, *, case_limit=256):
        self.bind(tenant, generation, case_limit)
        require(origin.startswith("https://") and grants and
                all(t == tenant and r in ("reader", "analyst") for t, r in grants.values()),
                "one-tenant-required")
        super().__init__(path, origin, grants, clock, case_limit=case_limit)

    def bind(self, tenant, generation, case_limit):
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,62}", tenant)
                and re.fullmatch(r"[a-f0-9]{32}", generation), "workspace-identity")
        self.tenant = tenant
        self.generation = generation
        model.integer(case_limit, 1, 2048, "case-limit")
        self.case_limit = case_limit
        self.stream = changes.stream_id(tenant, generation)

    def planning(self, tx, env, path, method, payload):
        if path == api.PREFIX + "changes" and method == "GET":
            need(tx.role == "analyst", 403, "analyst-required")
            return 200, changes.page(tx, self.stream, env.get("HTTP_X_MOG_HEAD")), []
        return super().planning(tx, env, path, method, payload)


class PostgresWorkspace(Workspace, backend.PostgresApplication):
    """Keep the original transfer schema and require an explicit planning extension."""

    def __init__(self, origin, tenant, generation, connect, clock=time.time, *,
                 case_limit=256, standby_required=False):
        self.bind(tenant, generation, case_limit)
        require(type(standby_required) is bool, "standby-setting")
        self.standby_required = standby_required
        backend.PostgresApplication.__init__(self, origin, tenant, connect, clock)

    def check(self, conn, *, read_only=False):
        # This inexpensive gate detects a missing sender. A privileged, independent
        # monitor still needs to confirm the actual quorum, lag and fencing.
        config = (read_only, self.standby_required, self.tenant, self.origin,
                  self.generation, self.case_limit)
        if conn.execute(CHECK, config).fetchone()["ready"] is not True:
            raise transfer.Unavailable

    @contextmanager
    def transaction(self, env):
        warnings = []

        def notice(diagnostic):
            if diagnostic.severity_nonlocalized == "WARNING":
                warnings.append(True)

        with backend.PostgresApplication.transaction(self, env) as tx:
            # A cancelled synchronous wait may end with a local commit and a warning.
            # Withhold success. Never replay the write on the caller's behalf.
            tx.db.conn.add_notice_handler(notice)
            self.check(tx.db.conn)
            if env.get("PATH_INFO", "").startswith(api.PREFIX):
                tx.db.execute("SET LOCAL search_path = pg_catalog, mog_planning, mog, pg_temp")
            yield tx
        if warnings:
            raise transfer.Unavailable

    @contextmanager
    def checked(self, *, snapshot=False):
        """Check scope without minting sessions or taking the writer lock."""
        import psycopg
        from psycopg.rows import dict_row

        with self.connect() as conn:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                raise transfer.Unavailable
            conn.row_factory = dict_row
            with conn.transaction():
                if snapshot:
                    conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    conn.execute("SET LOCAL transaction_timeout = '15min'")
                    conn.execute("SET LOCAL idle_in_transaction_session_timeout = '30s'")
                conn.execute("SET LOCAL statement_timeout = '3s'")
                conn.execute("SET LOCAL lock_timeout = '1s'")
                conn.execute("SET LOCAL row_security = on")
                conn.execute("SET LOCAL search_path = pg_catalog, mog, pg_temp")
                conn.execute("SELECT set_config('mog.tenant', %s, true)", (self.tenant,))
                if conn.execute(backend.CHECK).fetchone()["ready"] is not True:
                    raise transfer.Unavailable
                self.check(conn, read_only=snapshot)
                yield conn

    def ready(self):
        with self.checked():
            return dict(backend="postgres", standby_required=self.standby_required)
