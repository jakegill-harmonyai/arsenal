"""Check the public contracts from a clean checkout without installing module internals."""

import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads((ROOT / path).read_text())


def wire_schema(value):
    if isinstance(value, list):
        return [wire_schema(item) for item in value]
    if isinstance(value, dict):
        return {
            key: wire_schema(item)
            for key, item in value.items()
            if key not in {"title", "description", "examples"} or isinstance(item, dict)
        }
    return value


class PlatformInterfaces(unittest.TestCase):
    def test_application_contracts(self):
        """Both ends must accept the same values on save, evaluate and read."""
        ontology, registrar = [read(f"modules/{name}/apps/api/openapi.json")["components"]["schemas"] for name in ("ontology", "registrar")]
        for name in (
            "ApplicationRequirements", "Capability", "ApplicationInput", "InputField", "InputBinding",
            "ContractResource", "ContractWrite", "ContractRead", "InputEvaluation", "CapabilityStatus", "InputStatus",
        ):
            with self.subTest(schema=name):
                self.assertEqual(wire_schema(ontology[name]), wire_schema(registrar[name]))

    def test_hosted_navigation(self):
        """Route IDs in the workspace must be supplied by the selected web releases."""
        entries = {item["id"]: item for item in read("tests/integration/application.json")["products"]}
        for name in ("ontology", "registrar"):
            with self.subTest(product=name):
                pin = entries[name]
                declared = read(f"modules/{name}/apps/web/hosted/release.json")
                released = read(f"deploy/releases/{name}/hosted/{pin['version']}.json")
                for definition in (declared, released):
                    self.assertEqual((definition["id"], definition["version"]), (name, pin["version"]))
                    routes = {item["id"] for item in definition["routes"]}
                    for item in pin["navigation"]:
                        self.assertIn(item["route"], routes)
                self.assertEqual(released["sdk"], 1)

    def test_local_document_links(self):
        folders = ("deploy", "docs", "modules", "skills")
        pages = list(ROOT.glob("*.md"))
        for folder in folders:
            for directory, children, files in os.walk(ROOT / folder):
                children[:] = [p for p in children if not p.startswith(".") and p not in {"node_modules", "dist", "bin"}]
                pages.extend(Path(directory) / p for p in files if p.endswith(".md"))
        for page in pages:
            for url in re.findall(r"\]\(([^ )\n]+)\)", page.read_text()):
                path = url.partition("#")[0]
                if path and ":" not in path:
                    with self.subTest(document=page.relative_to(ROOT), link=url):
                        target = (page.parent / path).resolve()
                        self.assertTrue(target.is_relative_to(ROOT) and target.exists(), target)
