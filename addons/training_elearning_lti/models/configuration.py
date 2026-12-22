"""One issuer per company, multiple registrations and immutable deployment identities."""
from uuid import uuid4

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .. import protocol


def token():
    return uuid4().hex


def locked(record):
    record.ensure_one()
    record.check_access("write")
    record.lock_for_update()
    record.invalidate_recordset()
    record.check_access("write")


class Issuer(models.Model):
    _name = "training.lti.issuer"
    _description = "Émetteur LTI"
    _rec_name = "origin"

    company_id = fields.Many2one("res.company", string="Société", required=True,
                                 default=lambda self: self.env.company, ondelete="restrict")
    origin = fields.Char("Origine HTTPS de la plateforme", required=True)
    code = fields.Char(readonly=True, copy=False, required=True)
    enabled = fields.Boolean("Autoriser les signatures", default=False)
    ring = fields.Json(readonly=True, copy=False)
    jwks_url = fields.Char("Adresse JWKS", compute="_display_keys")
    next_file = fields.Char("Fichier à monter", compute="_display_keys")
    current_kid = fields.Char("Clé de signature", compute="_display_keys")
    staged_kid = fields.Char("Clé prépubliée", compute="_display_keys")
    previous_kid = fields.Char("Ancienne clé publique", compute="_display_keys")

    _per_company = models.Constraint("UNIQUE(company_id)", "Un seul émetteur par société.")
    _unique_origin = models.Constraint("UNIQUE(origin)", "Cette origine est déjà utilisée.")
    _unique_code = models.Constraint("UNIQUE(code)", "Identifiant déjà utilisé.")

    @api.depends("ring", "origin", "code")
    def _display_keys(self):
        for item in self:
            ring = item.ring or {}
            item.jwks_url = f"{item.origin}/training/lti/jwks/{item.code}" if item.code else False
            item.next_file = f"{protocol.KEY_DIR}/{ring['next']}.pem" if ring.get("next") else False
            for phase in ("current", "staged", "previous"):
                item[phase + "_kid"] = ring.get(phase, {}).get("public", {}).get("kid", False)

    @api.model_create_multi
    def create(self, vals_list):
        if any(v.get("enabled") or v.keys() & {"ring", "code"} for v in vals_list):
            raise AccessError(self.env._("Créez un émetteur désactivé, sans clé dans Odoo."))
        return super().create([dict(v, ring={"next": token()}, code=token(), enabled=False)
                               for v in vals_list])

    @api.constrains("origin")
    def _check_origin(self):
        for record in self:
            try:
                protocol.endpoint(record.origin, origin=True)
            except protocol.Refused:
                raise ValidationError(self.env._("Origine HTTPS attendue, sans chemin ni barre finale.")) from None

    def write(self, vals):
        if vals.keys() - {"enabled"}:
            raise AccessError(self.env._("L’identité de la plateforme et ses clés sont protégées."))
        if vals.get("enabled"):
            for record in self:
                locked(record)
                record._material("current")
        return super().write(vals)

    def _material(self, phase):
        self.ensure_one()
        key = self.ring.get(phase, {})
        try:
            pem, public = protocol.key_material(key.get("slot"))
            protocol.require(public == key.get("public"))
            return pem, public
        except protocol.Refused:
            raise ValidationError(self.env._("Clé de signature indisponible ou différente de la clé publique.")) from None

    def _apply_ring(self, ring, **values):
        return super().write(dict(values, ring=ring))

    def action_stage(self):
        locked(self)
        ring = self.ring
        if ring.get("staged"):
            raise ValidationError(self.env._("Une clé est déjà en attente."))
        try:
            _, public = protocol.key_material(ring["next"])
        except protocol.Refused:
            raise ValidationError(self.env._("Vérifiez le montage, les droits et la clé RSA.")) from None
        if public["kid"] in (self.current_kid, self.previous_kid):
            raise ValidationError(self.env._("Utilisez une nouvelle paire de clés."))
        ring["staged"] = {"slot": ring["next"], "public": public}
        ring["next"] = token()
        self._apply_ring(ring)

    def action_rotate(self):
        locked(self)
        ring = self.ring
        if ring.get("previous"):
            raise ValidationError(self.env._("Retirez d’abord l’ancienne clé publique."))
        self._material("staged")
        if ring.get("current"):
            ring["previous"] = {"public": ring["current"]["public"]}
        ring["current"] = ring.pop("staged")
        self._apply_ring(ring)

    def action_retire(self):
        locked(self)
        ring = self.ring
        ring.pop("previous", None)
        self._apply_ring(ring)

    def action_cancel_stage(self):
        locked(self)
        ring = self.ring
        ring.pop("staged", None)
        self._apply_ring(ring)

    def action_revoke(self):
        locked(self)
        self._apply_ring({"next": token()}, enabled=False)

    def _jwks(self):
        self.ensure_one()
        return protocol.public_keys([self.ring.get(k, {}) for k in ("current", "previous", "staged")])


