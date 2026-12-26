"""Passage au modeleur par POST. Aucun modèle ni identifiant utilisateur dans la page."""
import re
import secrets


def render_preview(target, ticket):
    if not (re.fullmatch(r'https://[a-z0-9.-]+/preview', target)
            and re.fullmatch(r'[A-Za-z0-9_-]{43}', ticket)):
        raise ValueError('Destination ou ticket invalide')
    nonce = secrets.token_urlsafe(24)
    page = f"""<!doctype html><html lang="fr"><meta charset="utf-8">
<title>Tester le modeleur</title><form method="post" action="{target}">
<input type="hidden" name="ticket" value="{ticket}">
<button>Ouvrir la prévisualisation</button></form>
<script nonce="{nonce}">document.forms[0].submit()</script></html>"""
    policy = (f"default-src 'none'; script-src 'nonce-{nonce}'; form-action {target}; "
              "base-uri 'none'; frame-ancestors 'none'; connect-src 'none'")
    return page, [('Content-Type', 'text/html; charset=utf-8'), ('Cache-Control', 'private, no-store'),
                  ('Content-Security-Policy', policy), ('Referrer-Policy', 'origin'),
                  ('Cross-Origin-Opener-Policy', 'same-origin'), ('X-Content-Type-Options', 'nosniff')]
