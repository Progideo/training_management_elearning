"""Direct links between activities, course menu and curriculum welcome page."""

import io
import json
import re
from uuid import uuid4

from lxml import html
from PIL import Image

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, tagged
from odoo.tools.binary import BinaryBytes

from .test_interactive import InteractiveCase
from .test_path import PathCase


class NavigationCase(InteractiveCase, PathCase, HttpCase):
    def setUp(self):
        super().setUp()
        params = self.env["ir.config_parameter"]
        params.set_str("training_elearning.portal_origin", "http://127.0.0.1:%s" % self.http_port())
        params.set_str("training_elearning.content_origin", "http://localhost:%s" % self.http_port())

    def sections(self, *names):
        """Course with one chapter per name, open for more activities before publication."""
        course = self.course()
        for number, name in enumerate(names, start=1):
            self.env["slide.slide"].with_user(self.manager).create(
                {"name": name, "channel_id": course.id, "is_category": True, "sequence": number * 10}
            )
        return course

    def activity(self, course, sequence, name):
        return (
            self.env["slide.slide"]
            .with_user(self.manager)
            .create(
                {
                    "channel_id": course.id,
                    "name": name,
                    "sequence": sequence,
                    "learning_interactive_version_id": self.version().id,
                    "learning_interactive_rule": "completed",
                    "is_published": True,
                }
            )
        )

    def config(self, page):
        return json.loads(re.search(r'<script id="config" type="application/json">(.*?)</script>', page.text).group(1))

    def save(self, config):
        payload = {
            "key": str(uuid4()),
            "revision": config["revision"] + 1,
            "data": {"state": {"page": 1}, "result": {"score": 100, "maximum": 100, "completed": True}},
        }
        response = self.url_open(config["save"], data={"csrf_token": config["csrf"], "payload": json.dumps(payload)})
        self.assertTrue(response.json()["ok"])


