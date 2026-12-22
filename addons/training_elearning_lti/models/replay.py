"""Private shared storage. No bearer value, session identifier or raw nonce is stored."""
import secrets

from odoo import api, fields, models

from ..protocol import digest, require


class Replay(models.Model):
    _name = "training.lti.replay"
    _description = "Empreintes temporaires LTI"
    _log_access = False

    fingerprint = fields.Char(required=True)
    expires = fields.Datetime(required=True, index=True)
    locator = fields.Char()
    membership_ref = fields.Integer()
    slide_ref = fields.Integer()
    _route = models.Constraint("UNIQUE(locator)", "Référence déjà utilisée.")
    _once = models.Constraint("UNIQUE(fingerprint)", "Lancement déjà traité.")

    @api.model
    def _issue(self, binding, route=None):
        # Binding is reconstructed exclusively from server state at both steps.
        login, message = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        locator, member, slide = (None, None, None)
        if route:
            session, member, slide = route
            locator = digest("route", session, login, message)
        self.env.cr.execute("""
            INSERT INTO training_lti_replay (fingerprint, locator, membership_ref, slide_ref, expires)
            VALUES (%s, %s, %s, %s, (clock_timestamp() AT TIME ZONE 'UTC') + interval '180 seconds')
        """, [digest("ticket", binding, login, message), locator, member, slide])
        return login, message

    @api.model
    def _locate(self, session, login, message):
        self.env.cr.execute("""
            SELECT membership_ref, slide_ref FROM training_lti_replay
            WHERE locator = %s AND expires > (clock_timestamp() AT TIME ZONE 'UTC')
        """, [digest("route", session, login, message)])
        result = self.env.cr.fetchone()
        require(result and all(result))
        return result

    @api.model
    def _consume(self, binding, login, message, deployment, nonce):
        # A single statement. No independent commit and no cache_get/cache_set race.
        self.env.cr.execute("""
            WITH spent AS (
                DELETE FROM training_lti_replay
                WHERE fingerprint = %s AND expires > (clock_timestamp() AT TIME ZONE 'UTC')
                RETURNING id
            )
            INSERT INTO training_lti_replay (fingerprint, expires)
            SELECT %s, (clock_timestamp() AT TIME ZONE 'UTC') + interval '5 minutes' FROM spent
            ON CONFLICT (fingerprint) DO NOTHING RETURNING id
        """, [digest("ticket", binding, login, message), digest("nonce", deployment, nonce)])
        require(self.env.cr.fetchone() is not None)

    @api.autovacuum
    def _purge(self):
        self.env.cr.execute("""
            DELETE FROM training_lti_replay WHERE id IN (
                SELECT id FROM training_lti_replay
                WHERE expires <= (clock_timestamp() AT TIME ZONE 'UTC')
                ORDER BY expires LIMIT 10000 FOR UPDATE SKIP LOCKED
            )
        """)
        return self.env.cr.rowcount, int(self.env.cr.rowcount == 10000)
