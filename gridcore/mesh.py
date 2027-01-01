"""Istio sidecar profile. The ingress gateway passes the original TLS connection through."""
from urllib.parse import urlsplit

from lfe.kubernetes import resource
from .topology import APP, EDGE, GATEWAY, LABEL

NETWORK = "networking.istio.io/v1"
SECURITY = "security.istio.io/v1"


def objects(plan):
    ns = plan.name
    selector = dict(matchLabels={LABEL: APP})
    peer = "cluster.local/ns/" + EDGE + "/sa/" + GATEWAY
    host = urlsplit(plan.origin).hostname
    public_port = urlsplit(plan.origin).port or 443
    yield resource(SECURITY, "PeerAuthentication", APP, ns,
                   spec=dict(selector=selector, mtls=dict(mode="STRICT")))
    yield resource(SECURITY, "AuthorizationPolicy", "gateway-only", ns,
                   spec=dict(selector=selector, action="ALLOW", rules=[{
                       "from": [dict(source=dict(principals=[peer]))],
                       "to": [dict(operation=dict(ports=["8443"]))]}]))
    # Keep these objects under the separately administered gateway namespace.
    # The inner client TLS session reaches MOG unchanged. The outer connection
    # authenticates the gateway workload to the API sidecar.
    yield resource(NETWORK, "Gateway", ns, EDGE,
                   spec=dict(selector={LABEL: GATEWAY}, servers=[dict(
                       port=dict(number=public_port, name="tls-" + ns, protocol="TLS"),
                       hosts=["./" + host], tls=dict(mode="PASSTHROUGH"))]))
    yield resource(NETWORK, "VirtualService", ns, EDGE,
                   spec=dict(hosts=[host], gateways=[ns], exportTo=["."], tls=[dict(
                       match=[dict(port=public_port, sniHosts=[host])],
                       route=[dict(destination=dict(host=plan.fqdn, port=dict(number=8443)))])]))
    yield resource(NETWORK, "DestinationRule", ns, EDGE,
                   spec=dict(host=plan.fqdn, exportTo=["."], trafficPolicy=dict(
                       tls=dict(mode="ISTIO_MUTUAL"))))
