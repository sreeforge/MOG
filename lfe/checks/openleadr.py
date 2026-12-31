"""Exercise an in-memory OpenADR cancellation. No VTN listener, VEN connection or field event."""
import asyncio
from datetime import datetime, timedelta, timezone

from lfe.worker import check


def run():
    return study(2)


def study(reply_limit):
    return asyncio.run(exchange(reply_limit))


async def exchange(reply_limit):
    from openleadr import enums, errors, messaging, objects
    from openleadr.service.event_service import EventService

    def wire(name, **body):
        raw = messaging.create_message(name, **body)
        messaging.validate_xml_schema(raw)
        kind, parsed = messaging.parse_message(raw)
        check(kind == name, "message-format")
        return parsed

    ven, key = "simulated-building", "test-cancellation"
    values = dict(request_id="study-1", ven_id=ven, reply_limit=reply_limit)
    kind = "oadrRequestEvent"
    data = wire(kind, **values)
    check(data == values, "event-identity")
    service = EventService("simulated-vtn")
    response, fields = await service.handle_message(kind, data)
    parsed = wire(response, **fields)
    status = parsed["response"]
    check(response == "oadrResponse" and status["request_id"] == values["request_id"]
          and status["response_code"] == 200 and parsed["ven_id"] == ven, "empty-queue-response")

    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    quarter = timedelta(minutes=15)
    descriptor = objects.EventDescriptor(event_id=key, modification_number=1, market_context="https://synthetic.invalid/lab",
                                         event_status="cancelled", created_date_time=start,
                                         modification_date_time=start, test_event=True)
    signal = objects.EventSignal(signal_name="SIMPLE", signal_type="level", signal_id="example",
                                 intervals=[objects.Interval(start, quarter, 0, uid=0)], current_value=0)
    event = objects.Event(event_descriptor=descriptor, event_signals=[signal], targets=[objects.Target(ven_id=ven)])
    # Event construction derives a time-dependent initial status. Cancel the
    # synthetic event before it enters the queue so it is never active.
    event.event_descriptor.event_status = enums.EVENT_STATUS.CANCELLED
    seen = []
    service.events[ven] = [event]
    service.event_callbacks[key] = (event, lambda **kw: seen.append(kw))
    message, payload = await service.handle_message(kind, data)
    check(message == "oadrDistributeEvent", "event-service")
    sent = wire(message, **payload)
    item, = sent["events"]
    desc = item["event_descriptor"]
    check(desc["event_status"] == "cancelled" and desc["event_id"] == key
          and desc["modification_number"] == 1 and item["active_period"]["duration"] == quarter,
          "cancelled-test-event")

    answer = dict(response_code=200, response_description="OK", request_id=sent["request_id"],
                  event_id=key, modification_number=1, opt_type="optOut")
    reply = wire("oadrCreatedEvent", ven_id=ven, event_responses=[answer],
                 response=dict(response_code=200, response_description="OK", request_id=""))
    mismatch = dict(reply, event_responses=[dict(answer, modification_number=0)])
    try:
        await service.created_event(mismatch)
    except errors.InvalidIdError:
        check(not seen and len(service.events[ven]) == 1, "mismatched-response")
    else:
        raise ValueError("modification-number-required")
    ack, body = await service.handle_message("oadrCreatedEvent", reply)
    check(ack == "oadrResponse" and wire(ack, **body)["response"]["response_code"] == 200
          and seen == [dict(ven_id=ven, event_id=key, opt_type="optOut")]
          and not service.events[ven] and key not in service.event_callbacks, "cancellation-acknowledgement")
    return dict(message=kind, reply_limit=data["reply_limit"], version="2.0b", acknowledgement=ack,
                response_code=status["response_code"], distribution=message, status=desc["event_status"],
                opted=seen[0]["opt_type"], remaining=len(service.events[ven]), stale_response_refused=True)
