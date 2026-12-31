"""Run two native meter adapters, two SQL outboxes and an idempotent Kafka consumer."""
from pathlib import Path
import tempfile

from lfe import measurements
from lfe.catalog import encode, identity
from lfe.checks import broker, cds_customer_data, rtdip
from lfe.events import Journal, local
from lfe.routing import Pipeline
from lfe.study import template
from lfe.worker import architecture, check, receipt
from postgres import qualification

PAIR = ["cds-customer-data", "rtdip"]


def observations():
    adapters = dict(zip(PAIR, [cds_customer_data, rtdip], strict=True))
    fixed = [receipt(identity(k, architecture()), adapter.run()) for k, adapter in adapters.items()]
    study = template(PAIR, alternate=True)
    run = Pipeline(study)
    while task := run.next_task():
        key = task["project"]
        data = adapters[key].study(**task["parameters"])
        run.accept(receipt(identity(key, architecture()), data, task))
    check(run.report()["routes"] == {"rtdip": {"readings_kwh": "cds-customer-data"}},
          "meter-transfer")
    return [(fixed, None), (list(run.records.values()), study)]


def compare_outboxes(connect, restart, cases=None):
    if cases is None:
        cases = observations()
    count = len(cases)
    check(1 <= count <= 2, "case-count")

    def store(journal, records, doc):
        names = [row["project"] for row in records]
        return journal.enqueue(names, records, study=doc)

    with tempfile.TemporaryDirectory(prefix="depot-") as tmp:
        database = Path(tmp) / "study.sqlite"
        with local(database) as sqlite:
            first = [store(sqlite, records, doc) for records, doc in cases]
            check(all(row["inserted"] for row in first), "first-event")
        keys = sorted(row["event_id"] for row in first)
        check(len(set(keys)) == count, "distinct-events")
        with connect("owner") as pg:
            sink = Journal(pg, dialect="postgres")
            sink.initialize()
            for i, (records, doc) in enumerate(cases):
                check(store(sink, records, doc) == first[i], "backend-event")
        restart()
        with local(database) as sqlite, connect("owner") as pg:
            sink = Journal(pg, dialect="postgres")
            for journal in (sink, sqlite):
                for records, doc in cases:
                    check(not store(journal, records[::-1], doc)["inserted"], "retry")
            check(sqlite.pending() == sink.pending() and len(sink.pending()) == count, "outbox-agreement")
            with broker.broker(tmp):
                # Both producers send the same events, simulating replay after a lost acknowledgement.
                for journal in (sqlite, sink):
                    check(broker.send(journal) == keys, "relay")
                    check(journal.pending() == [], "acknowledgment")
                for journal in (sink, sqlite):
                    accepted = broker.receive(journal, 2 * count)
                    check(accepted == [True] * count + [False] * count, "consumer-replay")
        restart()
        with local(database) as sqlite, connect("owner") as pg:
            expected = {key: encode(measurements.read(sqlite, key)) for key in keys}
            for journal in (Journal(pg, dialect="postgres"), sqlite):
                inbox = journal.execute("SELECT event_id,payload FROM mog_lfe_inbox ORDER BY event_id")
                rows = [(k, text.encode("ascii")) for k, text in inbox.fetchall()]
                check(rows == [(k, journal.lookup(k)) for k in keys] and not journal.pending(), "durability")
                for key in keys:
                    check(encode(measurements.read(journal, key, inbox=True)) == expected[key],
                          "measurement-agreement")
    return dict(events=count, deliveries=2 * count, replayed_deliveries=2 * count, backends=["sqlite", "postgres"],
                broker="kafka", topic=broker.TOPIC, redelivery_deduplicated=True,
                postgres_restart=True, sqlite_reopen=True, consumer_offsets_verified=True,
                measurement_rows_verified=True)


def run():
    api = qualification.run()
    checks = qualification.disposable(compare_outboxes, qualification.DRIVER)
    return dict(api=api, journal=checks)
