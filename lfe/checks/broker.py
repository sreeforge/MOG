"""Single disposable KRaft process on guest loopback, solely for the synthetic service lab."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import time
import uuid

from lfe.events import TOPIC
from lfe.worker import ASSETS, check

ENDPOINT = "127.0.0.1:19092"
SETTINGS = """process.roles=broker,controller
node.id=1
controller.quorum.bootstrap.servers=127.0.0.1:19093
listeners=PLAINTEXT://127.0.0.1:19092,CONTROLLER://127.0.0.1:19093
advertised.listeners=PLAINTEXT://127.0.0.1:19092,CONTROLLER://127.0.0.1:19093
controller.listener.names=CONTROLLER
inter.broker.listener.name=PLAINTEXT
listener.security.protocol.map=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT
num.network.threads=2
num.io.threads=2
num.partitions=1
offsets.topic.num.partitions=1
offsets.topic.replication.factor=1
transaction.state.log.replication.factor=1
transaction.state.log.min.isr=1
auto.create.topics.enable=false
log.segment.bytes=10485760
"""


def create_topic(process):
    from confluent_kafka.admin import AdminClient, NewTopic

    client = AdminClient({"bootstrap.servers": ENDPOINT, "log_level": 0})
    deadline = time.monotonic() + 45
    while process.poll() is None and time.monotonic() < deadline:
        try:
            if client.list_topics(timeout=1).brokers:
                break
        except Exception:
            continue
    else:
        raise ValueError("broker-not-ready")
    topic = NewTopic(TOPIC, num_partitions=1, replication_factor=1)
    client.create_topics([topic], request_timeout=15)[TOPIC].result(timeout=20)


@contextmanager
def broker(work):
    check(os.listdir("/sys/class/net") == ["lo"], "disconnected-guest")
    work = Path(work)
    kafka = ASSETS / "kafka"
    java = [ASSETS / "jdk/bin/java", "-Xms128m", "-Xmx384m", "-XX:ActiveProcessorCount=1",
            "-Djava.net.preferIPv4Stack=true", "-Dkafka.logs.dir=" + str(work),
            "-Dlog4j2.configurationFile=" + str(kafka / "config/log4j2.yaml"),
            "-cp", str(kafka / "libs/*")]
    cfg = work / "server.properties"
    cfg.write_text(SETTINGS + "log.dirs=" + str(work / "data") + "\n")
    init = [*java, "kafka.tools.StorageTool", "format", "--standalone", "-t",
            "MkU3OEVBNTcwNTJENDM2Qk", "-c", cfg]
    with (work / "broker.log").open("xb") as stream:
        options = dict(cwd=work, stdout=stream, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        subprocess.run(init, check=True, timeout=30, **options)
        process = subprocess.Popen([*java, "kafka.Kafka", cfg], **options)
        try:
            create_topic(process)
            yield
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=25)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise


def send(journal):
    from confluent_kafka import Producer

    producer = Producer({"bootstrap.servers": ENDPOINT, "enable.idempotence": True,
                         "acks": "all", "message.timeout.ms": 15000, "log_level": 0})
    return journal.relay(producer)


def receive(journal, count):
    from confluent_kafka import Consumer, TopicPartition

    consumer = Consumer({"bootstrap.servers": ENDPOINT, "group.id": str(uuid.uuid4()),
                         "enable.auto.commit": False, "enable.auto.offset.store": False,
                         "auto.offset.reset": "earliest", "log_level": 0})
    accepted = []
    partition = TopicPartition(TOPIC, 0)
    try:
        consumer.assign([TopicPartition(TOPIC, 0, 0)])
        for offset in range(count):
            msg = consumer.poll(15)
            check(msg is not None and msg.error() is None and msg.offset() == offset, "delivery")
            added = journal.accept(msg.topic(), msg.key().decode("ascii"), msg.value())
            accepted.append(added)
            # The SQL transaction has committed, so acknowledging this offset is now safe.
            committed, = consumer.commit(message=msg, asynchronous=False)
            check(committed.error is None and committed.offset == offset + 1, "offset-acknowledgement")
        stored, = consumer.committed([partition], timeout=15)
        check(stored.error is None and stored.offset == count, "broker-offset")
    finally:
        consumer.close()
    return accepted
