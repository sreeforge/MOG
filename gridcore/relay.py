"""Optional host-injected Kafka boundary. No clients, connections or background tasks on import."""
from lfe.catalog import require
from . import changes


def topic(stream):
    require(changes.token(stream), "invalid-stream")
    return "mog.synthetic.review.v1." + stream


def publish(db, stream, raw, producer):
    """One trusted publisher per stream, an exclusive local checkpoint and acks=all."""

    def deliver(page):
        confirmed = []

        def acknowledge(error, msg):
            confirmed.append(error is None and msg.topic() == topic(stream)
                             and msg.partition() == 0 and msg.offset() >= 0
                             and msg.key() == stream.encode("ascii"))

        producer.produce(topic(stream), partition=0, key=stream.encode("ascii"),
                         value=page, on_delivery=acknowledge)
        require(producer.flush(15) == 0 and confirmed == [True], "unconfirmed-publication")

    return changes.accept(db, stream, raw, "publish", deliver)


def consume(db, stream, msg, consumer):
    """Process in offset order with both automatic commits and automatic offset storage off."""
    require(msg is not None and msg.error() is None and msg.topic() == topic(stream)
            and msg.key() == stream.encode("ascii") and msg.partition() == 0
            and msg.offset() >= 0, "unexpected-message")
    raw = msg.value()
    result = changes.accept(db, stream, raw, "consume")
    # The durable local transaction precedes the commit. A lost commit can cause redelivery.
    confirmed = consumer.commit(message=msg, asynchronous=False)
    require(len(confirmed) == 1 and confirmed[0].error is None and confirmed[0].partition == 0
            and confirmed[0].topic == topic(stream) and confirmed[0].offset == msg.offset() + 1,
            "unconfirmed-offset")
    return dict(result, next_offset=msg.offset() + 1)
