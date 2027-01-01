"""Exercise the optional relay against one temporary loopback broker and real review pages."""
import argparse
from contextlib import closing
from importlib.metadata import version
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from energy import examples
from lfe.catalog import encode, require
from postgres import qualification as client
from . import changes, relay, workspace


def exercise():
    require(sys.platform == "linux" and os.geteuid() == 65532 and
            os.listdir("/sys/class/net") == ["lo"] and version("confluent-kafka") == "2.16.2",
            "isolated-guest-required")
    from confluent_kafka import Consumer, Producer, TopicPartition
    from confluent_kafka.admin import AdminClient, NewTopic
    from lfe.checks import broker

    with TemporaryDirectory(prefix="mog-stream-", dir="/tmp") as tmp:
        root = Path(tmp)
        app = workspace.Workspace(root / "studies", client.ORIGIN, "north", "b" * 32,
                                  {"person": ("north", "analyst")}, lambda: examples.RECORDED + 8)
        session = client.login(app, "person")
        code, case, _ = client.invoke(app, "person", "energy/cases", examples.example("fleet"), session)
        require(code == 201, "capture")
        stream = app.stream
        name = relay.topic(stream)
        page = encode(client.invoke(app, "person", "energy/changes", session=session)[1])
        note = dict(action="note", reason="assumptions", head=case["acknowledged_head"])
        code, _, _ = client.invoke(app, "person", "energy/cases/" + case["id"] + "/reviews",
                                   note, session, key=client.KEY + "note")
        require(code == 201, "review")
        expanded = encode(client.invoke(app, "person", "energy/changes", session=session)[1])
        options = {"bootstrap.servers": broker.ENDPOINT, "log_level": 0}
        with broker.broker(tmp):
            admin = AdminClient(options)
            admin.create_topics([NewTopic(name, num_partitions=1, replication_factor=1)],
                                request_timeout=10)[name].result(timeout=15)
            producer = Producer(dict(options, **{"enable.idempotence": True,
                                                  "acks": "all", "message.timeout.ms": 10000}))
            # Simulate a lost publication checkpoint. A replacement publishes the same bytes.
            for index in (1, 2):
                with closing(sqlite3.connect(root / f"sender-{index}")) as db:
                    require(relay.publish(db, stream, page, producer)["added"] == 1, "publication")
                    require(relay.publish(db, stream, page, producer)["added"] == 0, "local-replay")
                    if index == 2:
                        require(relay.publish(db, stream, expanded, producer)["added"] == 1, "overlap")
            read_options = dict(options, **{"group.id": "review-test", "enable.auto.commit": False,
                                            "enable.auto.offset.store": False})
            consumer = Consumer(read_options)
            accepted = []
            try:
                consumer.assign([TopicPartition(name, 0, 0)])
                for index in range(3):
                    if index == 2:
                        consumer.close()
                        consumer = Consumer(read_options)
                        stored, = consumer.committed([TopicPartition(name, 0)], timeout=10)
                        require(stored.error is None and stored.offset == index, "consumer-restart")
                        consumer.assign([stored])
                    message = consumer.poll(15)
                    require(message is not None and message.offset() == index, "message")
                    with closing(sqlite3.connect(root / "receiver")) as db:
                        ack = relay.consume(db, stream, message, consumer)
                        accepted.append(ack["added"])
                        require(ack["next_offset"] == index + 1, "offset")
                require(accepted == [1, 0, 1] and ack["total"] == 2, "deduplication")
                position, = consumer.committed([TopicPartition(name, 0)], timeout=10)
                require(position.error is None and position.offset == 3, "committed-offset")
            finally:
                consumer.close()
        with closing(sqlite3.connect(root / "receiver")) as db:
            state = changes.checkpoint(db, stream, "consume")
            require(state["total"] == 2 and state["cursor"] == ack["cursor"], "durability")
    require(not root.exists(), "lab-directory")
    return dict(status="matched", broker_count=1, partitions=1, committed_offset=3,
                additions=accepted, unique_events=2, consumer_restart=True, multi_broker_tested=False,
                transport_security_tested=False, operational_authority=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--run-disposable-lab", action="store_true")
    if not parser.parse_args().run_disposable_lab:
        print('{"status":"disabled"}')
        return 0
    os.umask(0o077)
    try:
        result = exercise()
    except Exception:
        print('{"status":"withheld"}')
        return 2
    print(encode(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
