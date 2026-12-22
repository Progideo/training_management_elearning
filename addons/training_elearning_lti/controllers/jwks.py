import re
from . import origin

from odoo import http
from odoo.http import request


class Keys(http.Controller):
    @http.route("/training/lti/jwks/<string:code>", type="http", auth="public",
                methods=["GET"], save_session=False, sitemap=False)
    def jwks(self, code, **kwargs):
        if not re.fullmatch("[0-9a-f]{32}", code):
            raise request.not_found()
        # Only anonymous surface. Never serialize a record, a key path or a private key.
        issuer = request.env["training.lti.issuer"].sudo().search([("code", "=", code)], limit=1)
        if not issuer or origin.canonical() != issuer.origin:
            raise request.not_found()
        return request.make_json_response(issuer._jwks(), headers=[
            ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
        ])
