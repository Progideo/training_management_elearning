"""Owned lesson entry and saves over the single common isolated-origin player."""

import json
from uuid import uuid4
from odoo import http
from odoo.http import request
from odoo.tools import format_datetime
from odoo.exceptions import AccessError, ConcurrencyError, MissingError, ValidationError, LockError
from odoo.addons.training_interactive.controllers.content import Content as CommonContent, origin
from .portal import Portal, private


class Interactive(CommonContent):
    @http.route(
        "/my/learning/<int:membership_id>/interactive/<int:slide_id>",
        type="http",
        auth="user",
        website=True,
        methods=["GET"],
    )
    def entry(self, membership_id, slide_id, **kw):
        try:
            member = request.env["training.elearning.service"]._membership(membership_id, history=True)
            item = next(
                (
                    item
                    for item in member._learning_plan()["slides"]
                    if item["id"] == slide_id and item["kind"] == "interactive"
                ),
                None,
            )
            if not item:
                raise AccessError(request.env._("This owned interactive history is unavailable."))
            available = True
            try:
                request.env["training.elearning.interactive.attempt"]._scope(membership_id, slide_id)
            except AccessError:
                available = False
            attempts = (
                request.env["training.elearning.interactive.attempt"]
                .sudo()
                .search(
                    [
                        ("membership_id", "=", membership_id),
                        ("slide_id", "=", slide_id),
                    ],
                    order="number desc",
                )
            )
            tz = request.env.user.tz or "UTC"
            rows = [
                {
                    "number": attempt.number,
                    "saved_at": format_datetime(request.env, attempt.last_saved_at, tz=tz, dt_format="EEE d MMM, HH:mm")
                    if attempt.last_saved_at
                    else False,
                    "percent": round(100 * attempt.score / attempt.maximum) if attempt.maximum else None,
                    "score": "%g / %g" % (attempt.score, attempt.maximum) if attempt.maximum else False,
                    "open": not attempt.completed,
                }
                for attempt in attempts
            ]
            scores = [row["percent"] for row in rows if row["percent"] is not None]
            slide = request.env["slide.slide"].sudo().browse(slide_id)
            values = {
                "member": member,
                "member_id": member.id,
                "slide_id": slide_id,
                "item": item,
                "available": available,
                "request_key": str(uuid4()),
                "new_key": str(uuid4()),
                # 75.0 reads « 75 % ».
                "threshold": "%g" % item["threshold"] if item["rule"] == "score" else None,
                "acquired": request.env["training.elearning.service"]._item_status(member, item)["complete"],
                "best": max(scores) if scores else None,
                # « Reprendre » reopens the latest attempt: worth offering while it is unfinished.
                "resumable": bool(rows) and rows[0]["open"],
                # A finished SCORM content keeps its answers: the learner can read them again.
                "reviewable": bool(rows)
                and not rows[0]["open"]
                and attempts[0].version_id.resource_id.format == "scorm12",
                "duration": Portal._duration(slide.completion_time),
                "timezone": tz,
                "attempts": rows,
                **Portal._activity_frame(member, slide_id),
            }
            return private(request.render("training_elearning.interactive_entry", values))
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning/<int:membership_id>/interactive/<int:slide_id>/start", type="http", auth="user", methods=["POST"]
    )
    def start(self, membership_id, slide_id, **post):
        try:
            if origin() != request.env["training.elearning.lease"]._origins()[0]:
                raise AccessError(request.env._("Launch the activity from its authorized portal origin."))
            attempt = request.env["training.elearning.interactive.attempt"]._start(
                membership_id, slide_id, post.get("request_key", ""), new=post.get("new") == "1"
            )
            return private(request.redirect("/my/learning-interactive/attempt/%s" % attempt.id, code=303))
        except (AccessError, MissingError):
            raise request.not_found() from None
        except (ValidationError, LockError) as error:
            environ = request.httprequest.environ
            tries = environ["training.lock_tries"] = environ.get("training.lock_tries", 0) + 1
            if isinstance(error, LockError) and tries < 3:
                raise ConcurrencyError("Course is being updated; retry with a fresh snapshot") from error
            return private(
                request.make_response("Le lancement ne peut pas être finalisé. Actualisez cette activité.", status=409)
            )

    @http.route("/my/learning-interactive/attempt/<int:attempt_id>", type="http", auth="user", methods=["GET"])
    def attempt(self, attempt_id, **kw):
        try:
            service = request.env["training.elearning.lease"]
            portal, content = service._origins()
            if origin() != portal:
                raise AccessError(request.env._("Use the authorized portal origin."))
            attempt = request.env["training.elearning.interactive.attempt"].browse(attempt_id)
            attempt._authorize()
            lease, token = service._issue(attempt.sudo().version_id, attempt)
            return self._parent(attempt.sudo().version_id, lease, token, portal, content, attempt)
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route("/my/learning-interactive/attempt/<int:attempt_id>/save", type="http", auth="user", methods=["POST"])
    def save(self, attempt_id, **post):
        try:
            if origin() != request.env["training.elearning.lease"]._origins()[0]:
                raise AccessError(request.env._("Use the authorized portal origin."))
            raw = post.get("payload", "")
            if len(raw) > 140000:
                return private(request.make_json_response({"ok": False}, status=413))
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValidationError(request.env._("Use a valid formative report."))
            receipt = (
                request.env["training.elearning.interactive.attempt"]
                .browse(attempt_id)
                ._save(data.get("key"), data.get("revision"), data.get("data"))
            )
            return private(request.make_json_response(receipt))
        except (AccessError, MissingError):
            raise request.not_found() from None
        except LockError:
            return private(request.make_json_response({"ok": False, "retry": "lock"}, status=503))
        except (ValueError, TypeError, RecursionError, ValidationError):
            return private(
                request.make_json_response(
                    {"ok": False, "error": "La sauvegarde est refusée. Actualisez cette activité."}, status=409
                )
            )

    @http.route("/my/learning-interactive/attempt/<int:attempt_id>/next", type="http", auth="user", methods=["POST"])
    def following(self, attempt_id, **post):
        """Address of the next activity, read once the answers are saved: they may have opened it."""
        try:
            if origin() != request.env["training.elearning.lease"]._origins()[0]:
                raise AccessError(request.env._("Use the authorized portal origin."))
            attempts = request.env["training.elearning.interactive.attempt"]
            member, slide, _item, _version = attempts.browse(attempt_id)._authorize()
            step = request.env["training.elearning.service"]._steps(member, slide.id)["next"]
            if not step or not step["open"]:
                return private(
                    request.make_json_response(
                        {"ok": False, "error": "Terminez les activités obligatoires pour ouvrir la suite."}
                    )
                )
            url = step["url"]
            if step["start"]:
                attempt = attempts._start(member.id, step["id"], step["request_key"])
                url = "/my/learning-interactive/attempt/%s" % attempt.id
            return private(request.make_json_response({"ok": True, "url": url}))
        except (AccessError, MissingError):
            raise request.not_found() from None
        except LockError:
            return private(
                request.make_json_response({"ok": False, "error": "Enregistrement en cours : réessayez dans un instant."})
            )

    @http.route("/my/learning-interactive/attempt/<int:attempt_id>/renew", type="http", auth="user", methods=["POST"])
    def renew(self, attempt_id, **post):
        try:
            if origin() != request.env["training.elearning.lease"]._origins()[0]:
                raise AccessError(request.env._("Use the authorized portal origin."))
            attempt = request.env["training.elearning.interactive.attempt"].browse(attempt_id)
            attempt._authorize()
            lease = request.env["training.elearning.lease"].sudo().browse(int(post.get("lease") or 0)).exists()
            if not lease or lease.user_id != request.env.user or lease.learning_attempt_id != attempt:
                raise AccessError(request.env._("This reader authorization belongs to another context."))
            lease._renew()
            return private(request.make_json_response({"ok": True}))
        except (AccessError, MissingError, ValueError):
            raise request.not_found() from None
