"""The enrollment and frozen activity are checked again on OIDC authorization."""
import logging
from urllib.parse import parse_qsl
from uuid import uuid4

from odoo import http
from odoo.exceptions import AccessError, LockError, MissingError, ValidationError
from odoo.http import request
from odoo.addons.training_elearning.controllers.portal import private

from . import origin
from ..protocol import Refused, require
from ..transfer import form_page

_logger = logging.getLogger(__name__)
DENIED = (AccessError, LockError, MissingError, ValidationError, Refused)


def trace(step, outcome, reference):
    # Limit persistence to an authenticated account on a known company origin.
    user = request.env.user
    if not request.session.uid or user._is_public():
        return
    issuer = request.env["training.lti.issuer"].sudo().search([
        ("origin", "=", origin.canonical()), ("company_id", "in", user.company_ids.ids),
    ], limit=1)
    if issuer:
        request.env["training.lti.event"].sudo().create({
            "company_id": issuer.company_id.id, "reference": reference, "step": step, "outcome": outcome,
        })


def exchange(step, operation):
    reference = uuid4().hex[:16]
    try:
        with request.env.cr.savepoint():
            require(request.session.uid and request.session.uid == request.env.uid)
            require(not request.env.user._is_public())
            action, pairs = operation(request.env["training.elearning.service"], request.session.sid,
                                      origin.canonical())
            html, policy = form_page(action, pairs, initiation=step == "init")
            response = private(request.make_response(html, headers=[
                ("Content-Type", "text/html; charset=utf-8"), ("Content-Security-Policy", policy),
                ("X-Frame-Options", "DENY"), ("Cross-Origin-Opener-Policy", "same-origin"),
            ]))
    except DENIED as exc:
        code = ("busy" if isinstance(exc, LockError) else "config" if isinstance(exc, ValidationError)
                else "invalid" if isinstance(exc, Refused) else "disabled")
        trace(step, code, reference)
        _logger.info("LTI %s refused %s %s", step, type(exc).__name__, reference)
        return private(request.make_response(
            "Ouverture impossible. Revenez à votre formation et relancez l’activité. "
            "Si le problème persiste, communiquez cette référence au support : " + reference,
            headers=[("Content-Type", "text/plain; charset=utf-8")], status=403))
    trace(step, "issued", reference)
    _logger.info("LTI %s form_issued %s", step, reference)
    return response


class Launch(http.Controller):
    @http.route("/my/learning/<int:membership_id>/lti/<int:slide_id>", type="http",
                auth="user", website=True, methods=["GET"], sitemap=False)
    def entry(self, membership_id, slide_id, **kw):
        service = request.env["training.elearning.service"]
        try:
            member, slide, item = service._activity(membership_id, slide_id)
            require(item["kind"] == "lti")
            chapters = service._chapters(member)
            key = next(c["key"] for c in chapters if any(i["id"] == slide_id for i in c["items"]))
            return private(request.render("training_elearning_lti.activity", {
                "item": item, "tool_name": slide.lti_deployment_id.name,
                "begin": service._activity_url(member, item) + "/start",
                "back": f"/my/learning/{member.id}?chapter={key}",
            }))
        except DENIED:
            raise request.not_found() from None

    @http.route("/my/learning/<int:membership_id>/lti/<int:slide_id>/start",
                type="http", auth="user", methods=["POST"], csrf=True)
    def start(self, membership_id, slide_id, **kw):
        def initiate(service, session, origin):
            url = service._lti_start(membership_id, slide_id, session, origin)
            action, query = url.split("?", 1)
            return action, parse_qsl(query, strict_parsing=True)
        return exchange("init", initiate)

    @http.route("/training/lti/authorize", type="http", auth="public", methods=["GET"],
                sitemap=False, save_session=False)
    def authorize(self, **kw):
        def finish(service, session, origin):
            raw = request.httprequest
            require(len(raw.query_string) <= 16384 and not raw.content_length)
            form = service._lti_finish(list(raw.args.items(multi=True)), session, origin)
            return form["launch_url"], [("state", form["state"]), ("id_token", form["id_token"])]
        return exchange("authorize", finish)
