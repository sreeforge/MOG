# PostgreSQL study API preview

The [PostgreSQL application](../postgres/backend.py) serves the same [HTTP contract](openapi.json) as the [SQLite browser lab](transfer.md). The hosted adapter targets PostgreSQL 17.12 and Psycopg 3.3.11. Its unit tests simulate the driver boundary. Treat the server integration as unqualified until the isolated suite passes against the intended database, driver and runtime.

## What changes in hosted mode

- Bind one application instance to one HTTPS origin and one tenant. The trusted host must supply REMOTE_USER for every request. Only an independently authenticated delegation may supply mog.initiator. Ignore all client-supplied identity headers. Neither the API nor the driver verifies a gateway, identity token or delegated permission.
- The administrator owns membership. The server rereads the actor and any initiating analyst in the database on each API request. Analysts can save and read. Readers can inspect tenant studies. Advisors can submit synthetic proposals under the narrower delegation rules. A membership update or deletion invalidates direct and delegated sessions. Bulk truncation of the membership table is blocked.
- Use a separate migration owner and a dedicated non-owner login named mog_api with no elevated privileges, role memberships or additional grants. Review [the initial schema](../postgres/schema.sql) in a new, dedicated database. The script creates a schema and tables. It does not migrate an existing installation or create the login. Only the administrator should change mog.members. Block untrusted CREATE access and unauthorized session settings. Secure the backend independently of the web application.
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

The default preflight checks for a non-root Linux process, a clean PostgreSQL environment, the driver and a matching set of preinstalled database tools. It does not start a database. Use only an approved, disconnected disposable environment with no host credentials or host mounts.

~~~sh
python3 -B -m postgres.qualification
~~~

The following separate command starts a real, short-lived PostgreSQL server. Run it only with explicit lab authorization, on a single-user disposable Linux guest with a private writable /tmp and a verified tool path.

~~~sh
python3 -B -m postgres.qualification --run-disposable-lab
~~~

The suite accepts no existing endpoint. It initializes a new private directory, disables TCP listening and uses local trust only inside that disposable test boundary. Other processes sharing the lab identity could impersonate the test roles. Never use this configuration for a hosted system. The suite exercises two API instances, concurrent retries, tenant scope, reader and advisor permissions, denial of audit deletion, forced audit failure, session revocation, CSV replay and failure after disabling a row policy. It attempts a clean shutdown. Discard the entire lab if shutdown or cleanup fails.

Only a completed native run with database_tested true is positive evidence for those exact checks. A missing prerequisite or failure exits 2. There is no cluster, external authentication, replication, upgrade, disaster recovery or live grid qualification here.
