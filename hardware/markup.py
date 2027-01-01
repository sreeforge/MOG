"""Bounded ASCII XML fragments. Namespace strings are identities only."""
import re
import xml.etree.ElementTree as ET

from lfe.catalog import require


def tree(data, root_tag, kind, *, size=60000, nodes=300):
    require(type(data) is str and data.isascii() and 0 < len(data) <= size, kind+"-text")
    data = re.sub(r'^<\?xml version="1\.0"(?: encoding="UTF-8")?\?>', "", data, count=1)
    require("<!" not in data and "<?" not in data and "&" not in data, kind+"-markup")
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, ValueError):
        raise ValueError(kind+"-syntax") from None
    require(sum(1 for _ in root.iter()) <= nodes, kind+"-node-count")
    require(root.tag == root_tag, kind+"-namespace")
    return root
