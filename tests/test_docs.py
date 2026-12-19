import re
import unittest
from pathlib import Path


class DocumentationTests(unittest.TestCase):
    def test_relative_links(self):
        root = Path(__file__).resolve().parents[1]
        for page in root.rglob("*.md"):
            for link in re.findall(r'\]\(([^)]+)\)', page.read_text()):
                if link.startswith(("https://", "http://", "#")):
                    continue
                target = (page.parent / link.split("#")[0]).resolve()
                self.assertTrue(target.is_relative_to(root) and target.exists(),
                                f"{page.name} links to {link}")

    def test_figure_has_no_external_resources(self):
        from xml.etree import ElementTree

        root = Path(__file__).resolve().parents[1]
        svg = ElementTree.parse(root / "docs" / "experiment.svg")
        for node in svg.iter():
            tag = node.tag.split("}")[-1]
            self.assertIn(tag, {"svg", "title", "desc", "defs", "pattern", "rect",
                                "circle", "path", "text", "g"})
            for name, value in node.attrib.items():
                self.assertFalse(name.startswith("on") or name.endswith("href"))
                if "url(" in value:
                    self.assertIn(value, {"url(#a)", "url(#b)", "url(#c)"})