@tagged("post_install", "-at_install")
class TestNavigation(NavigationCase):
    def test_links_open_the_next_activity_itself_from_a_lesson_and_from_the_reader(self):
        course = self.sections("Fictional one", "Fictional two")
        lesson = self.article(course, name="Fictional opening", sequence=11, learning_optional=True)
        first = self.activity(course, 12, "Fictional first mission")
        second = self.activity(course, 21, "Fictional second mission")
        course.action_learning_publish()
        member = self.member(course)
        self.authenticate(self.learner.login, self.learner.login)
        page = html.fromstring(self.url_open("/my/learning/%s/activities/%s" % (member.id, lesson.id)).content)
        form = page.xpath("//nav[contains(@class, 'o_learning_steps')]/form")[0]
        self.assertEqual(form.get("action"), "/my/learning/%s/interactive/%s/start" % (member.id, first.id))
        self.assertIn("Fictional first mission", form.text_content())
        attempts = self.env["training.elearning.interactive.attempt"]
        self.assertFalse(attempts.search_count([("membership_id", "=", member.id)]), "reading a page starts nothing")
        reader = self.url_open(form.get("action"), data={i.get("name"): i.get("value") for i in form.xpath("input")})
        self.assertIn("Suivant : Fictional second mission →", reader.text)
        self.assertNotIn('class="ready"', reader.text)
        self.assertIn('<button id="next" type="button" disabled>', reader.text, "the next chapter is locked")
        config = self.config(reader)
        self.assertEqual(self.url_open(config["next"]["url"], data={"x": "1"}).status_code, 400, "CSRF")
        token = {"csrf_token": config["csrf"]}
        locked = self.url_open(config["next"]["url"], data=token).json()
        self.assertFalse(locked["ok"])
        self.assertFalse(attempts.search_count([("slide_id", "=", second.id)]))
        self.save(config)
        opened = self.url_open(config["next"]["url"], data=token).json()
        attempt = attempts.search([("slide_id", "=", second.id)])
        self.assertEqual(opened, {"ok": True, "url": "/my/learning-interactive/attempt/%s" % attempt.id})
        again = self.url_open(config["next"]["url"], data=token).json()
        self.assertEqual(again["url"], opened["url"], "the started activity is resumed")
        last = self.url_open(opened["url"])
        self.assertNotIn("Suivant :", last.text, "nothing follows the last activity")
        self.assertIn('class="ready"', self.url_open("/my/learning-interactive/attempt/%s" % config["attempt"]).text)
        self.authenticate(self.other.login, self.other.login)
        token = {"csrf_token": self.csrf_token()}
        self.assertEqual(self.url_open(config["next"]["url"], data=token).status_code, 404)

    def test_variants_lead_to_their_chapter_and_are_skipped_together(self):
        course = self.sections("Fictional one", "Fictional two")
        first = self.article(course, name="Fictional choice", sequence=11)
        end_a = self.article(course, name="Fictional end A", sequence=12, learning_optional=True)
        end_b = self.article(
            course, name="Fictional end B", sequence=13, learning_optional=True, learning_variant=True
        )
        last = self.article(course, name="Fictional last", sequence=21)
        course.action_learning_publish()
        member = self.member(course)
        service = self.env["training.elearning.service"].with_user(self.learner)
        service._declare(member.id, first.id)
        chapter = "/my/learning/%s?chapter=1" % member.id
        self.assertEqual(service._steps(member, first.id)["next"]["url"], chapter)
        self.assertEqual(service._steps(member, end_a.id)["next"]["id"], last.id)
        self.assertEqual(service._steps(member, end_b.id)["next"]["id"], last.id)
        self.assertEqual(service._steps(member, end_b.id)["previous"]["id"], first.id)
        self.assertEqual(service._steps(member, last.id)["previous"]["url"], chapter)

    def test_opening_video_is_listed_but_closed_until_the_previous_mission_is_finished(self):
        course = self.sections("Fictional one", "Fictional two")
        mission = self.activity(course, 11, "Fictional mission")
        opening = self.article(course, name="Fictional opening", sequence=21, learning_optional=True)
        self.activity(course, 22, "Fictional second mission")
        course.action_learning_publish()
        member = self.member(course)
        self.authenticate(self.learner.login, self.learner.login)
        address = "/my/learning/%s/activities/%s" % (member.id, opening.id)
        reader = self.url_open("/my/learning-interactive/attempt/%s" % self.start(member, mission).id)
        menu = self.url_open("/my/learning/%s" % member.id).text
        self.assertIn("Fictional opening", menu)
        self.assertNotIn(address, menu)
        self.assertEqual(self.url_open(address).status_code, 404, "a started mission is not a finished one")
        self.save(self.config(reader))
        self.assertIn(address, self.url_open("/my/learning/%s" % member.id).text)
        self.assertEqual(self.url_open(address).status_code, 200)

    def test_closing_videos_stay_closed_until_their_mission_is_finished(self):
        course = self.sections("Fictional one")
        mission = self.activity(course, 11, "Fictional mission")
        after = {"learning_optional": True, "learning_prerequisite_ids": [Command.set(mission.ids)]}
        end_a = self.article(course, name="Fictional end A", sequence=12, **after)
        self.article(course, name="Fictional end B", sequence=13, learning_variant=True, **after)
        course.action_learning_publish()
        member = self.member(course)
        self.authenticate(self.learner.login, self.learner.login)
        closing = "/my/learning/%s/activities/%s" % (member.id, end_a.id)
        reader = self.url_open("/my/learning-interactive/attempt/%s" % self.start(member, mission).id)
        self.assertIn('<button id="next" type="button" disabled>', reader.text)
        config = self.config(reader)
        token = {"csrf_token": config["csrf"]}
        self.assertFalse(self.url_open(config["next"]["url"], data=token).json()["ok"])
        self.assertEqual(self.url_open(closing).status_code, 404, "its address does not open it either")
        self.assertNotIn(closing, self.url_open("/my/learning/%s" % member.id).text)
        self.save(config)
        opened = self.url_open(config["next"]["url"], data=token).json()
        self.assertEqual(opened, {"ok": True, "url": "/my/learning/%s?chapter=1" % member.id})
        self.assertEqual(self.url_open(closing).status_code, 200)

    def test_menu_shows_locked_activities_without_any_link(self):
        course = self.sections("Fictional one", "Fictional two")
        first = self.article(course, name="Fictional first", sequence=11)
        second = self.article(course, name="Fictional second", sequence=21)
        course.action_learning_publish()
        member = self.member(course)
        self.authenticate(self.learner.login, self.learner.login)
        page = html.fromstring(self.url_open("/my/learning/%s/activities/%s" % (member.id, first.id)).content)
        chapters = page.xpath("//details[contains(@class, 'o_learning_menu_chapter')]")
        self.assertEqual([c.get("open") is not None for c in chapters], [True, False])
        self.assertIn("Verrouillé", chapters[1].text_content())
        self.assertIn(second.name, chapters[1].text_content())
        self.assertFalse(chapters[1].xpath(".//a"))


