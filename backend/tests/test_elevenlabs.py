"""Where the ElevenLabs API key is found."""

import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from yatta import elevenlabs
from yatta.config import settings


class EnvFileKeyTests(unittest.TestCase):
    def key(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "env"
            path.write_text(text)
            return elevenlabs.env_file_key(path)

    def test_the_named_key_wins(self):
        self.assertEqual(
            self.key("OTHER_KEY=other\nELEVENLABS_API_KEY=named\n"), "named"
        )

    def test_export_quotes_and_comments_are_understood(self):
        self.assertEqual(
            self.key("# ElevenLabs\nexport ELEVENLABS_API_KEY='quoted'\n"),
            "quoted",
        )
        self.assertEqual(self.key('export API_KEY="only"\n'), "only")

    def test_a_single_key_entry_is_used_but_two_are_ambiguous(self):
        self.assertEqual(self.key("USER=someone\nAPI_KEY=only\n"), "only")
        self.assertIsNone(self.key("A_KEY=one\nB_KEY=two\n"))
        self.assertIsNone(self.key("API_KEY=\n"))

    def test_a_missing_file_has_no_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(elevenlabs.env_file_key(Path(tmp) / "env"))


class ReadApiKeyTests(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.key_file, self.env_file = tmp / "api_key", tmp / "env"

    def read(self, configured=""):
        configured_settings = dataclasses.replace(
            settings, elevenlabs_api_key=configured
        )
        with mock.patch.object(elevenlabs, "settings", configured_settings):
            return elevenlabs.read_api_key(self.key_file, self.env_file)

    def test_settings_then_key_file_then_env_file(self):
        self.assertIsNone(self.read())
        self.env_file.write_text("ELEVENLABS_API_KEY=from-env-file\n")
        self.assertEqual(self.read(), "from-env-file")
        self.key_file.write_text("from-key-file\n")
        self.assertEqual(self.read(), "from-key-file")
        self.assertEqual(self.read(" from-settings "), "from-settings")


if __name__ == "__main__":
    unittest.main()
