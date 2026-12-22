"""One-use, self-contained HTML form, never passed to website.layout or analytics."""
from html import escape
import secrets

from .protocol import endpoint, require


def form_page(action, pairs, *, initiation=False):
    endpoint(action)
    require(len(pairs) == len(dict(pairs)))
    nonce = secrets.token_urlsafe(24)
    inputs = "".join(
        f'<input type="hidden" name="{escape(name, quote=True)}" value="{escape(value, quote=True)}">'
        for name, value in pairs
    )
    body = (
        '<!doctype html><html lang="fr"><meta charset="utf-8"><title>Ouverture de l’atelier</title>'
        '<body><p>Connexion à l’outil…</p>'
        f'<form method="post" action="{escape(action, quote=True)}">{inputs}'
        '<button type="submit">Continuer vers l’outil</button></form>'
        f'<script nonce="{nonce}">document.forms[0].submit()</script></body></html>'
    )
    allowed = action + (" 'self'" if initiation else "")
    policy = (f"default-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
              f"form-action {allowed}; script-src 'nonce-{nonce}'")
    return body, policy