@tagged("post_install", "-at_install")
class TestWelcome(NavigationCase):
    def curriculum(self):
        first, lesson = self.edition("Fictional first module")
        second, _lesson = self.edition("Fictional second module", prerequisites=first)
        path = self.path([(first, True), (second, True)])
        registration = self.activation(path).registration_id
        return path, registration, registration._member(first.id), lesson

    def test_first_visit_starts_with_the_welcome_page_then_the_learner_continues(self):
        path, registration, member, lesson = self.curriculum()
        self.learner.name = "Camille Fictional"
        root = "/my/learning-paths/%s" % registration.id
        self.authenticate(self.learner.login, self.learner.login)
        self.assertEqual(self.url_open(root + "/welcome").status_code, 404, "no title, no welcome page")
        self.assertEqual(self.url_open(root, allow_redirects=False).status_code, 200)
        stream = io.BytesIO()
        Image.new("RGB", (64, 36), "#0b2545").save(stream, "JPEG")
        # Registered learners keep their composition; its presentation may still improve.
        self.assertTrue(path.bound_at)
        path.write(
            {
                "welcome_title": "Bonjour {prenom}, on t’attendait.",
                "welcome_text": "Fictional message",
                "welcome_facts": "Two modules\n\nNo experience",
                "welcome_button": "Rejoindre l’équipe",
                "welcome_image": BinaryBytes(stream.getvalue()),
            }
        )
        with self.assertRaises(ValidationError):
            path.write({"welcome_text": "Fictional", "introduction": "Fictional changed obligations"})
        for url in (root, "/my/learning/%s" % member.id):
            response = self.url_open(url, allow_redirects=False)
            self.assertEqual(response.status_code, 303)
            self.assertTrue(response.headers["Location"].endswith(root + "/welcome"))
        page = html.fromstring(self.url_open(root + "/welcome").content)
        self.assertEqual(page.xpath("//h1")[0].text_content(), "Bonjour Camille, on t’attendait.")
        self.assertEqual(len(page.xpath("//ul[contains(@class, 'welcome_facts')]/li")), 2)
        start = page.xpath("//a[contains(@class, 'welcome_start')]")[0]
        self.assertEqual(start.text_content(), "Rejoindre l’équipe")
        course = self.url_open(start.get("href"), allow_redirects=False)
        self.assertEqual(course.status_code, 200)
        self.assertIn(root + "/welcome", course.text, "the welcome page stays reachable from the menu")
        modules = html.fromstring(course.content).xpath("//details[contains(@class, 'o_learning_menu_module')]")
        self.assertEqual([m.get("open") is not None for m in modules], [True, False])
        self.assertEqual(self.url_open(root + "?program=1", allow_redirects=False).status_code, 200)
        image = self.url_open(root + "/welcome/image")
        self.assertEqual(image.headers["Content-Type"], "image/jpeg")
        self.assertEqual(image.headers["Cache-Control"], "no-store")
        service = self.env["training.elearning.service"].with_user(self.learner)
        service._declare(member.id, lesson.id)
        self.assertEqual(self.url_open(root, allow_redirects=False).status_code, 200)
        self.assertEqual(self.url_open("/my/learning/%s" % member.id, allow_redirects=False).status_code, 200)
        page = html.fromstring(self.url_open(root + "/welcome").content)
        self.assertEqual(page.xpath("//a[contains(@class, 'welcome_start')]")[0].text_content(), "Continuer")
        following = service._steps(member, lesson.id)["next"]
        self.assertEqual(following["chapter"], "Module 2")
        self.assertTrue(following["open"])
        self.authenticate(self.other.login, self.other.login)
        self.assertEqual(self.url_open(root + "/welcome").status_code, 404)
        self.assertEqual(self.url_open(root + "/welcome/image").status_code, 404)
