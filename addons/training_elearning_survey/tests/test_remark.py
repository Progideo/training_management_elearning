from uuid import uuid4

from lxml import html

from odoo.tests import HttpCase, tagged

from .test_autonomous import AutonomousCase


@tagged("post_install", "-at_install")
class TestExamRemark(AutonomousCase, HttpCase):
    def test_remark_names_the_question_during_the_exam_and_stays_available_after_it(self):
        course, slides = self.offer()
        member = self.member(course)
        service = self.env["training.elearning.exam.service"].with_user(self.learner)
        attempt = service._start(member.id, slides.id)
        url = "/my/learning-exams/%s" % attempt.id
        self.authenticate(self.learner.login, self.learner.login)

        def button(path):
            buttons = html.fromstring(self.url_open(path).content).xpath("//button[@data-remark-url]")
            self.assertEqual(len(buttons), 1, path)
            return buttons[0]

        running = button(url)
        self.assertIn("chronomètre", running.get("data-remark-note"))
        values = {"csrf_token": running.get("data-remark-csrf"), "page": url, "message": "Fictional remark"}
        sent = self.url_open("/my/learning-remark", data={**values, "place": "1", "request_key": str(uuid4())})
        self.assertTrue(sent.json()["ok"])
        remark = self.env["training.elearning.remark"].search([])
        question = attempt.sudo().predefined_question_ids.sorted(lambda q: (q.sequence, q.id))[0]
        self.assertEqual(remark.place, ("Question 1 : %s" % question.title)[:200])
        self.assertEqual(remark.slide_id, slides)
        self.assertEqual(remark.content_version, attempt.sudo().survey_id.training_version)
        service._submit(attempt.id)
        button(url)
        button("/my/learning/%s/exams/%s" % (member.id, slides.id))
        self.authenticate(self.other.login, self.other.login)
        values["csrf_token"] = self.csrf_token()
        self.assertEqual(
            self.url_open("/my/learning-remark", data={**values, "request_key": str(uuid4())}).status_code, 404
        )
