"""Private deployment configuration must stay optional for local UI use."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from bumo import crypto


class ProtocolConfigTest(unittest.TestCase):
    def test_environment_configuration(self):
        with mock.patch.object(crypto, "APP_SECRET", ""), mock.patch.dict(os.environ, {"FLORTRACE_APP_SECRET": "fixture-only-value"}):
            self.assertEqual(crypto.load_app_secret(), "fixture-only-value")

    def test_private_file_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private.json"
            path.write_text(json.dumps({"app_secret": "file-fixture-only"}), encoding="utf-8")
            with mock.patch.object(crypto, "APP_SECRET", ""), mock.patch.dict(os.environ, {"FLORTRACE_APP_SECRET": "", "FLORTRACE_PROTOCOL_CONFIG": str(path)}):
                self.assertEqual(crypto.load_app_secret(), "file-fixture-only")

    def test_missing_configuration_fails_only_when_signing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "missing.json"
            with mock.patch.object(crypto, "APP_SECRET", ""), mock.patch.dict(os.environ, {"FLORTRACE_APP_SECRET": "", "FLORTRACE_PROTOCOL_CONFIG": str(path)}):
                with self.assertRaises(RuntimeError):
                    crypto.sign(123, "fixture")
                self.assertIsInstance(crypto.make_uuid(), str)

    def test_invalid_configuration_does_not_expose_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private.json"
            path.write_text("private-broken-payload", encoding="utf-8")
            with mock.patch.object(crypto, "APP_SECRET", ""), mock.patch.dict(os.environ, {"FLORTRACE_APP_SECRET": "", "FLORTRACE_PROTOCOL_CONFIG": str(path)}):
                with self.assertRaises(RuntimeError) as error:
                    crypto.load_app_secret()
                self.assertNotIn("private-broken-payload", str(error.exception))
