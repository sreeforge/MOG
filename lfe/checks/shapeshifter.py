"""Round-trip a synthetic UFTP flexibility interval and its receipt locally."""
from lfe.worker import ASSETS, check


def run():
    return study(5, 2)


def study(first_isp, isp_count):
    from lxml import etree
    from shapeshifter_uftp.transport import from_xml, to_xml
    from shapeshifter_uftp.uftp import destination_map
    from shapeshifter_uftp.uftp.enums import AcceptedRejected, AvailableRequested
    from shapeshifter_uftp.uftp.messages.flex_request import FlexRequest, FlexRequestISP, FlexRequestResponse
    from xsdata.models.datatype import XmlDate, XmlDuration

    dso, aggregator = "network.invalid", "portfolio.invalid"
    thread = "00000000-0000-4000-8000-000000000001"
    isp = FlexRequestISP(disposition=AvailableRequested.REQUESTED, min_power=1000,
                         max_power=3000, start=first_isp, duration=isp_count)
    request = FlexRequest(sender_domain=dso, recipient_domain=aggregator, time_zone="Europe/London",
                          message_id="00000000-0000-4000-8000-000000000002", conversation_id=thread,
                          time_stamp="2024-12-31T12:00:00Z", expiration_date_time="2024-12-31T14:00:00Z",
                          congestion_point="ean.000000000000", revision=1, period=XmlDate(2025, 1, 1),
                          isp_duration=XmlDuration("PT15M"), isps=[isp])

    def exchange(message):
        role = destination_map[type(message)]
        check(role in ("AGR", "DSO"), "unexpected-destination")
        schema = ASSETS / "data" / ("UFTP-" + role.lower() + ".xsd")
        reader = etree.XMLParser(no_network=True, resolve_entities=False, load_dtd=False)
        rules = etree.XMLSchema(etree.parse(str(schema), reader))
        payload = to_xml(message).encode()
        element = etree.fromstring(payload, reader)
        rules.assertValid(element)
        restored = from_xml(payload)
        check(restored == message, "uftp-round-trip")
        del element.attrib["MessageID"]
        check(not rules.validate(element), "missing-id-accepted")
        return restored

    received = exchange(request)
    reply = exchange(FlexRequestResponse(
        sender_domain=received.recipient_domain, recipient_domain=received.sender_domain,
        message_id="00000000-0000-4000-8000-000000000003", time_stamp="2024-12-31T12:00:01Z",
        conversation_id=received.conversation_id, flex_request_message_id=received.message_id,
        result=AcceptedRejected.ACCEPTED))
    check(reply.flex_request_message_id == request.message_id and reply.conversation_id == thread
          and reply.result == AcceptedRejected.ACCEPTED, "response-reference")
    interval, = received.isps
    return dict(first_isp=interval.start, isp_count=interval.duration, window_minutes=interval.duration * 15,
                min_power=interval.min_power, max_power=interval.max_power,
                response_matched=True, missing_id_refused=True)
