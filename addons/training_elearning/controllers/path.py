"""Native authenticated curriculum pages with no independent content grant."""

from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError, MissingError
from .portal import private


class PathPortal(http.Controller):
    @http.route("/my/learning-paths", type="http", auth="user", website=True, methods=["GET"])
    def paths(self, **kw):
        if "training.enrollment" in request.env:
            # With Training Management, « My courses » lists every path.
            return request.redirect("/my/trainings#courses_paths", code=303)
        return private(
            request.render(
                "training_elearning.path_workspace",
                {"paths": request.env["training.elearning.path.service"]._list()},
            )
        )

    @http.route(
        "/my/learning-paths/<int:registration_id>",
        type="http",
        auth="user",
        website=True,
        methods=["GET"],
    )
    def path(self, registration_id, **kw):
        try:
            data = request.env["training.elearning.path.service"]._page(registration_id)
            # « My courses » belongs to Training Management when it is installed.
            data["courses_url"] = "/my/trainings" if "training.enrollment" in request.env else "/my/learning"
            return private(request.render("training_elearning.path_page", {"path": data}))
        except (AccessError, MissingError):
            raise request.not_found() from None
