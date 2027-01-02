"""Where a learner stands in a course or curriculum: neighbours, course menu and welcome page."""

from uuid import uuid4

from odoo import api, fields, models
from odoo.exceptions import AccessError, MissingError


class Slide(models.Model):
    _inherit = "slide.slide"
    learning_variant = fields.Boolean(
        string="Variante de l’activité précédente",
        help="L’apprenant suit cette activité ou la précédente, selon ses choix : "
        "la navigation le laisse choisir dans la page du chapitre.",
    )


class Service(models.AbstractModel):
    _inherit = "training.elearning.service"

    @api.private
    def _available(self, member, chapter, entry):
        if chapter["locked"]:
            return False
        try:
            if entry["kind"] == "task":
                self.env["training.elearning.practical.service"]._context(member.id, entry["id"])
            else:
                self._activity(member.id, entry["id"])
        except AccessError:
            return False
        return True

    @api.private
    def _chapter_label(self, chapter):
        return "Évaluation finale" if chapter["final"] else "Chapitre %s · %s" % (chapter["number"], chapter["name"])

    @api.private
    def _chapter_short_label(self, chapter):
        return "Évaluation finale" if chapter["final"] else chapter["name"]

    @api.private
    def _chapter_url(self, member, chapter):
        return "/my/learning/%s?chapter=%s" % (member.id, chapter["key"])

    @api.private
    def _step(self, member, chapter, entry, origin=None):
        """Link to an activity; an interactive one opens in its reader, without an intermediate page."""
        direct = entry["kind"] == "interactive"
        return {
            "id": entry["id"],
            "kind": entry["kind"],
            "label": entry["title"],
            # Named only when the link leaves the current chapter.
            "chapter": self._chapter_label(chapter) if chapter is not origin else False,
            "url": self._activity_url(member, entry),
            "start": "/my/learning/%s/interactive/%s/start" % (member.id, entry["id"]) if direct else False,
            "request_key": str(uuid4()) if direct else False,
            "open": self._available(member, chapter, entry),
        }

    @api.private
    def _steps(self, member, slide_id):
        """Previous and next links of an activity, in the order of the course."""
        chapters = self._chapters(member)
        flat = [(chapter, item) for chapter in chapters for item in chapter["items"]]
        slides = self.env["slide.slide"].sudo().browse([item["id"] for _chapter, item in flat]).exists()
        variants = set(slides.filtered("learning_variant").ids)
        # Variants form one group with the activity they replace: the learner follows only one of them.
        groups = []
        for chapter, item in flat:
            if item["id"] in variants and groups and groups[-1][0][0] is chapter:
                groups[-1].append((chapter, item))
            else:
                groups.append([(chapter, item)])
        index = next(n for n, group in enumerate(groups) if any(item["id"] == slide_id for _c, item in group))
        origin = groups[index][0][0]

        def step(position):
            if not 0 <= position < len(groups):
                return False
            group = groups[position]
            chapter, entry = group[0]
            values = self._step(member, chapter, entry, origin)
            if len(group) > 1:
                values.update(
                    kind="chapter",
                    label="Choisir la suite",
                    chapter=self._chapter_label(chapter),
                    url=self._chapter_url(member, chapter),
                    start=False,
                    open=any(self._available(member, chapter, entry) for chapter, entry in group),
                )
            return values

        return {"previous": step(index - 1), "next": step(index + 1) or self._next_module(member)}

    @api.private
    def _next_module(self, member):
        """After the last activity of a module, the module that follows it, once it is open."""
        path = self._course_path(member)
        if not path or not path["index"] or path["index"] >= path["count"]:
            return False
        module = path["modules"][path["index"]]
        if not module["url"]:
            return False
        return {
            "id": False,
            "kind": "module",
            "label": self._module_title(module),
            "chapter": "Module %s" % (path["index"] + 1),
            "url": module["url"],
            "start": False,
            "request_key": False,
            "open": True,
        }

    @api.private
    def _course_path(self, member):
        """Learning path this course belongs to for the person, with its modules."""
        items = self.env["training.elearning.path.item"].sudo().search([("membership_id", "=", member.id)])
        for registration in items.registration_id:
            service = self.env["training.elearning.path.service"]
            try:
                data = service._view(registration.id)
            except (AccessError, MissingError):
                continue
            rows = data["summary"]["rows"]
            index = next((n for n, row in enumerate(rows, start=1) if row["member"] == member.id), 0)
            return {
                "id": registration.id,
                "name": data["name"],
                "url": "/my/learning-paths/%s" % registration.id,
                "welcome": service._welcome_url(registration),
                "index": index,
                "count": len(rows),
                "modules": [dict(row, current=row["member"] == member.id) for row in rows],
            }
        return False

    @api.private
    def _menu(self, member, path, *, chapter=None, slide_id=None):
        """Course menu: the chapters of this course, inside the modules of its curriculum."""
        chapters = self._chapters(member)
        ongoing = next((c for c in chapters if not c["done"] and not c["locked"]), None)
        rows = []
        for row in chapters:
            state = "locked" if row["locked"] else "done" if row["done"] else "todo"
            if row is ongoing:
                state = "ongoing"
            rows.append(
                {
                    "label": self._chapter_short_label(row),
                    "url": self._chapter_url(member, row),
                    "state": state,
                    "open": row["key"] == chapter,
                    "items": [
                        {
                            "title": item["title"],
                            "kind": item["kind"],
                            "done": item["done"],
                            "current": item["id"] == slide_id,
                            "url": self._activity_url(member, item) if self._available(member, row, item) else False,
                        }
                        for item in row["items"]
                    ],
                }
            )
        counted = [c for c in chapters if not c["final"]]
        modules = []
        for number, module in enumerate(path["modules"] if path else [], start=1):
            values = {
                "number": number,
                "title": self._module_title(module),
                "current": module["current"],
                "complete": module["complete"],
                "url": module["url"],
                "done": len([c for c in counted if c["done"]]),
                "count": len(counted),
                "chapters": [],
            }
            if module["url"] and not module["current"]:
                values["chapters"] = self._chapter_names(self.env["slide.channel.partner"].sudo().browse(module["member"]))
            modules.append(values)
        return {"chapters": rows, "modules": modules, "welcome": path["welcome"] if path else False}

    @api.private
    def _module_title(self, module):
        course = self.env["slide.channel"].sudo().browse(module["course"])
        return course.training_course_id.name or module["title"]

    @api.private
    def _chapter_names(self, member):
        """Chapters of another module, with no progress: it is read when the module is opened."""
        return [
            {"label": self._chapter_short_label(c), "url": self._chapter_url(member, c)}
            for c in self._chapter_outline(member)
        ]


