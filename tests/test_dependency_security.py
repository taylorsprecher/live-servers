"""Keep native and standalone service installs above audited security floors."""

from importlib.metadata import version
from pathlib import Path
import tomllib
import unittest

from packaging.requirements import Requirement
from packaging.version import Version


ROOT = Path(__file__).resolve().parent.parent
FLOORS = {
    "anyio": "4.14.2",
    "certifi": "2026.10.19",
    "h11": "0.16.0",
    "idna": "3.15",
}
VULNERABLE = {
    "anyio": "4.9.0",
    "certifi": "2026.7.22",
    "h11": "0.9.0",
    "idna": "3.9.0",
}
SERVICE_MANIFESTS = (
    "services/maclan/backend/requirements.txt",
    "services/wyze-bridge/backend/requirements.txt",
    "services/xbox-cloud-saves/backend/requirements.txt",
    "services/xbox-cloud-saves/backend/requirements-dev.txt",
    "services/fastapi-app/requirements.txt",
)


class DependencySecurityTests(unittest.TestCase):
    def assert_security_floors(self, lines, names):
        requirements = {
            req.name: req
            for raw in lines
            if (line := raw.strip()) and not line.startswith("#")
            for req in (Requirement(line),)
        }
        for name in names:
            with self.subTest(package=name):
                self.assertIn(name, requirements)
                specifier = requirements[name].specifier
                self.assertNotIn(Version(VULNERABLE[name]), specifier)
                lower_bounds = [
                    Version(spec.version)
                    for spec in specifier
                    if spec.operator in (">=", "==") and "*" not in spec.version
                ]
                self.assertTrue(
                    any(bound >= Version(FLOORS[name]) for bound in lower_bounds),
                    f"{name} must require at least {FLOORS[name]}",
                )

    def test_standalone_service_security_floors(self):
        for path in SERVICE_MANIFESTS:
            with self.subTest(manifest=path):
                names = set(FLOORS)
                if not path.endswith("requirements-dev.txt"):
                    names.remove("certifi")  # Only HTTPX pulls in certifi.
                self.assert_security_floors(
                    (ROOT / path).read_text().splitlines(), names
                )

    def test_native_manifest_security_floors(self):
        manifest = tomllib.loads((ROOT / "pyproject.toml").read_text())
        self.assert_security_floors(manifest["project"]["dependencies"], FLOORS)

    def test_native_lock_and_installed_packages_are_patched(self):
        lock = tomllib.loads((ROOT / "uv.lock").read_text())
        locked = {p["name"]: p["version"] for p in lock["package"]}
        for name, floor in FLOORS.items():
            with self.subTest(package=name):
                self.assertGreaterEqual(Version(locked[name]), Version(floor))
                self.assertGreaterEqual(Version(version(name)), Version(floor))
