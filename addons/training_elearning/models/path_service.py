"""The learner receives only their own curriculum aggregation and native course links."""

from odoo import api, fields, models
from odoo.tools import format_datetime
from odoo.exceptions import AccessError


class Service(models.AbstractModel):
    _name = "training.elearning.path.service"
    _description = "Private Learner Curriculum Workspace"

    @api.private
    def _registration(self, registration_id):
        registration = self.env["training.elearning.path.registration"].sudo().browse(registration_id).exists()
        user = self.env.user
        if (
            not registration
            or not user.active
            or user._is_public()
            or registration.user_id != user
            or registration.partner_id != user.partner_id
            or registration.company_id not in user.company_ids
        ):
            raise AccessError(self.env._("This personal curriculum context is unavailable."))
        return registration

    @api.private
    def _list(self):
        registrations = self.env["training.elearning.path.registration"].sudo().search([("user_id", "=", self.env.uid)])
        result = []
        for registration in registrations:
            try:
                result.append(self._view(registration.id))
            except AccessError:
                continue
        return result

    @api.private
    def _view(self, registration_id):
        registration = self._registration(registration_id)
        summary = registration._summary()
        for row in summary["rows"]:
            row["url"] = False
            if row["member"]:
                try:
                    self.env["training.elearning.service"]._membership(row["member"])
                    row["url"] = "/my/learning/%s" % row["member"]
                except AccessError:
                    row["url"] = False
        contexts = []
        now = fields.Datetime.now()
        for activation in registration.activation_ids.sorted("activated_at"):
            contexts.append(
                {
                    "start": activation.activated_at,
                    "until": activation.starts_until,
                    "paused": activation.start_paused,
                    "months": activation.access_months,
                    "courses": [
                        {
                            "title": item.course_id.name,
                            "start": item.access_started_at,
                            "end": item.access_ends_at,
                            "state": "active"
                            if item.activated_at
                            else (
                                "coordination"
                                if item.blocked_at
                                else (
                                    "expired"
                                    if now >= activation.starts_until
                                    else ("ready" if item._ready() else "waiting")
                                )
                            ),
                        }
                        for item in activation.item_ids
                    ],
                }
            )
        return {
            "id": registration.id,
            "name": registration.path_id.name,
            "introduction": registration.path_id.introduction,
            "summary": summary,
            "contexts": contexts,
        }


