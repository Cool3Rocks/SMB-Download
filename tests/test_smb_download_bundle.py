import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("build_smb_download", Path(__file__).resolve().parents[1] / "tools/build_smb_download.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.vendor = Path(self.temp.name)

    def manifest(self, versions):
        (self.vendor / "bundled-wheels.txt").write_text("Decky Python: " + ", ".join(versions) + "\n", encoding="utf-8")

    def native(self, version):
        (self.vendor / ("_cffi_backend.cpython-" + version.replace(".", "") + "-x86_64-linux-gnu.so")).write_bytes(b"test")

    def test_old_cp311_cache_cannot_be_used_for_decky_4(self):
        self.manifest(("3.11",))
        self.native("3.11")
        self.assertFalse(build.vendor_matches(self.vendor, ("3.11", "3.14")))

    def test_manifest_alone_cannot_claim_cp314_support(self):
        self.manifest(("3.11", "3.14"))
        self.native("3.11")
        with self.assertRaisesRegex(RuntimeError, "CFFI"):
            build.validate_vendor(self.vendor, ("3.11", "3.14"))
        self.native("3.14")
        self.assertTrue(build.vendor_matches(self.vendor, ("3.11", "3.14")))

    def test_missing_or_empty_manifest_is_not_a_valid_cache(self):
        self.assertFalse(build.vendor_matches(self.vendor, ("3.14",)))
        (self.vendor / "bundled-wheels.txt").write_text("")
        self.assertFalse(build.vendor_matches(self.vendor, ("3.14",)))

    def test_shared_libraries_and_python_packages_are_required(self):
        versions = ("3.11", "3.14")
        self.manifest(versions)
        for version in versions:
            self.native(version)
        for name in ("smbclient", "smbprotocol", "cffi", "cryptography", "spnego", "pycparser"):
            package = self.vendor / name
            package.mkdir()
            (package / "__init__.py").write_text("")
        with self.assertRaisesRegex(RuntimeError, "cryptography"):
            build.validate_vendor(self.vendor, versions)
        (self.vendor / "cryptography/_rust.abi3.so").write_bytes(b"test")
        build.validate_vendor(self.vendor, versions)


if __name__ == "__main__":
    unittest.main()
