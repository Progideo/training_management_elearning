from urllib.parse import parse_qsl
from odoo import http
from odoo.http import request
from odoo.addons.training_lti.controllers.launch import exchange, private, DENIED, require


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
            url = service._begin("el", membership_id, slide_id, session, origin)
            action, query = url.split("?", 1)
            return action, parse_qsl(query, strict_parsing=True)
        return exchange("init", initiate)

