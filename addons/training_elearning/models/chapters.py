"""Chapters of an autonomous course: the course sections, completed in order.

A chapter is a section of the course (``slide.slide`` category). It is done when its
required lessons are consulted and its practical work and exercises are done, whatever the
score: a submitted practical work counts even before its correction. A chapter opens
when the previous ones are done, unless the access keeps every chapter open. The exams of the last chapter form a final step,
open once every chapter is done.
"""

import re

from odoo import api, models
from odoo.exceptions import AccessError

LESSONS = ("article", "pdf", "video")


class Service(models.AbstractModel):
    _inherit = "training.elearning.service"

    @api.private
    def _chapter_part(self, item):
        if item["kind"] in LESSONS:
            return "course"
        if item["kind"] == "task":
            return "practice"
        return "exercise"

    @api.private
    def _chapter_item_done(self, item, status):
        if status["complete"] or item["kind"] in LESSONS:
            return bool(status["complete"])
        if item["kind"] == "task":
            return bool(status.get("waiting_correction") or status.get("revision_requested"))
        return status.get("score") is not None or status.get("state") not in (None, "todo", "unavailable")

    @api.private
    def _chapter_outline(self, member):
        """Ordered chapters of a membership with their activities, without any progress."""
        items = member._learning_plan()["slides"]
        slides = {s.id: s for s in self.env["slide.slide"].sudo().browse([i["id"] for i in items]).exists()}
        chapters = []
        for item in items:
            section = slides[item["id"]].category_id if item["id"] in slides else self.env["slide.slide"]
            if not chapters or chapters[-1]["section"] != section:
                # The guide numbers the chapters: a numbering typed in the section name is dropped.
                name = re.sub(r"^\s*\d+\s*[.)-]\s*", "", section.name or "") or member.channel_id.name
                chapters.append({"section": section, "name": name, "items": []})
            chapters[-1]["items"].append(item)
        final = []
        # A course without sections keeps a single chapter and its former behaviour.
        if any(chapter["section"] for chapter in chapters):
            last = chapters[-1]
            final = [i for i in last["items"] if i["kind"] == "exam"]
            last["items"] = [i for i in last["items"] if i["kind"] != "exam"]
            if not last["items"]:
                chapters.pop()
        result = [
            {"key": str(number), "number": number, "name": chapter["name"], "items": chapter["items"], "final": False}
            for number, chapter in enumerate(chapters, start=1)
        ]
        if final:
            result.append({"key": "final", "number": len(result) + 1, "name": "", "items": final, "final": True})
        return result

    @api.private
    def _chapters(self, member):
        """Ordered chapters of a membership, with their items, state and lock."""
        cache = self.env.context.get("learning_chapters")
        if cache is not None and member.id in cache:
            return cache[member.id]
        result = []
        # A converted access keeps every chapter open (16 December 2026).
        opened = True
        free = member.sudo().learning_free_chapters
        for chapter in self._chapter_outline(member):
            items = []
            for item in chapter["items"]:
                status = self._item_status(member, item)
                items.append(
                    {
                        **item,
                        "part": self._chapter_part(item),
                        "status": status,
                        "done": self._chapter_item_done(item, status),
                    }
                )
            # An optional activity never holds the next chapter. A chapter made only of
            # optional activities is done once they are, but does not hold it either.
            required = [i for i in items if i["required"]]
            counted = items if chapter["final"] else required or items
            done = all(i["done"] for i in counted)
            result.append({**chapter, "items": items, "done": done, "locked": not (opened or free)})
            opened = opened and (done or not required)
        if cache is not None:
            cache[member.id] = result
        return result

    @api.private
    def _chapter_progress(self, member):
        """Share of the required items done by the chapter rules, in percent."""
        required = [i for c in self._chapters(member) for i in c["items"] if i["required"]]
        done = len([i for i in required if i["done"]])
        return round(100 * done / len(required)) if required else 100

    @api.private
    def _chapter_locked(self, member, slide_id):
        return any(
            chapter["locked"] for chapter in self._chapters(member) for i in chapter["items"] if i["id"] == slide_id
        )

    @api.private
    def _activity(self, membership_id, slide_id, *, lock=False):
        member, slide, item = super()._activity(membership_id, slide_id, lock=lock)
        if self._chapter_locked(member, slide_id):
            raise AccessError(self.env._("Finish the previous chapter first."))
        return member, slide, item
