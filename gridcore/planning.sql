-- Add once after postgres/schema.sql v2, as its migration owner, with the API drained.
-- No change to the original transfer data, grants, audit foreign key or API version.
BEGIN;
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL lock_timeout = '5s';
DO $$
BEGIN
    IF (SELECT version FROM mog.schema_version) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION 'transfer v2 required';
    END IF;
END;
$$;
CREATE SCHEMA mog_planning;
REVOKE ALL ON SCHEMA mog_planning FROM PUBLIC;
CREATE TABLE mog_planning.version (version integer PRIMARY KEY CHECK (version = 1));
INSERT INTO mog_planning.version VALUES (1);

-- Provision independently of the application. Pin all replicas to one generation.
CREATE TABLE mog_planning.workspaces (
    tenant text PRIMARY KEY CHECK (tenant <> ''), origin text NOT NULL,
    generation text NOT NULL UNIQUE CHECK (generation ~ '^[a-f0-9]{32}$'),
    case_limit integer NOT NULL CHECK (case_limit BETWEEN 1 AND 2048)
);
ALTER TABLE mog_planning.workspaces ENABLE ROW LEVEL SECURITY;
CREATE POLICY registered ON mog_planning.workspaces FOR SELECT TO mog_api
    USING (tenant = current_setting('mog.tenant', true));
GRANT SELECT ON mog_planning.workspaces TO mog_api;

CREATE TABLE mog_planning.energy_cases (
    tenant text NOT NULL, id text NOT NULL CHECK (id ~ '^[a-f0-9]{32}$'),
    created bigint NOT NULL, actor text NOT NULL, artifact bytea NOT NULL,
    checksum text NOT NULL CHECK (checksum ~ '^[a-f0-9]{64}$'),
    rowid bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    PRIMARY KEY (tenant,id),
    FOREIGN KEY (tenant) REFERENCES mog_planning.workspaces(tenant)
);
CREATE INDEX recent ON mog_planning.energy_cases(tenant,created DESC,rowid DESC);

-- One committed revision is also one notification. A second write to a broker
-- is never needed to acknowledge a capture or a review.
CREATE TABLE mog_planning.energy_revisions (
    tenant text NOT NULL, id text NOT NULL, seq integer NOT NULL CHECK (seq >= 0),
    actor text NOT NULL, nonce text NOT NULL, operation text NOT NULL,
    entry bytea NOT NULL, head text NOT NULL CHECK (head ~ '^[a-f0-9]{64}$'),
    notification bytea NOT NULL, rowid bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    PRIMARY KEY (tenant,id,seq), UNIQUE (tenant,actor,nonce), UNIQUE (tenant,head),
    FOREIGN KEY (tenant,id) REFERENCES mog_planning.energy_cases(tenant,id)
);
CREATE INDEX delivery ON mog_planning.energy_revisions(tenant,rowid);

-- The planning path resolves audit here. Session and transfer routes retain
-- mog.audit. Scope changes only inside the transaction, after base role checks.
CREATE TABLE mog_planning.audit (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, at bigint NOT NULL,
    tenant text NOT NULL, actor text NOT NULL, role text NOT NULL,
    initiator text NOT NULL, event text NOT NULL, study_id text,
    FOREIGN KEY (tenant,study_id) REFERENCES mog_planning.energy_cases(tenant,id)
);
CREATE INDEX audit_case ON mog_planning.audit(tenant,study_id,seq);

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['energy_cases','energy_revisions','audit'] LOOP
        EXECUTE format('ALTER TABLE mog_planning.%I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY scoped ON mog_planning.%I TO mog_api USING (tenant = current_setting(''mog.tenant'', true)) WITH CHECK (tenant = current_setting(''mog.tenant'', true))',
            t);
    END LOOP;
END;
$$;
GRANT USAGE ON SCHEMA mog_planning TO mog_api;
GRANT SELECT ON mog_planning.version TO mog_api;
GRANT SELECT,INSERT ON mog_planning.energy_cases, mog_planning.energy_revisions,
    mog_planning.audit TO mog_api;
COMMIT;
