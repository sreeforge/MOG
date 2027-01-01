# PostgreSQL study API preview

The [PostgreSQL application](../postgres/backend.py) serves the same [HTTP contract](openapi.json) as the [SQLite browser lab](transfer.md). It passed the synthetic integration suite on Linux ARM64 with PostgreSQL 17.12 and Psycopg 3.3.11. The ordinary offline tests simulate the driver. Run the separate suite below to check a specific database and runtime.

The [private service](private-cloud.md) can mount both workflows. Its
[planning extension](../gridcore/planning.sql) is a separate, additive migration
after transfer v2. See [database preparation and recovery](private-operations.md#postgresql).
The base application described below continues to work independently.

## Schema version 2

Use the [initial schema](../postgres/schema.sql) once in an empty, dedicated database. The adapter rejects version 1. This release provides no upgrade script. Create a dedicated non-owner login named `mog_api` first, with no elevated privileges, role memberships or extra grants. Run the script as a separate migration owner. Block untrusted schema creation and unauthorized session settings.

Only the administrator should change `mog.members`. Use `READ COMMITTED` with unfiltered access to sessions. Updates and deletions take the same tenant lock as API requests, then invalidate direct and delegated sessions. A transaction-wide snapshot could miss a newly created session, so the trigger rejects those changes under `REPEATABLE READ` or `SERIALIZABLE`. Bulk truncation is blocked.

## What changes in hosted mode

- Bind one application instance to one HTTPS origin and one tenant. The trusted host must supply REMOTE_USER for every request. Only an independently authenticated delegation may supply mog.initiator. Ignore all client-supplied identity headers. Neither the API nor the driver verifies a gateway, identity token or delegated permission.
- The server rereads the actor and any initiating analyst in the database on each API request. Analysts can save and read. Readers can inspect tenant studies. Advisors can submit synthetic proposals under the narrower delegation rules.
- The application opens a fresh, idle Psycopg connection for each API request. The outer transaction sets a local search path, timeouts, row security and tenant scope. It takes a transaction-scoped advisory lock per tenant before membership checks. Requests for a given tenant serialize at this stage. Lock timeouts return a storage error. There is no throughput claim. Do not share a connection between concurrent requests.
- Row security adds protection against missing query filters. A trusted application chooses the tenant setting. A compromised database login capable of issuing arbitrary SQL could change that setting. Use distinct databases and independently managed credentials where stronger isolation is required. Test policies in the actual database. Do not depend on an application check alone.
- An accepted request commits its study, audit record and pending event before the API returns. Repeating the same request and key within the actor and initiator scope returns the existing study. Retry with that same key after uncertain delivery. A database outage never silently redirects a hosted request to a separate local ledger.

The integration boundary in a trusted WSGI host is small.

~~~python
from postgres.backend import PostgresApplication

def build_application(open_reviewed_connection):
    return PostgresApplication(
        origin="https://study.example.invalid",
        tenant="example",
        connect=open_reviewed_connection,
    )
~~~

The host is responsible for connection configuration, authentication, stable subject identifiers, fully verified transport, request limits and independent security logging. Never store secrets, real network models or database dumps in the repository. This module opens no listener. Existing local deployments keep their SQLite backend.

## Opt-in disposable integration suite

Use an approved, disconnected, single-user Linux guest with a private writable `/tmp`, no host credentials and no host mounts. Run as a non-root user with no `PG*` environment variables. Preinstall Psycopg 3.3.11, its client library and PostgreSQL 17.12 tools (`postgres`, `pg_ctl`, `initdb`) on a trusted path. The default preflight starts no database.

~~~sh
python3 -B -m postgres.qualification
~~~

With lab authorization, run the following command to initialize a fresh server. It accepts no existing endpoint, disables TCP listening and connects through a private Unix socket. Local trust allows other processes sharing the lab identity to impersonate test roles. Never use this configuration for a hosted system.

~~~sh
python3 -B -m postgres.qualification --run-disposable-lab
~~~

The [suite](../postgres/qualification.py) checks these behaviors.

- Four concurrent submissions across two API instances produce one receipt, one outbox entry and three replay events. The receipt survives a clean server restart. A changed request with the same key returns 409.
- An audit insert failure and a deferred foreign key failure at commit each return 503 without persisting a study, event or audit entry. Reusing the key then succeeds.
- Tenant scope, reader and advisor permissions, CSV export, idle and absolute expiry, and revocation across instances behave as expected. The API refuses seven excess grants, an old schema and disabled row security.
- Shutdown removes the server PID file, socket and temporary directory.

Require exit 0, `status: matched` and `database_tested: true`. A missing prerequisite or failed check exits 2. Discard the entire guest after testing, including on cleanup failure. The suite covers a single server and synthetic identities. It does not exercise external authentication, replication, upgrades, disaster recovery or live grid integration.