class PathPage(models.AbstractModel):
    _inherit = "training.elearning.path.service"

    @api.private
    def _modules(self, registration, data):
        """One row per module: status, chapters, next step and certificate; never another learner's data."""
        env = self.env
        tz = env.user.tz or "UTC"
        service = env["training.elearning.service"]
        items = {item.course_id.id: item for item in registration.activation_ids.item_ids}
        certificates = {
            c.membership_id.id: c
            for c in env["training.elearning.certificate"]
            .sudo()
            .search(
                [
                    ("state", "=", "valid"),
                    ("user_id", "=", env.user.id),
                    ("membership_id", "in", [row["member"] for row in data["summary"]["rows"] if row["member"]]),
                ],
                order="id desc",
            )
        }
        titles = {}
        modules = []
        for number, row in enumerate(data["summary"]["rows"], start=1):
            course = env["slide.channel"].sudo().browse(row["course"])
            title = course.training_course_id.name or course.name
            titles[row["course"]] = number
            member = env["slide.channel.partner"].sudo().browse(row["member"]) if row["member"] else False
            chapters = [c for c in service._chapters(member) if not c["final"]] if member and row["url"] else []
            done = len([c for c in chapters if c["done"]])
            details = [env._("Online course")]
            if chapters and not row["complete"]:
                details.append(env._("chapter %(current)s of %(total)s", current=min(done + 1, len(chapters)), total=len(chapters)))
            elif chapters:
                details.append(env._("%(count)s chapter(s)", count=len(chapters)))
            note = ""
            if row["complete"]:
                kind, label, button = "done", env._("Completed"), env._("View")
            elif row["url"]:
                kind, label, button = "ongoing", env._("Ongoing"), env._("Continue")
            else:
                kind, label, button = "upcoming", env._("Upcoming"), ""
                item = items.get(row["course"])
                waiting = [titles[c] for c in row.get("prerequisites", []) if c in titles]
                if item and item.blocked_at:
                    note = env._("Opening to be finalized by the coordination")
                elif waiting:
                    note = env._("Opens at the end of module %(number)s", number=waiting[-1])
            certificate = certificates.get(row["member"])
            modules.append(
                {
                    "number": number,
                    "title": title,
                    "detail": " · ".join(details),
                    "note": note,
                    "kind": kind,
                    "label": label,
                    "button": button,
                    "url": row["url"],
                    "required": row["required"],
                    "certificate": {
                        "url": "/my/learning-certificates/%s/file" % certificate.id,
                        "date": format_datetime(env, certificate.issued_at, tz=tz, dt_format="d MMMM y"),
                    }
                    if certificate
                    else False,
                }
            )
        return modules

    @api.private
    def _page(self, registration_id):
        """Values of the curriculum page (mockup 8)."""
        env = self.env
        tz = env.user.tz or "UTC"
        data = self._view(registration_id)
        registration = self._registration(registration_id)
        modules = self._modules(registration, data)
        summary = data["summary"]
        current = next((m for m in modules if m["kind"] == "ongoing"), None)
        ends = [i.access_ends_at for i in registration.activation_ids.item_ids if i.access_ends_at]
        starts = [a.starts_until for a in registration.activation_ids if a.starts_until]
        if summary["complete"]:
            kind, label = "done", env._("Completed")
        elif any(m["kind"] in ("ongoing", "done") for m in modules):
            kind, label = "ongoing", env._("Ongoing")
        else:
            kind, label = "upcoming", env._("Not started")
        path_certificate = (
            env["training.elearning.certificate"]
            .sudo()
            .search(
                [("state", "=", "valid"), ("user_id", "=", env.user.id), ("registration_id", "=", registration.id)],
                order="id desc",
                limit=1,
            )
        )
        company = registration.company_id
        return {
            "id": registration.id,
            "name": data["name"],
            "introduction": data["introduction"],
            "kind": kind,
            "label": label,
            "modules": modules,
            "current": current,
            "satisfied": summary["satisfied"],
            "required": summary["required"],
            "percentage": summary["percentage"],
            "ongoing": len([m for m in modules if m["kind"] == "ongoing"]),
            "complete": summary["complete"],
            "access_until": format_datetime(env, max(ends), tz=tz, dt_format="d MMMM y") if ends else "",
            "starts_until": format_datetime(env, max(starts), tz=tz, dt_format="d MMMM y") if starts else "",
            "paused": any(registration.activation_ids.mapped("start_paused")),
            # Modules open in order only when a course requires the previous one.
            "ordered": any(row.get("prerequisites") for row in data["summary"]["rows"]),
            "certificate": {
                "id": path_certificate.id,
                "url": "/my/learning-certificates/%s/file" % path_certificate.id,
                "date": format_datetime(env, path_certificate.issued_at, tz=tz, dt_format="d MMMM y"),
                # Public verification is managed here: with Training Management there is no
                # separate certificate list any more (7 December 2026).
                "public": path_certificate.public_enabled,
            }
            if path_certificate
            else False,
            "contact_email": company.email or "",
        }

    @api.private
    def _rows(self):
        """« My learning paths » rows of « My courses »."""
        rows = []
        for path in self._list():
            try:
                page = self._page(path["id"])
            except AccessError:
                continue
            details = [self.env._("%(count)s module(s)", count=len(page["modules"]))]
            details.append(
                self.env._("%(done)s of %(total)s completed", done=page["satisfied"], total=page["required"])
            )
            if page["access_until"]:
                details.append(self.env._("access until %(date)s", date=page["access_until"]))
            rows.append(
                {
                    "label": page["label"],
                    "kind": page["kind"],
                    "name": page["name"],
                    "detail": " · ".join(details),
                    "progress": page["percentage"] if page["kind"] == "ongoing" else False,
                    "url": "/my/learning-paths/%s" % page["id"],
                    "button": self.env._("Continue") if page["kind"] == "ongoing" else self.env._("Open"),
                    "primary": page["kind"] == "ongoing",
                }
            )
        return rows
