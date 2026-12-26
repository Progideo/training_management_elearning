import hmac
import json
import os
from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError, ValidationError, LockError
from odoo.addons.training_lti import protocol


class Labs(http.Controller):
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
                    result = request.env['training.lab.session']._operate(json.loads(req.get_data()))
                    status = 200
            except FileExistsError:
                status = 409
            except (KeyError, ValueError, TypeError, AccessError, ValidationError, LockError, protocol.Refused):
                pass
        return request.make_json_response(result, status=status, headers=[('Cache-Control', 'no-store')])
