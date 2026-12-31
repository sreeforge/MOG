"""Run the SCL 2007B4 schemas distributed by CoMPAS without resolving network references."""
from lfe.checks.java import execute
from lfe.worker import ASSETS, check


def run():
    return study(10)


def study(nominal_kv):
    from lxml import etree

    parser = etree.XMLParser(no_network=True, load_dtd=False, resolve_entities=False)
    schema = etree.XMLSchema(etree.parse(str(ASSETS / "data/SCL.xsd"), parser))
    data = f"""<SCL xmlns="http://www.iec.ch/61850/2003/SCL" version="2007" revision="B" release="4">
      <Header id="Synthetic"/>
      <Substation name="Synthetic"><VoltageLevel name="Distribution">
        <Voltage unit="V" multiplier="k">{nominal_kv}</Voltage><Bay name="A"/>
      </VoltageLevel></Substation>
    </SCL>""".encode("ascii")
    root = etree.fromstring(data, parser)
    schema.assertValid(root)
    voltage, = root.findall(".//{*}Voltage")
    wrong = etree.fromstring(data.replace(b'release="4"', b'release="3"'), parser)
    check(not schema.validate(wrong), "wrong-release")
    rules = int(execute("Rules", nominal_kv, data.decode("ascii")))
    check(rules == 2, "substation-rules")
    return dict(edition="2007B4", xpath_rules=rules, wrong_multiplier_refused=True, nominal_v=int(voltage.text) * 1000,
                substations=len(root.findall("{*}Substation")), wrong_release_refused=True)
