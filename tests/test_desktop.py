"""Local authentication boundary. No dependence on the operator's own directory."""

import tempfile
import unittest
from pathlib import Path
from control import Desk


class DesktopSession(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.d = Desk(self.root)

    def key(self, role):
        return (self.root / f"studio-{role}.key").read_text()

    def test_ticket(self):
        with self.assertRaises(PermissionError):
            self.d.launch_ticket(self.key("viewer"))
        t = self.d.launch_ticket(self.key("operator"))
        tok = self.d.claim_ticket(t)
        self.assertEqual(self.d.read(tok)["role"], "operator")
        with self.assertRaises(PermissionError):
            self.d.claim_ticket(t)
        t = self.d.launch_ticket(self.key("operator"))
        with self.d.connect() as db:
            db.execute("UPDATE tickets SET expiry=0")
        with self.assertRaises(PermissionError):
            self.d.claim_ticket(t)

    def test_rotation(self):
        t = self.d.launch_ticket(self.key("operator"))
        owner = self.d.login("studio", "owner", self.key("owner"))
        self.d.act(
            owner,
            dict(
                action="revoke",
                role="operator",
                key=self.key("owner"),
                epoch=1,
                version=1,
            ),
        )
        with self.assertRaises(PermissionError):
            self.d.claim_ticket(t)

    def test_unpause_requires_current_owner(self):
        t = self.d.claim_ticket(self.d.launch_ticket(self.key("operator")))
        self.d.act(
            t, dict(action="pause", channel="YouTube Shorts", epoch=1, version=1)
        )
        data = dict(
            action="unpause",
            channel="YouTube Shorts",
            epoch=2,
            version=1,
            key=self.key("owner"),
        )
        with self.assertRaises(PermissionError):
            self.d.act(t, data)
        owner = self.d.login("studio", "owner", self.key("owner"))
        self.d.act(owner, data)
        self.assertEqual(self.d.read(t)["safe"]["paused"], [])
        self.assertFalse(self.d.read(t)["safe"]["publishing"])
