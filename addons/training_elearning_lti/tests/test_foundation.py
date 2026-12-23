"""Odoo integration checks with ephemeral keys, no external requests."""
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.training_lti import protocol


@tagged("post_install", "-at_install")
class TestLtiFoundation(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.admin = new_test_user(cls.env, login="lti_admin", groups="training_lti.group_lti_admin")
        cls.support = new_test_user(cls.env, login="lti_read", groups="training_lti.group_lti_support")
        cls.author = new_test_user(cls.env, login="lti_author", groups="training_elearning.group_elearning_author")
        cls.learner = new_test_user(cls.env, login="lti_user", groups="base.group_portal")
        cls.issuer = cls.env["training.lti.issuer"].with_user(cls.admin).create({
            "origin": "https://formation.example.org",
        })
        cls.tool = cls.env["training.lti.tool"].with_user(cls.admin).create({
            "name": "Fictif", "issuer_id": cls.issuer.id, "client_id": "a",
            "login_url": "https://tool.example.org/login", "redirects": "https://tool.example.org/launch",
            "enabled": True,
        })
        cls.dep = cls.env["training.lti.deployment"].with_user(cls.admin).create({
            "name": "Atelier", "tool_id": cls.tool.id, "deployment_id": "test",
            "target": "https://tool.example.org/launch", "enabled": True,
        })

    def setUp(self):
        super().setUp()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        patcher = patch.object(protocol, "KEY_DIR", directory.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stage(self):
        file = Path(self.issuer.next_file)
        file.touch(mode=0o600)
        file.write_bytes(rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.issuer.action_stage()

    def activate(self):
        self.stage()
        self.issuer.action_rotate()
        self.issuer.write({"enabled": True})

    def test_rotation_and_emergency(self):
        with self.assertRaises(ValidationError):
            self.issuer.write({"enabled": True})
        self.activate()
        first = self.issuer.current_kid
        self.stage()
        self.assertEqual(len(self.issuer._jwks()["keys"]), 2)
        self.issuer.action_rotate()
        self.assertEqual(self.issuer.previous_kid, first)
        self.assertNotEqual(self.issuer.current_kid, first)
        self.issuer.action_retire()
        self.assertEqual(len(self.issuer._jwks()["keys"]), 1)
        self.issuer.action_revoke()
        self.assertFalse(self.issuer.enabled)
        self.assertEqual(self.issuer._jwks(), {"keys": []})

    def test_rights_and_company(self):
        self.assertTrue(self.tool.with_user(self.support).read(["name"]))
        with self.assertRaises(AccessError):
            self.issuer.with_user(self.support).action_revoke()
        with self.assertRaises(AccessError):
            self.issuer.write({"ring": {}})
        with self.assertRaises(AccessError):
            self.dep.with_user(self.learner).read(["name"])
        with self.assertRaises(AccessError):
            self.dep.with_user(self.author).read(["name"])
        self.activate()
        self.assertTrue(self.dep.with_user(self.author).read(["name"]))
        with self.assertRaises(AccessError):
            self.dep.with_user(self.author).write({"enabled": False})
        company = self.env["res.company"].create({"name": "Autre société fictive"})
        self.admin.write({"company_ids": [Command.link(company.id)]})
        with self.assertRaises(AccessError):
            self.issuer.with_context(allowed_company_ids=[company.id]).read(["origin"])
        with self.assertRaises(AccessError):
            self.dep._adapter(company)

    def test_ticket_and_replay(self):
        self.activate()
        args = [self.env.company, self.learner, "session", "grant", "rev1", "activity"]
        login = self.dep._initiate(*args)
        params = dict(parse_qsl(urlsplit(login).query))
        data = dict(protocol.FIXED, login_hint=params["login_hint"], lti_message_hint=params["lti_message_hint"],
                    client_id="a", redirect_uri=self.dep.target, state="state", nonce="test-nonce")
        for field in ("login_hint", "lti_message_hint", "prompt", "response_mode"):
            with self.assertRaises(protocol.Refused):
                self.dep._authorize(*args, "subject", dict(data, **{field: "wrong"}).items())
        wrong = list(args)
        wrong[2] = "other-session"
        with self.assertRaises(protocol.Refused):
            self.dep._authorize(*wrong, "subject", data.items())
        result = self.dep._authorize(*args, "subject", data.items())
        self.assertEqual(result["state"], "state")
        with self.assertRaises(protocol.Refused):
            self.dep._authorize(*args, "subject", data.items())
        self.tool.write({"enabled": False})
        with self.assertRaises(AccessError):
            self.dep._initiate(*args)

    def test_expiry_and_nonce(self):
        ledger = self.env["training.lti.replay"]
        first = ledger._issue("bound")
        second = ledger._issue("bound")
        ledger._consume("bound", *first, "client", "nonce")
        with self.assertRaises(protocol.Refused):
            ledger._consume("bound", *second, "client", "nonce")
        expired = ledger._issue("bound")
        self.env.cr.execute("UPDATE training_lti_replay SET expires = '2000-01-01' WHERE fingerprint=%s",
                            [protocol.digest("ticket", "bound", *expired)])
        with self.assertRaises(protocol.Refused):
            ledger._consume("bound", *expired, "client", "fresh")
        self.assertGreaterEqual(ledger._purge()[0], 1)
