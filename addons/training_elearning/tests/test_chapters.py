"""Chapters of an autonomous course: sections completed in order, with a guide."""

from lxml import html

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged

from .test_activities import LessonCase


class ChapterCase(LessonCase):
    def chaptered(self):
        course = self.course()
        sections = self.env["slide.slide"].with_user(self.manager)
        first_section = sections.create(
            {"name": "Fictional chapter one", "channel_id": course.id, "is_category": True, "sequence": 1}
        )
        first = self.article(course, name="Fictional first lesson", sequence=2)
        second_section = sections.create(
            {"name": "2. Fictional chapter two", "channel_id": course.id, "is_category": True, "sequence": 3}
        )
        second = self.article(course, name="Fictional second lesson", sequence=4)
        self.assertEqual(first.category_id, first_section)
        self.assertEqual(second.category_id, second_section)
        course.action_learning_publish()
        return course, first, second, self.member(course)


@tagged("post_install", "-at_install")
class TestChapters(ChapterCase):
    def test_next_chapter_opens_once_the_previous_one_is_done(self):
        _course, first, second, member = self.chaptered()
        service = self.env["training.elearning.service"].with_user(self.learner)
        chapters = service._chapters(member)
        self.assertEqual([c["name"] for c in chapters], ["Fictional chapter one", "Fictional chapter two"])
        self.assertEqual([c["locked"] for c in chapters], [False, True])
        self.assertEqual(chapters[0]["items"][0]["part"], "course")
        with self.assertRaises(AccessError):
            service._activity(member.id, second.id)
        service._declare(member.id, first.id)
        self.assertEqual([c["locked"] for c in service._chapters(member)], [False, False])
        self.assertEqual(service._activity(member.id, second.id)[1], second)

    def test_optional_activities_never_hold_the_next_chapter(self):
        course = self.course()
        slides = self.env["slide.slide"].with_user(self.manager)
        for number in (1, 2, 3):
            slides.create(
                {
                    "name": "Fictional chapter %s" % number,
                    "channel_id": course.id,
                    "is_category": True,
                    "sequence": number * 10,
                }
            )
        required = self.article(course, name="Fictional required", sequence=11)
        self.article(course, name="Fictional optional", sequence=12, learning_optional=True)
        self.article(course, name="Fictional optional alone", sequence=21, learning_optional=True)
        self.article(course, name="Fictional last", sequence=31)
        course.action_learning_publish()
        member = self.member(course)
        service = self.env["training.elearning.service"].with_user(self.learner)
        self.assertEqual([c["locked"] for c in service._chapters(member)], [False, True, True])
        service._declare(member.id, required.id)
        chapters = service._chapters(member)
        self.assertEqual([c["locked"] for c in chapters], [False, False, False])
        self.assertEqual([c["done"] for c in chapters], [True, False, False])

    def test_converted_access_keeps_every_chapter_open(self):
        _course, _first, second, member = self.chaptered()
        member.with_user(self.manager).action_learning_open_chapters("Fictional converted access")
        self.assertTrue(member.learning_free_chapters)
        service = self.env["training.elearning.service"].with_user(self.learner)
        self.assertEqual([c["locked"] for c in service._chapters(member)], [False, False])
        self.assertEqual(service._activity(member.id, second.id)[1], second)
        self.assertEqual(service._chapter_progress(member), 0, "opening chapters completes nothing")

    def test_opening_chapters_requires_a_reason_and_a_manager(self):
        _course, _first, _second, member = self.chaptered()
        with self.assertRaises(ValidationError):
            member.with_user(self.manager).action_learning_open_chapters(" ")
        with self.assertRaises(AccessError):
            member.with_user(self.learner).action_learning_open_chapters("Fictional reason")
        self.assertFalse(member.learning_free_chapters)

    def test_course_without_sections_keeps_one_open_chapter(self):
        course = self.course()
        lesson = self.article(course)
        course.action_learning_publish()
        member = self.member(course)
        service = self.env["training.elearning.service"].with_user(self.learner)
        chapters = service._chapters(member)
        self.assertEqual(len(chapters), 1)
        self.assertFalse(chapters[0]["locked"])
        self.assertEqual(service._activity(member.id, lesson.id)[1], lesson)


@tagged("post_install", "-at_install")
class TestChapterPage(ChapterCase, HttpCase):
    def test_page_shows_guide_and_current_chapter_only(self):
        _course, first, second, member = self.chaptered()
        self.authenticate(self.learner.login, self.learner.login)
        page = self.url_open("/my/learning/%s" % member.id)
        self.assertEqual(page.status_code, 200)
        self.assertIn("Fictional chapter two", page.text, "the guide lists every chapter")
        self.assertIn("Fictional first lesson", page.text)
        shown = html.fromstring(page.content).get_element_by_id("learning-chapter").text_content()
        self.assertNotIn("Fictional second lesson", shown, "only the current chapter is shown")
        self.assertNotIn(">Exercices<", page.text, "activities keep the course order, without groups by type")
        locked = self.url_open("/my/learning/%s?chapter=2" % member.id)
        shown = html.fromstring(locked.content).get_element_by_id("learning-chapter").text_content()
        self.assertNotIn("Fictional second lesson", shown, "a locked chapter cannot be opened")
