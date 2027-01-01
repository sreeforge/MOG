-- Run on the fenced destination as the migration owner, with stop-on-error.
-- Sequence state is outside a transaction snapshot. Keep ALL writers stopped.
-- No nextval, setval, GRANT or data changes. Gaps from aborted writes are valid.
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog, pg_temp;
SET LOCAL statement_timeout = '30s';
SET LOCAL lock_timeout = '3s';
SET LOCAL row_security = off;
DO $$
DECLARE
    target regclass;
    col text;
    generator regclass;
    watermark bigint;
    last_id bigint;
    used boolean;
    ceiling bigint;
BEGIN
    IF pg_is_in_recovery() OR current_user = 'mog_api' THEN
        RAISE EXCEPTION 'check as owner on the recovered writer';
    END IF;
    FOR target, col IN SELECT * FROM (VALUES
        ('mog.studies'::regclass, 'rowid'),
        ('mog.audit'::regclass, 'seq'),
        ('mog_planning.energy_cases'::regclass, 'rowid'),
        ('mog_planning.energy_revisions'::regclass, 'rowid'),
        ('mog_planning.audit'::regclass, 'seq')
    ) AS expected(rel, attr)
    LOOP
        generator := pg_get_serial_sequence(target::text, col)::regclass;
        SELECT s.seqmax INTO STRICT ceiling
        FROM pg_sequence s JOIN pg_attribute a ON a.attrelid = target
        WHERE s.seqrelid = generator AND s.seqincrement = 1 AND s.seqcache = 1
              AND s.seqmin = 1 AND NOT s.seqcycle AND a.attname = col
              AND a.attidentity = 'a' AND a.atttypid = 'int8'::regtype;
        EXECUTE format('SELECT coalesce(max(%I),0) FROM %s', col, target) INTO watermark;
        EXECUTE format('SELECT last_value, is_called FROM %s', generator) INTO STRICT last_id, used;
        IF last_id >= ceiling OR last_id < watermark OR (last_id = watermark AND NOT used) THEN
            RAISE EXCEPTION 'identity sequence unsafe for %', target;
        END IF;
    END LOOP;
END;
$$;
COMMIT;
