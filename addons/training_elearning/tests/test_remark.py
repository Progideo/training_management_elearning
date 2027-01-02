"""Remarks sent to the author from the pages of a course and from the reader."""

from datetime import timedelta
from uuid import uuid4

from lxml import html

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged

from .test_navigation import NavigationCase

URL = "/my/learning-remark"


@tagged("post_install", "-at_install")
class TestRemark(NavigationCase):
    def setUp(self):
        super().setUp()
        self.author = self.env["res.partner"].create({"name": "Fictional author", "email": "author@example.invalid"})
        self.edition = self.sections("Fictional one")
        self.lesson = self.article(self.edition, name="Fictional reading", sequence=11)
        self.mission = self.activity(self.edition, 12, "Fictional mission")
        self.edition.learning_author_id = self.author
        self.edition.action_learning_publish()
        self.membership = self.member(self.edition)
        self.learner.partner_id.email = "learner@example.invalid"
        self.remarks = self.env["training.elearning.remark"]

    def send(self, button, **values):
        return self.url_open(
            button.get("data-remark-url"),
            data={
                "csrf_token": button.get("data-remark-csrf"),
                "page": button.get("data-remark-page"),
                "message": "Fictional remark <b>kept as text</b>",
                "request_key": str(uuid4()),
                **values,
            },
        )

    def button(self, url):
        buttons = html.fromstring(self.url_open(url).content).xpath("//button[@data-remark-url]")
        self.assertEqual(len(buttons), 1, url)
        return buttons[0]

    def test_every_page_sends_its_own_context_to_the_author(self):
        course = "/my/learning/%s" % self.membership.id
        self.authenticate(self.learner.login, self.learner.login)
        self.assertTrue(self.send(self.button(course), kind="idea").json()["ok"])
        remark = self.remarks.search([])
        self.assertEqual((remark.course_id, remark.kind, remark.state), (self.edition, "idea", "new"))
        self.assertFalse(remark.slide_id)
        mail = remark.mail_id
        self.assertEqual(mail.recipient_ids, self.author)
        self.assertIn("learner@example.invalid", mail.reply_to)
        self.assertIn(self.learner.name, mail.body_html)
        self.assertIn("&lt;b&gt;kept as text", mail.body_html)
        self.assertTrue(mail._learning_delivery_allowed())
        self.send(self.button("%s/activities/%s" % (course, self.lesson.id)))
        self.assertEqual(self.remarks.search([], limit=1).slide_id, self.lesson)
        self.assertTrue(self.button("%s/interactive/%s" % (course, self.mission.id)).get("data-remark-page"))

        attempt = self.start(self.membership, self.mission)
        reader = self.button("/my/learning-interactive/attempt/%s" % attempt.id)
        self.assertEqual(reader.get("id"), "remark")
        key = str(uuid4())
        for _again in range(2):
            self.assertTrue(self.send(reader, place="  Étape 2 ·\n Fictional step ", request_key=key).json()["ok"])
        remark = self.remarks.search([("slide_id", "=", self.mission.id)])
        self.assertEqual(len(remark), 1, "a repeated request is recorded once")
        self.assertEqual(remark.place, "Étape 2 · Fictional step")
        self.assertEqual(remark.content_version, attempt.sudo().version_id.number)

    def test_remarks_are_refused_outside_the_own_course(self):
        course = "/my/learning/%s" % self.membership.id
        self.authenticate(self.learner.login, self.learner.login)
        button = self.button(course)
        self.assertEqual(self.url_open(URL, data={"page": course, "message": "x"}).status_code, 400, "CSRF")
        for values in ({"message": "  "}, {"message": "x" * 4001}, {"kind": "other"}, {"request_key": ""}):
            self.assertEqual(self.send(button, **values).status_code, 400)
        foreign = self.article(self.sections("Fictional other"), name="Fictional foreign lesson")
        for page in ("/web", "", "%s/activities/%s" % (course, foreign.id), "/my/learning-interactive/attempt/0"):
            self.assertEqual(self.send(button, page=page).status_code, 404)
        self.authenticate(self.other.login, self.other.login)
        missing = html.fromstring(self.url_open(course).content)
        self.assertFalse(missing.xpath("//button[@data-remark-url]"))
        token = self.csrf_token()
        self.assertEqual(self.send(button, csrf_token=token).status_code, 404)
        self.assertFalse(self.remarks.search_count([]))

    def test_follow_up_rights_and_fallback_recipient(self):
        service = self.remarks.with_user(self.learner)
        self.edition.learning_author_id = False
        self.edition.sudo().learning_company_id.partner_id.email = "office@example.invalid"
        page = "/my/learning/%s" % self.membership.id
        remark = service._submit(page, "Fictional remark", str(uuid4()))
        self.assertEqual(remark.mail_id.recipient_ids, self.edition.sudo().learning_company_id.partner_id)
        with self.assertRaises(AccessError):
            remark.with_user(self.learner).read(["message"])
        team = remark.with_user(
            new_test_user(self.env, login="fictional_remark_author", groups="training_elearning.group_elearning_author")
        )
        team.write({"state": "done", "note": "Fictional decision"})
        with self.assertRaises(AccessError):
            team.write({"message": "Changed"})
        with self.assertRaises(AccessError):
            team.unlink()
        with self.assertRaises(ValidationError):
            self.edition.learning_author_id = self.env["res.partner"].create({"name": "Fictional without email"})
        # An expired access still lets the learner say something about the course.
        self.membership.sudo()._learning_store({"learning_ends_at": fields.Datetime.now() - timedelta(days=1)})
        self.assertTrue(service._submit(page, "Fictional late remark", str(uuid4())))
