-- Run once as a separate migration owner in an empty, dedicated database.
-- The administrator supplies an unprivileged mog_api role in advance.
-- This script has no DROP, no credentials and no implicit upgrades.
BEGIN;
CREATE SCHEMA mog;
REVOKE ALL ON SCHEMA mog FROM PUBLIC;
SET LOCAL search_path = pg_catalog, mog, pg_temp;
CREATE TABLE mog.schema_version (version integer PRIMARY KEY CHECK (version = 2));
INSERT INTO mog.schema_version VALUES (2);

CREATE TABLE mog.members (
    tenant text NOT NULL CHECK (tenant <> ''),
    actor text NOT NULL CHECK (actor <> ''),
    role text NOT NULL CHECK (role IN ('reader','analyst','advisor')),
    PRIMARY KEY (tenant,actor)
);
CREATE TABLE mog.sessions (
    token text PRIMARY KEY, csrf text NOT NULL, tenant text NOT NULL,
    actor text NOT NULL, role text NOT NULL, initiator text NOT NULL,
    started bigint NOT NULL, touched bigint NOT NULL CHECK (touched >= started)
);
CREATE INDEX session_actor ON mog.sessions(tenant,actor);
CREATE INDEX session_delegation ON mog.sessions(tenant,initiator);
CREATE TABLE mog.budget (
    tenant text NOT NULL, actor text NOT NULL, "window" bigint NOT NULL,
    used integer NOT NULL CHECK (used > 0), PRIMARY KEY (tenant,actor)
);
CREATE TABLE mog.studies (
    id text PRIMARY KEY, tenant text NOT NULL, actor text NOT NULL,
    initiator text NOT NULL, role text NOT NULL CHECK (role IN ('analyst','advisor')),
    key_hash text NOT NULL, created bigint NOT NULL, report bytea NOT NULL,
    checksum text NOT NULL, rowid bigint GENERATED ALWAYS AS IDENTITY,
    UNIQUE (tenant,actor,initiator,key_hash), UNIQUE (tenant,id),
    CHECK ((role = 'advisor') = (actor <> initiator))
);
CREATE INDEX recent ON mog.studies(tenant,created DESC,rowid DESC);
CREATE TABLE mog.audit (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at bigint NOT NULL,
    tenant text NOT NULL, actor text NOT NULL, role text NOT NULL,
    initiator text NOT NULL, event text NOT NULL, study_id text,
    FOREIGN KEY (tenant,study_id) REFERENCES mog.studies(tenant,id)
);
CREATE INDEX audit_study ON mog.audit(tenant,study_id);
CREATE TABLE mog.outbox (
    study_id text PRIMARY KEY, tenant text NOT NULL, kind text NOT NULL,
    report_sha256 text NOT NULL, created bigint NOT NULL,
    FOREIGN KEY (tenant,study_id) REFERENCES mog.studies(tenant,id)
);

-- Owner-initiated revocations and API transactions share the same tenant lock.
-- The owner must delete and reinsert to transfer a member between tenants.
CREATE FUNCTION mog.invalidate_sessions() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, mog, pg_temp AS $$
BEGIN
    -- A transaction-wide snapshot can miss sessions created before the lock
    -- was acquired. Require a fresh snapshot for the DELETE after locking.
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION 'membership changes require read committed' USING ERRCODE = '25000';
    END IF;
    IF row_security_active('mog.sessions'::regclass) THEN
        RAISE EXCEPTION 'membership changes require unfiltered session access';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.actor <> OLD.actor OR NEW.tenant <> OLD.tenant) THEN
        RAISE EXCEPTION 'member identity is immutable';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(OLD.tenant, 0));
    DELETE FROM mog.sessions WHERE tenant=OLD.tenant
        AND (actor=OLD.actor OR initiator=OLD.actor);
    INSERT INTO mog.audit(at,tenant,actor,role,initiator,event)
        VALUES (floor(extract(epoch FROM clock_timestamp()))::bigint, OLD.tenant,
                OLD.actor, OLD.role, session_user, 'membership-invalidated');
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$;
REVOKE EXECUTE ON FUNCTION mog.invalidate_sessions() FROM PUBLIC;
CREATE TRIGGER membership_change BEFORE UPDATE OR DELETE ON mog.members
FOR EACH ROW EXECUTE FUNCTION mog.invalidate_sessions();

-- TRUNCATE skips row-level deletion triggers and would leave old grants usable.
CREATE FUNCTION mog.reject_bulk_reset() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'use transactional membership changes';
END;
$$;
REVOKE EXECUTE ON FUNCTION mog.reject_bulk_reset() FROM PUBLIC;
CREATE TRIGGER reject_bulk_reset BEFORE TRUNCATE ON mog.members
FOR EACH STATEMENT EXECUTE FUNCTION mog.reject_bulk_reset();

-- Missing scope matches no tenants. The application role must never own these objects.
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['members','sessions','budget','studies','audit','outbox'] LOOP
        EXECUTE format('ALTER TABLE mog.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY scoped ON mog.%I TO mog_api USING (tenant = current_setting(''mog.tenant'', true)) WITH CHECK (tenant = current_setting(''mog.tenant'', true))',
            t);
    END LOOP;
END;
$$;
GRANT USAGE ON SCHEMA mog TO mog_api;
GRANT SELECT ON mog.schema_version, mog.members TO mog_api;
GRANT SELECT, INSERT, DELETE ON mog.sessions TO mog_api;
GRANT UPDATE(touched) ON mog.sessions TO mog_api;
GRANT SELECT, INSERT, UPDATE ON mog.budget TO mog_api;
GRANT SELECT, INSERT ON mog.studies, mog.audit, mog.outbox TO mog_api;
COMMIT;
