import json
import os
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from yatta import auth  # noqa: E402


class StudioAuthTests(unittest.TestCase):
    def test_password_hash_round_trip(self):
        record = auth.hash_password("correct horse battery")
        self.assertTrue(auth.verify_password("correct horse battery", record))
        self.assertFalse(auth.verify_password("correct horse batterY", record))
        self.assertNotEqual(
            auth.hash_password("same")["hash"],
            auth.hash_password("same")["hash"],
        )  # salted

    def test_tokens_expire_and_resist_tampering(self):
        secret = "ab" * 32
        token = auth.make_token(secret, now=1000)
        self.assertTrue(auth.verify_token(secret, token, now=2000))
        self.assertFalse(
            auth.verify_token(
                secret, token, now=1000 + auth.SESSION_SECONDS + 1
            )
        )
        self.assertFalse(auth.verify_token("cd" * 32, token, now=2000))
        expires, signature = token.split(".")
        self.assertFalse(
            auth.verify_token(
                secret, f"{int(expires) + 999}.{signature}", now=2000
            )
        )
        for junk in ("", "abc", "1.2.3", None):
            self.assertFalse(auth.verify_token(secret, junk, now=2000))

    def test_tokens_carry_their_role(self):
        secret = "ab" * 32
        owner = auth.make_token(secret, now=1000)
        guest = auth.make_token(
            secret, now=1000, role=auth.GUEST, scope="salt-1"
        )
        self.assertEqual(
            auth.verify_token(secret, owner, now=2000, guest_scope="salt-1"),
            auth.OWNER,
        )
        self.assertEqual(
            auth.verify_token(secret, guest, now=2000, guest_scope="salt-1"),
            auth.GUEST,
        )
        self.assertIsNone(
            auth.verify_token(secret, guest, now=2000, guest_scope="salt-2")
        )  # guest key replaced
        self.assertIsNone(
            auth.verify_token(secret, guest, now=2000)
        )  # guest key removed
        expires, _, signature = guest.split(".")
        self.assertIsNone(
            auth.verify_token(secret, f"{expires}.{signature}", now=2000)
        )  # can't drop the role
        self.assertIsNone(
            auth.verify_token(
                secret,
                f"{expires}.owner.{signature}",
                now=2000,
                guest_scope="salt-1",
            )
        )

    def test_guest_key_keeps_owner_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auth.json"
            with self.assertRaises(ValueError):
                auth.save_guest_key(
                    "guest password", path
                )  # needs an owner key first
            auth.save_password("owner password", path)
            secret = auth.load(path)["secret"]
            auth.save_guest_key("guest password", path)
            config = auth.load(path)
            self.assertEqual(config["secret"], secret)
            self.assertEqual(
                auth.role_for_key("owner password", config), auth.OWNER
            )
            self.assertEqual(
                auth.role_for_key("guest password", config), auth.GUEST
            )
            self.assertIsNone(auth.role_for_key("nope", config))
            auth.save_guest_key(None, path)
            self.assertIsNone(
                auth.role_for_key("guest password", auth.load(path))
            )

    def test_save_password_writes_private_file_and_rotates_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "conf" / "auth.json"
            auth.save_password("first password", path)
            first = json.loads(path.read_text())
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertTrue(
                auth.verify_password("first password", first["password"])
            )
            auth.save_password("second password", path)
            self.assertNotEqual(
                json.loads(path.read_text())["secret"], first["secret"]
            )

    def test_throttle(self):
        throttle = auth.Throttle(limit=3, window=60)
        for t in (0, 1, 2):
            self.assertFalse(throttle.blocked("ip", now=t))
            throttle.fail("ip", now=t)
        self.assertTrue(throttle.blocked("ip", now=3))
        self.assertFalse(throttle.blocked("other", now=3))
        self.assertFalse(throttle.blocked("ip", now=100))


if __name__ == "__main__":
    unittest.main()
