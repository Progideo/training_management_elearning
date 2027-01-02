"""Native authenticated curriculum pages with no independent content grant."""

from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError, MissingError
from odoo.tools.mimetypes import guess_mimetype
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
    def path(self, registration_id, program=None, **kw):
        try:
            service = request.env["training.elearning.path.service"]
            welcome = service._welcome_url(service._registration(registration_id))
            if welcome and not program and not service._started(service._view(registration_id)["summary"]["rows"]):
                # The first visit starts with the welcome page; the program stays one click away.
                return private(request.redirect(welcome, code=303))
            data = service._page(registration_id)
            data["welcome"] = welcome
            # « My courses » belongs to Training Management when it is installed.
            data["courses_url"] = "/my/trainings" if "training.enrollment" in request.env else "/my/learning"
            return private(request.render("training_elearning.path_page", {"path": data}))
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning-paths/<int:registration_id>/welcome",
        type="http",
        auth="user",
        website=True,
        methods=["GET"],
    )
    def welcome(self, registration_id, **kw):
        try:
            data = request.env["training.elearning.path.service"]._welcome(registration_id)
            return private(request.render("training_elearning.path_welcome", {"welcome": data}))
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route("/my/learning-paths/<int:registration_id>/welcome/image", type="http", auth="user", methods=["GET"])
    def welcome_image(self, registration_id, **kw):
        try:
            path = request.env["training.elearning.path.service"]._registration(registration_id).path_id
            if not path.welcome_title or not path.welcome_image:
                raise request.not_found()
            content = path.welcome_image.content
            return private(request.make_response(content, headers=[("Content-Type", guess_mimetype(content))]))
        except (AccessError, MissingError):
            raise request.not_found() from None
