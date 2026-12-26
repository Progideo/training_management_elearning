"""Run with an ephemeral private course. No shared key or actual tool account."""
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.parse import parse_qsl, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from lxml import html

from odoo import Command
from odoo.exceptions import AccessError, LockError, ValidationError
from odoo.tests import HttpCase, tagged
from odoo.addons.training_elearning.tests.test_activities import LessonCase

from odoo.addons.training_lti import protocol
from odoo.addons.training_lti.controllers import origin

ISS = "https://plateforme.example.invalid"
TOOL = "https://atelier.example.invalid"


@tagged("post_install", "-at_install")
class TestLtiActivity(LessonCase, HttpCase):
    def setUp(self):
        super().setUp()
        keys = tempfile.TemporaryDirectory()
        self.addCleanup(keys.cleanup)
        for mock in (patch.object(protocol, "KEY_DIR", keys.name), patch.object(origin, "canonical", return_value=ISS)):
            mock.start()
            self.addCleanup(mock.stop)
        self.platform = self.env["training.lti.issuer"].sudo().create({"origin": ISS})
        file = Path(self.platform.next_file)
        file.touch(mode=0o600)
        file.write_bytes(rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.platform.action_stage()
        self.platform.action_rotate()
        self.platform.write({"enabled": True})
        self.tool = self.env["training.lti.tool"].sudo().create({
            "name": "Fictif", "issuer_id": self.platform.id, "client_id": "client-m03",
            "login_url": TOOL + "/login", "redirects": TOOL + "/launch", "enabled": True,
        })
        self.dep = self.env["training.lti.deployment"].sudo().create({
            "name": "Exercice", "tool_id": self.tool.id, "deployment_id": "neopro-dev",
            "target": TOOL + "/launch", "enabled": True,
        })
        self.edition = self.course()
        slides = self.env["slide.slide"].with_user(self.manager)
        slides.create({"channel_id": self.edition.id, "name": "Premier", "sequence": 1, "is_category": True})
        self.first = self.article(self.edition, sequence=2)
        self.lab = slides.create({
            "channel_id": self.edition.id, "name": "Atelier fictif", "sequence": 3,
            "slide_category": "learning_lti", "is_published": True, "lti_deployment_id": self.dep.id,
            "lti_instructions": "Exporter le travail. En repli, utiliser le dossier fourni.",
            "learning_prerequisite_ids": [Command.set(self.first.ids)],
        })
        slides.create({"channel_id": self.edition.id, "name": "Second", "sequence": 4, "is_category": True})
        self.last = self.article(self.edition, sequence=5)
        self.edition.action_learning_publish()
        self.grant = self.member(self.edition)
        self.service = self.env["training.elearning.service"].with_user(self.learner)
        self.path = f"/my/learning/{self.grant.id}/lti/{self.lab.id}"

    def test_chapters_and_frozen_plan(self):
        args = self.grant.id, self.lab.id
        with self.assertRaises(AccessError):
            self.service._activity(*args)
        self.service._declare(self.grant.id, self.first.id)
        self.assertFalse(self.service._chapters(self.grant)[1]["locked"])
        _, _, item = self.service._activity(*args)
        self.assertFalse(item["required"])
        self.assertEqual(item["link"], self.lab.lti_link)
        with self.assertRaises(ValidationError):
            self.lab.write({"lti_instructions": "Autre consigne"})
        with self.assertRaises(AccessError):
            self.service.with_user(self.other)._activity(*args)
        with self.assertRaises(AccessError):
            self.service._declare(*args)
        self.service._declare(self.grant.id, self.last.id)
        self.assertEqual(self.grant.completion, 100)
        self.assertFalse(self.service._item_status(self.grant, item)["complete"])

    def test_session_and_revocation(self):
        self.service._declare(self.grant.id, self.first.id)
        args = self.grant.id, self.lab.id, "session", ISS
        with self.assertRaises(protocol.Refused):
            self.service._lti_start(*args[:3], "https://other.example.org")
        url = self.service._lti_start(*args)
        hints = dict(parse_qsl(urlsplit(url).query))
        pairs = list(dict(protocol.FIXED, state="abc", nonce="test", client_id="client-m03",
                          login_hint=hints["login_hint"], lti_message_hint=hints["lti_message_hint"],
                          redirect_uri=TOOL+"/launch").items())
        with self.assertRaises(protocol.Refused):
            self.service._lti_finish(pairs, "wrong", ISS)
        self.tool.write({"enabled": False})
        with self.assertRaises(AccessError):
            self.service._lti_finish(pairs, "session", ISS)
        self.assertTrue(self.service._chapters(self.grant)[0]["items"][1]["status"]["unavailable"])

    def test_subject_and_link(self):
        subjects = self.env["training.lti.subject"]
        one = subjects._for_tool(self.tool, self.learner)
        self.assertEqual(subjects._for_tool(self.tool, self.learner), one)
        self.assertNotEqual(subjects._for_tool(self.tool, self.other), one)
        with self.assertRaises(AccessError):
            self.lab.write({"lti_link": "overwritten"})
        with self.assertRaises(AccessError):
            subjects.with_user(self.learner).check_access("read")

    def test_portal_roundtrip(self):
        self.service._declare(self.grant.id, self.first.id)
        before = self.grant.completion
        self.authenticate(self.learner.login, self.learner.login)
        course_page = self.url_open(f"/my/learning/{self.grant.id}?chapter=1")
        self.assertEqual(course_page.status_code, 200)
        self.assertIn(self.path, course_page.text)
        entry = self.url_open(self.path)
        self.assertEqual(entry.status_code, 200)
        self.assertIn("Exporter le travail", entry.text)
        csrf = html.fromstring(entry.content).xpath("//form[@target='_blank']/input[@name='csrf_token']/@value")[0]
        start = self.url_open(self.path + "/start", data={"csrf_token": csrf})
        self.assertEqual(start.status_code, 200)
        initiate = html.fromstring(start.content).forms[0]
        self.assertEqual(initiate.action, TOOL + "/login")
        fields = dict(initiate.form_values())
        self.assertEqual(fields["iss"], ISS)
        keys = self.url_open(urlsplit(self.platform.jwks_url).path).json()
        self.assertEqual(len(keys["keys"]), 1)
        self.assertNotIn("d", keys["keys"][0])
        query = urlencode(dict(protocol.FIXED, state="s", nonce="n", client_id=self.tool.client_id,
                               login_hint=fields["login_hint"], lti_message_hint=fields["lti_message_hint"],
                               redirect_uri=self.dep.target))
        route = "/training/lti/authorize?" + query
        self.assertEqual(self.url_open(route + "&state=duplicate").status_code, 403)
        reply = self.url_open(route)
        self.assertEqual(reply.status_code, 200)
        self.assertIn("no-store", reply.headers["Cache-Control"])
        form = html.fromstring(reply.content).forms[0]
        self.assertEqual(form.action, TOOL + "/launch")
        payload = dict(form.form_values())
        self.assertEqual(set(payload), {"id_token", "state"})
        claims = jwt.decode(payload["id_token"], jwt.PyJWK.from_dict(keys["keys"][0]).key,
                            issuer=ISS, audience=self.tool.client_id, algorithms=["RS256"])
        self.assertTrue(claims["https://purl.imsglobal.org/spec/lti/claim/resource_link"]["id"] == self.lab.lti_link)
        self.assertFalse({"name", "email", "preferred_username"} & claims.keys())
        self.assertEqual(self.url_open(route).status_code, 403)
        events = self.env["training.lti.event"].sudo().search([("company_id", "=", self.platform.company_id.id)])
        self.assertIn("issued", events.mapped("outcome"))
        self.assertIn("invalid", events.mapped("outcome"))
        with self.assertRaises(AccessError):
            events.with_user(self.learner).check_access("read")
        self.grant.invalidate_recordset()
        self.assertEqual(self.grant.completion, before)


    def _c06_state(self):
        from odoo.tools import SQL
        self.env.flush_all()
        self.env.invalidate_all()
        member = self.grant.sudo()
        progress = member._learning_progress()
        _, _, item = self.service._activity(member.id, self.lab.id)
        self.assertFalse(item["required"])
        self.assertFalse(self.service._item_status(member, item)["complete"])
        self.assertFalse(progress["complete"])
        self.assertEqual(member.completion, 50)
        self.assertEqual(progress["satisfied"], 1)
        result = [member.completion, member.completed_slides_count, member.member_status, progress]
        self.assertIn("score", self.env["training.elearning.interactive.attempt"]._fields)
        for model in ("slide.slide.partner", "training.elearning.interactive.attempt",
                      "training.elearning.acquisition.invalidation", "training.elearning.review.queue",
                      "training.elearning.review", "training.elearning.certificate"):
            table = self.env[model]._table
            self.env.cr.execute(SQL("SELECT to_jsonb(t) FROM %s AS t ORDER BY t.id", SQL.identifier(table)))
            result.append(self.env.cr.fetchall())
        return result
    def test_c06_evidence(self):
        self.service._declare(self.grant.id, self.first.id)
        baseline = self._c06_state()
        before = self.grant.completion
        self.authenticate(self.learner.login, self.learner.login)
        course_page = self.url_open(f"/my/learning/{self.grant.id}?chapter=1")
        self.assertEqual(course_page.status_code, 200)
        self.assertIn(self.path, course_page.text)
        entry = self.url_open(self.path)
        self.assertEqual(entry.status_code, 200)
        self.assertIn("Exporter le travail", entry.text)
        csrf = html.fromstring(entry.content).xpath("//form[@target='_blank']/input[@name='csrf_token']/@value")[0]
        start = self.url_open(self.path + "/start", data={"csrf_token": csrf})
        self.assertEqual(start.status_code, 200)
        initiate = html.fromstring(start.content).forms[0]
        self.assertEqual(initiate.action, TOOL + "/login")
        fields = dict(initiate.form_values())
        self.assertEqual(fields["iss"], ISS)
        keys = self.url_open(urlsplit(self.platform.jwks_url).path).json()
        self.assertEqual(len(keys["keys"]), 1)
        self.assertNotIn("d", keys["keys"][0])
        query = urlencode(dict(protocol.FIXED, state="s", nonce="n", client_id=self.tool.client_id,
                               login_hint=fields["login_hint"], lti_message_hint=fields["lti_message_hint"],
                               redirect_uri=self.dep.target))
        route = "/training/lti/authorize?" + query
        self.assertEqual(self.url_open(route + "&state=duplicate").status_code, 403)
        reply = self.url_open(route)
        self.assertEqual(reply.status_code, 200)
        self.assertTrue(baseline == self._c06_state(), "C06_AFTER_SIGN")
        self.assertIn("no-store", reply.headers["Cache-Control"])
        form = html.fromstring(reply.content).forms[0]
        self.assertEqual(form.action, TOOL + "/launch")
        payload = dict(form.form_values())
        self.assertEqual(set(payload), {"id_token", "state"})
        claims = jwt.decode(payload["id_token"], jwt.PyJWK.from_dict(keys["keys"][0]).key,
                            issuer=ISS, audience=self.tool.client_id, algorithms=["RS256"])
        self.assertTrue(claims["https://purl.imsglobal.org/spec/lti/claim/resource_link"]["id"] == self.lab.lti_link)
        self.assertFalse({"name", "email", "preferred_username"} & claims.keys())
        self.assertEqual(self.url_open(route).status_code, 403)
        events = self.env["training.lti.event"].sudo().search([("company_id", "=", self.platform.company_id.id)])
        self.assertIn("issued", events.mapped("outcome"))
        self.assertIn("invalid", events.mapped("outcome"))
        with self.assertRaises(AccessError):
            events.with_user(self.learner).check_access("read")
        self.grant.invalidate_recordset()
        self.assertEqual(self.grant.completion, before)

        link = html.fromstring(entry.content).xpath("//a[contains(.,'Revenir au chapitre')]/@href")[0]
        self.assertTrue(link.startswith(f"/my/learning/{self.grant.id}?chapter="))
        self.assertEqual(self.url_open(link).status_code, 200)
        self.assertTrue(baseline == self._c06_state(), "C06_AFTER_RETURN")

    def test_c03_portal(self):
        self.authenticate(self.learner.login, self.learner.login)
        route = f"/my/learning/{self.grant.id}"
        def page():
            r = self.url_open(route)
            self.assertEqual(r.status_code, 200, "C03_PAGE")
            return html.fromstring(r.content)
        def shortcut(doc):
            rows = doc.xpath("//section[@aria-label='Ateliers facultatifs']")
            self.assertEqual(len(rows), 1, "C03_SECTION")
            return rows[0]
        def resume(doc):
            links = doc.xpath("//a[contains(normalize-space(.),'Continuer') and contains(@class,'btn-primary')]/@href")
            self.assertEqual(len(links), 1, "C03_CONTINUER")
            return links[0]
        before = page()
        block = shortcut(before)
        self.assertIn("À terminer avant cet atelier", block.text_content(), "C03_PRE")
        self.assertIn(resume(before), block.xpath(".//a/@href"), "C03_LINK")
        self.assertNotIn(self.path, before.xpath("//a/@href"), "C03_LOCK")
        self.assertEqual(self.url_open(self.path).status_code, 404, "C03_DENIED")
        self.service._declare(self.grant.id, self.first.id)
        after = page()
        self.assertIn(self.path, shortcut(after).xpath(".//a/@href"), "C03_READY")
        onward = resume(after)
        self.assertNotEqual(onward, self.path, "C03_OPTIONAL")
        self.assertEqual(self.url_open(onward).status_code, 200, "C03_NEXT")
        entry = self.url_open(self.path)
        self.assertEqual(entry.status_code, 200, "C03_OPEN")
        doc = html.fromstring(entry.content)
        self.assertTrue(doc.xpath("//section[@aria-label='Solution de repli']"), "C03_HELP")
        back = doc.xpath("//a[contains(.,'Revenir au chapitre')]/@href")[0]
        self.assertTrue(back.startswith(route+"?chapter="), "C03_BACK")
        self.assertEqual(self.url_open(back).status_code, 200, "C03_RETURN")

    def _d01_activate(self, switch):
        switch.write({"enabled": False})
        member = self.member(self.edition, self.other)
        self.assertEqual(member.learning_state, "active")
        self.assertEqual(member.completion, 0)
        plan = member.sudo().learning_plan
        item = next(row for row in plan["slides"] if row["id"] == self.lab.id)
        self.assertFalse(item["required"])
        self.assertEqual(item["link"], self.lab.lti_link)
        service = self.service.with_user(self.other)
        args = member.id, self.lab.id, "d01-session", ISS
        self.assertTrue(service._item_status(member, item)["unavailable"])
        service._declare(member.id, self.first.id)
        self.assertEqual(member.completion, 50)
        with self.assertRaises(AccessError):
            service._lti_start(*args)
        with self.assertRaises(AccessError):
            service._declare(member.id, self.lab.id)
        self.assertFalse(service._chapters(member)[1]["locked"])
        service._declare(member.id, self.last.id)
        self.assertEqual(member.completion, 100)
        switch.write({"enabled": True})
        self.assertFalse(service._item_status(member, item)["unavailable"])
        self.assertTrue(service._lti_start(*args).startswith(TOOL + "/login?"))
        self.assertFalse(service._item_status(member, item)["complete"])
        self.assertEqual(member.sudo().learning_plan, plan)
        self.assertEqual(member.completion, 100)

    def test_d01_tool(self):
        self._d01_activate(self.tool)

    def test_d01_issuer(self):
        self._d01_activate(self.platform)

    def test_d01_deployment(self):
        self._d01_activate(self.dep)

    def test_d01_publication(self):
        draft = self.course()
        self.article(draft)
        self.env["slide.slide"].with_user(self.manager).create({
            "channel_id": draft.id, "name": "Demo", "slide_category": "learning_lti",
            "is_published": True, "lti_deployment_id": self.dep.id, "lti_instructions": "Demo",
        })
        self.tool.write({"enabled": False})
        for course in (draft, self.edition):
            with self.assertRaises(ValidationError):
                course.with_context(_lti_check=True).action_learning_publish()
        self.assertFalse(self.lab.with_context(_lti_check=True)._learning_supported())
        self.edition._learning_check_contents()

    def test_d01_withdrawal(self):
        self.lab.action_learning_change_availability("Fictional withdrawal")
        self.tool.write({"enabled": False})
        with self.assertRaises(ValidationError):
            self.edition._learning_check_contents()

    def test_d01_portal_disabled(self):
        self.tool.write({"enabled": False})
        member = self.member(self.edition, self.other)
        service = self.service.with_user(self.other)
        path = f"/my/learning/{member.id}/lti/{self.lab.id}"
        self.authenticate(self.other.login, self.other.login)
        self.tool.write({"enabled": True})
        self.assertEqual(self.url_open(path).status_code, 404)
        service._declare(member.id, self.first.id)
        entry = self.url_open(path)
        self.assertEqual(entry.status_code, 200)
        csrf = html.fromstring(entry.content).xpath("//form[@target='_blank']/input[@name='csrf_token']/@value")[0]
        self.tool.write({"enabled": False})
        self.assertEqual(self.url_open(path).status_code, 404)
        self.assertEqual(self.url_open(path + "/start", data={"csrf_token": csrf}).status_code, 403)
        page = self.url_open(f"/my/learning/{member.id}?chapter=1")
        self.assertEqual(page.status_code, 200)
        doc = html.fromstring(page.content)
        self.assertNotIn(path, doc.xpath("//a/@href"))
        self.assertIn("Accès indisponible", doc.text_content())
        self.tool.write({"enabled": True})
        self.assertEqual(self.url_open(path).status_code, 200)
        member.invalidate_recordset()
        self.assertEqual(member.completion, 50)

    def test_labs_author_preview(self):
        draft = self.env['training.lab'].with_user(self.manager).create({
            'slide_id': self.lab.id, 'title': 'Brouillon', 'instructions': 'Tracer',
            'fallback': 'Exporter', 'exercises': [Command.create({'name': 'Essai', 'brief': 'Tracer'})],
        })
        url = draft.action_open_preview()['url']
        self.assertEqual(url, f'/training/labs/preview/{draft.id}')
        self.assertEqual(draft._preview_payload()['items'][0]['name'], 'Essai')
        with self.assertRaises(AccessError):
            draft.with_user(self.learner).action_open_preview()
        self.assertFalse(draft.current_id)
        self.assertFalse(draft.versions)
        self.authenticate(self.manager.login, self.manager.login)
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("connect-src 'none'", response.headers['Content-Security-Policy'])
        self.assertIn('no-store', response.headers['Cache-Control'])
        form = html.fromstring(response.content)
        self.assertEqual(form.xpath('//form/@action'), [TOOL + '/preview'])
        self.assertNotIn('data-space=', response.text)
        self.assertNotIn('Essai', response.text)
        ticket = form.xpath('//input[@name="ticket"]/@value')[0]
        gateway = self.env['training.lab.preview']
        data = dict(op='preview', ticket=ticket, origin=TOOL, issuer=ISS,
                    deployment=self.dep.deployment_id, client=self.tool.client_id)
        with self.assertRaises(ValueError), self.env.cr.savepoint():
            gateway._consume(dict(data, client='different'))
        result = gateway._consume(data)
        self.assertEqual(set(result), {'preview', 'config'})
        self.assertTrue(result['preview'])
        self.assertEqual(result['config']['items'][0]['name'], 'Essai')
        with self.assertRaises(ValueError):
            gateway._consume(data)
        _, data['ticket'] = gateway._issue(draft, ISS)
        draft.write({'title': 'Changement'})
        with self.assertRaises(ValueError):
            gateway._consume(data)
        _, data['ticket'] = gateway._issue(draft, ISS)
        self.env.cr.execute("UPDATE training_lab_preview SET expires=now() - interval '2 minutes' WHERE lab_id=%s", [draft.id])
        with self.assertRaises(ValueError):
            gateway._consume(data)
        self.authenticate(self.learner.login, self.learner.login)
        self.assertEqual(self.url_open(url).status_code, 404)

    def test_labs_duplicate_exercise_labels(self):
        draft = self.course()
        self.article(draft)
        target = self.env['slide.slide'].with_user(self.manager).create({
            'channel_id': draft.id, 'name': 'B1', 'slide_category': 'learning_lti',
            'is_published': True, 'lti_deployment_id': self.dep.id, 'lti_instructions': 'Tracer',
        })
        labs = self.env['training.lab'].with_user(self.manager)
        source = labs.create({
            'slide_id': self.lab.id, 'title': 'A1', 'instructions': 'Modéliser',
            'fallback': 'Exporter', 'destination_id': target.id,
            'exercises': [Command.create({'name': 'Demande', 'brief': 'Tracer'})],
        })
        duplicate = labs.browse(source.action_duplicate()['res_id'])
        self.assertEqual(duplicate.slide_id.id, target.id)
        self.assertFalse(duplicate.current_id)
        self.assertEqual(duplicate.exercises.name, 'Demande')
        self.assertNotEqual(source.exercises.code, duplicate.exercises.code)
        duplicate.exercises.write({'name': 'Autre demande'})
        self.assertEqual(source.exercises.name, 'Demande')

    def test_labs_form_files_and_learner_launch(self):
        import base64
        from ..labs_core import BLANK
        from uuid import uuid4

        validator = self.env.ref('training_elearning_lti.group_labs_validator')
        self.manager.sudo().write({'group_ids': [Command.link(validator.id)]})
        start = BLANK.replace('Process_1', 'Depart')
        other = BLANK.replace('Process_1', 'Variante')
        doc = 'École de Fès — vérifier la réponse à l’élève.'
        binary = {k: base64.b64encode(v.encode()).decode('ascii') for k, v in
                  [('starter', start), ('alternative', other), ('resource', doc)]}
        lab = self.env['training.lab'].with_user(self.manager).create({
            'slide_id': self.lab.id, 'title': 'Fichiers', 'instructions': 'Tracer', 'fallback': 'Exporter',
            'exercises': [Command.create(dict(binary, name='Départ', brief='Comparer', sequence=10))]})
        lab.exercises.flush_recordset()
        lab.exercises.invalidate_recordset()
        self.assertEqual(lab.action_preview()['tag'], 'display_notification')
        lab.action_activate()
        self.service._declare(self.grant.id, self.first.id)
        session, nonce = uuid4().hex, uuid4().hex
        url = self.service._lti_start(self.grant.id, self.lab.id, session, ISS)
        hints = dict(parse_qsl(urlsplit(url).query))
        pairs = list(dict(protocol.FIXED, state=uuid4().hex, nonce=nonce, client_id='client-m03',
                          login_hint=hints['login_hint'], lti_message_hint=hints['lti_message_hint'],
                          redirect_uri=TOOL+'/launch').items())
        self.service._lti_finish(pairs, session, ISS)
        opening = dict(op='open', nonce=nonce, link=self.lab.lti_link, deployment='neopro-dev',
                       client='client-m03', subject=self.env['training.lti.subject']._for_tool(self.tool, self.learner))
        item = self.env['training.lab.session']._operate(opening)['config']['items'][0]
        self.assertEqual((item['start'], item['alternative'], item['resource']), (start, other, doc))

    def test_passing_locks_are_retried_and_denials_are_final(self):
        import os

        key = 'k' * 43
        sessions = type(self.env['training.lab.session'])
        for error, status, body in ((LockError('verrou'), 503, {'retry': 'lock'}), (AccessError('retrait'), 403, {})):
            with patch.dict(os.environ, NEOPRO_LABS_SERVICE_KEY=key), patch.object(sessions, '_operate', side_effect=error):
                reply = self.url_open('/training/labs/private', data=b'{"op": "read"}',
                                      headers={'Content-Type': 'application/octet-stream', 'X-Labs-Service': key})
            self.assertEqual((reply.status_code, reply.json()), (status, body))

        self.service._declare(self.grant.id, self.first.id)
        self.authenticate(self.learner.login, self.learner.login)
        csrf = html.fromstring(self.url_open(self.path).text).xpath('//input[@name="csrf_token"]/@value')[0]
        launches = type(self.env['training.lti.launch'])
        begin = launches._begin
        for refusals, status in ((1, 200), (3, 403)):
            calls = []

            def busy(records, *args):
                calls.append(args)
                if len(calls) <= refusals:
                    raise LockError('verrou')
                return begin(records, *args)

            with patch.object(launches, '_begin', busy), patch('odoo.http.retrying.time.sleep'):
                reply = self.url_open(self.path + '/start', data={'csrf_token': csrf})
            self.assertEqual((reply.status_code, len(calls)), (status, refusals + (status == 200)))

    def test_labs_version_and_private_work(self):
        from ..labs_core import BLANK
        from uuid import uuid4
        validator = self.env.ref('training_elearning_lti.group_labs_validator')
        self.manager.sudo().write({'group_ids': [Command.link(validator.id)]})
        lab = self.env['training.lab'].with_user(self.manager).create({
            'slide_id': self.lab.id, 'title': 'Exercice', 'instructions': 'Tracer',
            'fallback': 'Exporter', 'exercises': [Command.create({'name': 'A', 'brief': 'Relier', 'sequence': 10}),
                                              Command.create({'name': 'B', 'brief': 'Comparer', 'sequence': 20})]})
        first, second = lab.exercises.sorted('sequence')
        original_code = first.code
        lab.action_activate()
        self.service._declare(self.grant.id, self.first.id)
        sessions = self.env['training.lab.session']
        def open_work():
            session, nonce = uuid4().hex, uuid4().hex
            url = self.service._lti_start(self.grant.id, self.lab.id, session, ISS)
            hints = dict(parse_qsl(urlsplit(url).query))
            pairs = list(dict(protocol.FIXED, state=uuid4().hex, nonce=nonce, client_id='client-m03',
                              login_hint=hints['login_hint'], lti_message_hint=hints['lti_message_hint'],
                              redirect_uri=TOOL+'/launch').items())
            self.service._lti_finish(pairs, session, ISS)
            opening = dict(op='open', nonce=nonce, link=self.lab.lti_link, deployment='neopro-dev',
                           client='client-m03', subject=self.env['training.lti.subject']._for_tool(self.tool, self.learner))
            response = sessions._operate(opening)
            with self.assertRaises(ValueError):
                sessions._operate(opening)
            return dict(session=response['session'], exercise=original_code)
        one, two = open_work(), open_work()
        sessions._operate(dict(one, op='save', xml=BLANK, revision=0))
        self.assertEqual(sessions._operate(dict(two, op='read'))['xml'], BLANK)
        with self.assertRaises(FileExistsError):
            sessions._operate(dict(two, op='reset', revision=0))
        second.write({'sequence': 5})
        second.flush_recordset(['sequence'])
        lab.invalidate_recordset(['exercises'])
        lab.write({'instructions': 'Nouvelle consigne'})
        lab.action_activate()
        with self.assertRaises(ValueError):
            sessions._operate(dict(one, op='read'))
        current = open_work()
        self.assertEqual(sessions._operate(dict(current, op='read'))['revision'], 1)
        self.assertEqual([x['id'] for x in lab.current_id.payload['items']], [second.code, original_code])
        self.assertIsNone(sessions._operate(dict(current, op='read', exercise=second.code))['xml'])
        lab.action_disable()
        with self.assertRaises(ValueError):
            sessions._operate(dict(current, op='save', xml=BLANK, revision=1))
        with self.assertRaises(AccessError):
            self.service._activity(self.grant.id, self.lab.id)
        original = lab.versions.filtered(lambda v: v.number == 1)
        draft = lab._snapshot()
        self.env.flush_all()
        self.env.invalidate_all()
        original.action_restore()
        self.env.flush_all()
        self.env.invalidate_all()
        self.assertEqual(lab.current_id.number, 3)
        self.assertEqual(lab.current_id.payload, original.payload)
        self.assertEqual(lab.current_id.fingerprint, original.fingerprint)
        self.assertEqual(lab._snapshot(), draft)
        self.assertEqual([x['id'] for x in lab.current_id.payload['items']], [original_code, second.code])
        with self.assertRaises(ValueError):
            sessions._operate(dict(current, op='read'))
        current = open_work()
        restored = sessions._operate(dict(current, op='read'))
        self.assertEqual((restored['revision'], restored['xml']), (1, BLANK))
        lab.action_disable()
        with self.assertRaises(ValueError):
            sessions._operate(dict(current, op='read'))
        for model in ('training.lab.session', 'training.lab.work', 'training.lab.version'):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.learner).check_access('read')