class PathWelcome(models.AbstractModel):
    _inherit = "training.elearning.path.service"

    @api.private
    def _welcome_url(self, registration):
        return "/my/learning-paths/%s/welcome" % registration.id if registration.path_id.welcome_title else False

    @api.private
    def _started(self, rows):
        """Whether the learner has already worked in one of these modules."""
        members = self.env["slide.channel.partner"].sudo().browse([row["member"] for row in rows if row["member"]])
        if self.env["training.elearning.interactive.attempt"].sudo().search_count(
            [("membership_id", "in", members.ids)], limit=1
        ):
            return True
        service = self.env["training.elearning.service"]
        return any(item["done"] for member in members for c in service._chapters(member) for item in c["items"])

    @api.private
    def _welcome(self, registration_id):
        registration = self._registration(registration_id)
        path = registration.path_id
        if not path.welcome_title:
            raise AccessError(self.env._("This curriculum has no welcome page."))
        data = self._view(registration.id)
        rows = data["summary"]["rows"]
        started = self._started(rows)
        opened = [row for row in rows if row["url"]]
        current = next((row for row in opened if not row["complete"]), opened[0] if opened else None)
        first_name = (self.env.user.name or "").split(" ")[0]
        return {
            "id": registration.id,
            "name": data["name"],
            "title": path.welcome_title.replace("{prenom}", first_name),
            "text": path.welcome_text,
            "facts": [line.strip() for line in (path.welcome_facts or "").splitlines() if line.strip()],
            "button": "Continuer" if started else path.welcome_button or "Commencer le parcours",
            "image": "/my/learning-paths/%s/welcome/image" % registration.id if path.welcome_image else False,
            "start": (current["url"] if started else "%s?chapter=1" % current["url"]) if current else False,
            "program": "/my/learning-paths/%s?program=1" % registration.id,
        }
