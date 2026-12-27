import hmac
import json
import os
from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError, ValidationError, LockError, MissingError
from odoo.addons.training_lti import protocol
from odoo.addons.training_lti.controllers import origin
from ..preview import render_preview


class Labs(http.Controller):
    @http.route('/training/labs/preview/<int:lab_id>', type='http', auth='user',
                methods=['GET'], sitemap=False)
    def preview_lab(self, lab_id, **kw):
        try:
            lab = request.env['training.lab'].browse(lab_id).exists()
            if not lab:
                return request.not_found()
            target, ticket = request.env['training.lab.preview']._issue(lab, origin.canonical())
        except (AccessError, ValidationError, MissingError, ValueError, protocol.Refused):
            return request.not_found()
        page, headers = render_preview(target, ticket)
        return request.make_response(page, headers=headers)

    @http.route('/training/labs/private', type='http', auth='public', methods=['POST'],
                csrf=False, save_session=False, sitemap=False)
    def private_labs(self, **kw):
        req = request.httprequest
        key = os.environ.get('NEOPRO_LABS_SERVICE_KEY', '')
        status, result = 403, {}
        if (len(key) >= 43 and req.mimetype == 'application/octet-stream'
                and 0 < (req.content_length or 0) <= 2200000
                and hmac.compare_digest(req.headers.get('X-Labs-Service', '').encode(), key.encode())):
            try:
                with request.env.cr.savepoint():
                    data = json.loads(req.get_data())
                    if data['op'] == 'preview':
                        result = request.env['training.lab.preview']._consume(data)
                    else:
                        result = request.env['training.lab.session']._operate(data)
                    status = 200
            except FileExistsError:
                status = 409
            except LockError:
                # Nothing was stored: Labs may send the same request again.
                status, result = 503, {'retry': 'lock'}
            except (MissingError, KeyError, ValueError, TypeError, AccessError, ValidationError, protocol.Refused):
                pass
        return request.make_json_response(result, status=status, headers=[('Cache-Control', 'no-store')])