class Tool(models.Model):
    _name = "training.lti.tool"
    _description = "Fournisseur LTI"
    _check_company_auto = True

    name = fields.Char("Fournisseur", required=True)
    company_id = fields.Many2one("res.company", string="Société", required=True, ondelete="restrict",
                                 default=lambda self: self.env.company)
    issuer_id = fields.Many2one("training.lti.issuer", string="Émetteur", required=True,
                                check_company=True, ondelete="restrict")
    client_id = fields.Char("Identifiant client", required=True, copy=False)
    login_url = fields.Char("Initiation OIDC", required=True)
    redirects = fields.Text("Redirections HTTPS, une par ligne", required=True)
    enabled = fields.Boolean("Autorisé", default=False)
    _client = models.Constraint("UNIQUE(issuer_id, client_id)", "Client déjà enregistré.")

    @api.constrains("login_url", "redirects", "client_id")
    def _validate_registration(self):
        for tool in self:
            try:
                protocol.identifier(tool.client_id)
                protocol.urls(tool.login_url, tool.login_url, tool.redirects.splitlines())
            except protocol.Refused:
                raise ValidationError(self.env._("Vérifiez le client et les URL HTTPS de même hôte.")) from None

    def write(self, vals):
        if vals.keys() - {"enabled", "name"}:
            raise ValidationError(self.env._("Désactivez ce client et créez une nouvelle inscription."))
        return super().write(vals)


class Deployment(models.Model):
    _name = "training.lti.deployment"
    _description = "Déploiement LTI"
    _check_company_auto = True

    name = fields.Char("Nom pour les auteurs", required=True)
    company_id = fields.Many2one("res.company", string="Société", required=True, ondelete="restrict",
                                 default=lambda self: self.env.company)
    tool_id = fields.Many2one("training.lti.tool", string="Fournisseur", required=True,
                              check_company=True, ondelete="restrict")
    deployment_id = fields.Char("Identifiant de déploiement", required=True, copy=False)
    target = fields.Char("Cible HTTPS", required=True)
    enabled = fields.Boolean("Autorisé", default=False)
    _deployment = models.Constraint("UNIQUE(company_id, deployment_id)", "Déploiement déjà enregistré.")

    @api.constrains("deployment_id", "target", "tool_id")
    def _validate_deployment(self):
        for record in self:
            try:
                protocol.identifier(record.deployment_id)
                protocol.urls(record.tool_id.login_url, record.target, record.tool_id.redirects.splitlines())
            except protocol.Refused:
                raise ValidationError(self.env._("Vérifiez l’identifiant et l’hôte de la cible.")) from None

    def write(self, vals):
        if vals.keys() - {"enabled", "name"}:
            raise ValidationError(self.env._("Créez un déploiement distinct pour changer la cible."))
        return super().write(vals)

    def _adapter(self, company):
        self.ensure_one()
        self.check_access("read")
        tool = self.tool_id
        issuer = tool.issuer_id
        if not (self.enabled and tool.enabled and issuer.enabled
                and self.company_id == company == tool.company_id == issuer.company_id):
            raise AccessError(self.env._("Déploiement indisponible."))
        return protocol.Adapter(issuer.origin, tool.client_id, self.deployment_id,
                                tool.login_url, self.target, tool.redirects.splitlines())

    def _scope(self, company, user, session, grant, revision, link):
        # LTI-02 must re-authorize membership and prerequisites before both calls.
        self.ensure_one()
        protocol.require(user and user.id and company.id and user.active and not user._is_public())
        scope = protocol.digest(str(company.id), self.tool_id.issuer_id.origin, self.tool_id.client_id)
        binding = protocol.digest(scope, self.deployment_id, str(user.id), session, grant, revision, link,
                                  str(self.write_date), str(self.tool_id.write_date),
                                  self.tool_id.issuer_id.current_kid)
        return scope, binding

    def _initiate(self, company, user, session, grant, revision, link, *, route=None):
        adapter = self._adapter(company)
        _, binding = self._scope(company, user, session, grant, revision, link)
        login, message = self.env["training.lti.replay"]._issue(binding, route=route)
        return adapter.initiate(login, message)

    def _authorize(self, company, user, session, grant, revision, link, subject, pairs):
        adapter = self._adapter(company)
        scope, binding = self._scope(company, user, session, grant, revision, link)
        pairs = list(pairs)
        hints = dict(pairs)
        login, message = hints.get("login_hint"), hints.get("lti_message_hint")

        def consume(nonce):
            self.env["training.lti.replay"]._consume(binding, login, message, scope, nonce)
            return subject, link

        return adapter.authorize(pairs, login, message, consume=consume,
                                 signing_key=lambda: self.tool_id.issuer_id._material("current"))
