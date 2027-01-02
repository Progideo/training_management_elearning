"""One address for the remarks sent from every page of an online course."""

from odoo import http
from odoo.exceptions import AccessError, MissingError, ValidationError
from odoo.http import request
from .portal import private


class Remark(http.Controller):
    @http.route("/my/learning-remark", type="http", auth="user", methods=["POST"])
    def remark(self, page="", message="", request_key="", kind="", place="", **post):
        try:
            request.env["training.elearning.remark"]._submit(page, message, request_key, kind=kind, place=place)
        except (AccessError, MissingError):
            raise request.not_found() from None
        except ValidationError as error:
            return private(request.make_json_response({"ok": False, "error": str(error)}, status=400))
        return private(request.make_json_response({"ok": True}))
