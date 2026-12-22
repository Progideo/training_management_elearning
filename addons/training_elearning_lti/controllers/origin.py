from odoo.http import request


def canonical():
    return request.httprequest.host_url.rstrip("/")
