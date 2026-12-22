"""Optional external resources. Launching is never a completion event."""
from uuid import uuid4

from odoo import api, fields, models
from odoo.exceptions import AccessError, LockError, ValidationError
from odoo.addons.training_elearning.models.practical_progress import prepare_counter

from .. import protocol

CATEGORY = "learning_lti"


def usable(deployment, company):
    return bool(deployment and deployment.enabled and deployment.tool_id.enabled
                and deployment.tool_id.issuer_id.enabled
                and deployment.company_id == company == deployment.tool_id.company_id
                == deployment.tool_id.issuer_id.company_id)


class Channel(models.Model):
    _inherit = "slide.channel"
    nbr_learning_lti = fields.Integer(compute="_compute_slides_statistics", store=True)

    def _auto_init(self):
        prepare_counter(self, "nbr_learning_lti")
        return super()._auto_init()

    @api.private
    def _learning_check_graph(self):
        result = super()._learning_check_graph()
        for course in self:
            slides = course.slide_ids.filtered(lambda row: not row.is_category)
            if not slides.filtered(lambda row: row.slide_category == CATEGORY):
                continue
            if not any(row.slide_category != CATEGORY and not row.learning_optional for row in slides):
                raise ValidationError(self.env._("Conservez une activité obligatoire distincte de l’outil."))
            if any(parent.slide_category == CATEGORY for parent in slides.learning_prerequisite_ids):
                raise ValidationError(self.env._("Un lancement externe ne peut pas servir de prérequis."))
        return result


class Slide(models.Model):
    _inherit = "slide.slide"
    slide_category = fields.Selection(selection_add=[(CATEGORY, "Outil externe LTI")],
                                      ondelete={CATEGORY: "set default"})
    nbr_learning_lti = fields.Integer(compute="_compute_slides_statistics", store=True)
    lti_deployment_id = fields.Many2one("training.lti.deployment", string="Atelier autorisé", ondelete="restrict")
    lti_instructions = fields.Text("Consignes de l’activité")
    lti_link = fields.Char("Identifiant du lien LTI", readonly=True, copy=False)
    _unique_link = models.Constraint("UNIQUE(lti_link)", "Identifiant de lien déjà attribué.")

    def _auto_init(self):
        prepare_counter(self, "nbr_learning_lti")
        return super()._auto_init()

    @api.onchange("slide_category")
    def _onchange_lti(self):
        if self.slide_category == CATEGORY:
            self.learning_optional = True
            self.is_preview = False
        else:
            self.lti_deployment_id = False
            self.lti_instructions = False

    @api.model_create_multi
    def create(self, vals_list):
        for values in vals_list:
            if "lti_link" in values or "default_lti_link" in self.env.context:
                raise AccessError(self.env._("Le lien est attribué par la plateforme."))
            if values.get("slide_category", self.env.context.get("default_slide_category")) == CATEGORY:
                values.update(lti_link=uuid4().hex, learning_optional=True, is_preview=False)
        return super().create(vals_list)

    def write(self, values):
        if "lti_link" in values:
            raise AccessError(self.env._("Le lien est protégé."))
        if "slide_category" in values and any(
            (s.slide_category == CATEGORY) != (values["slide_category"] == CATEGORY) for s in self
        ):
            raise ValidationError(self.env._("Créez une activité distincte pour changer de type."))
        return super().write(values)

    @api.constrains("lti_deployment_id", "lti_instructions", "slide_category", "learning_optional",
                    "is_preview", "is_category", "channel_id", "learning_interactive_version_id",
                    "learning_practical_id")
    def _check_lti(self):
        for slide in self:
            if slide.slide_category != CATEGORY:
                if slide.lti_deployment_id or slide.lti_instructions:
                    raise ValidationError(self.env._("Choisissez le type Outil externe LTI."))
                continue
            dep = slide.lti_deployment_id
            dep.check_access("read")
            if (not slide.lti_link or not slide.channel_id.training_course_id or slide.is_category
                    or not slide.learning_optional or slide.is_preview
                    or not (slide.lti_instructions or "").strip() or len(slide.lti_instructions) > 4000
                    or slide.learning_interactive_version_id or slide.learning_practical_id
                    or ("survey_id" in slide._fields and slide.survey_id)
                    or not usable(dep.sudo(), slide.channel_id.learning_company_id)):
                raise ValidationError(self.env._("Choisissez un outil actif de cette société et précisez les consignes."))

    @api.private
    def _learning_supported(self):
        if self.slide_category != CATEGORY:
            return super()._learning_supported()
        return self._learning_available() and usable(self.sudo().lti_deployment_id, self.channel_id.learning_company_id)

    @api.private
    def _learning_plan_item(self):
        if self.slide_category != CATEGORY:
            return super()._learning_plan_item()
        return {"id": self.id, "kind": "lti", "title": self.name, "required": False,
                "prerequisites": self.learning_prerequisite_ids.ids, "link": self.lti_link,
                "deployment": self.lti_deployment_id.id, "instructions": self.lti_instructions}


class Subject(models.Model):
    _name = "training.lti.subject"
    _description = "Identité pseudonyme par client LTI"
    _log_access = False
    tool_id = fields.Many2one("training.lti.tool", required=True, ondelete="cascade")
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade")
    opaque = fields.Char(required=True)
    _single = models.Constraint("UNIQUE(tool_id,user_id)", "Identité déjà attribuée.")
    _unique = models.Constraint("UNIQUE(opaque)", "Identité déjà utilisée.")

    @api.model
    def _for_tool(self, tool, user):
        self.env.cr.execute("SELECT opaque FROM training_lti_subject WHERE tool_id=%s AND user_id=%s",
                            [tool.id, user.id])
        row = self.env.cr.fetchone()
        if row:
            return row[0]
        self.env.cr.execute("""
            INSERT INTO training_lti_subject (tool_id,user_id,opaque) VALUES (%s,%s,%s)
            ON CONFLICT (tool_id,user_id) DO UPDATE SET opaque=training_lti_subject.opaque RETURNING opaque
        """, [tool.id, user.id, uuid4().hex])
        return self.env.cr.fetchone()[0]


class Service(models.AbstractModel):
    _inherit = "training.elearning.service"

    @api.private
    def _activity_url(self, member, item):
        if item["kind"] == "lti":
            return "/my/learning/%s/lti/%s" % (member.id, item["id"])
        return super()._activity_url(member, item)

    @api.private
    def _item_status(self, member, item):
        status = super()._item_status(member, item)
        if item["kind"] == "lti":
            dep = self.env["training.lti.deployment"].sudo().browse(item["deployment"]).exists()
            blocked = status["unavailable"] or not usable(dep, member.sudo().channel_id.learning_company_id)
            status.update(complete=False, unavailable=blocked, state="unavailable" if blocked else "todo")
        return status

    @api.private
    def _chapters(self, member):
        chapters = super()._chapters(member)
        if any(i["kind"] == "lti" for c in chapters for i in c["items"]):
            # Keep each item's real status, exclude the optional tool from the chapter gate only.
            opened = True
            free = member.sudo().learning_free_chapters
            for chapter in chapters:
                chapter["locked"] = not (opened or free)
                chapter["done"] = all(i["done"] for i in chapter["items"] if i["kind"] != "lti")
                opened = opened and chapter["done"]
        return chapters

    @api.private
    def _activity(self, membership_id, slide_id, *, lock=False):
        member, slide, item = super()._activity(membership_id, slide_id, lock=lock)
        if item["kind"] == "lti":
            dep = slide.lti_deployment_id
            if (slide.slide_category != CATEGORY or item["deployment"] != dep.id
                    or item["link"] != slide.lti_link or item["required"]
                    or not usable(dep, member.channel_id.learning_company_id)):
                raise AccessError(self.env._("Cet outil est indisponible."))
        return member, slide, item

    @api.private
    def _lti_context(self, member_id, slide_id, session, origin):
        service = self.with_context(learning_chapters=None)
        # Authorize before taking locks. Keep the native channel -> membership
        # ordering and recheck access under both locks. Never lock unrelated rows.
        member = service._membership(member_id)
        for query, row_id in (
            ("SELECT id FROM slide_channel WHERE id=%s FOR SHARE SKIP LOCKED", member.channel_id.id),
            ("SELECT id FROM slide_channel_partner WHERE id=%s FOR SHARE SKIP LOCKED", member.id),
        ):
            self.env.cr.execute(query, [row_id])
            if not self.env.cr.fetchone():
                raise LockError(self.env._("Accès en cours de modification."))
        member.channel_id.invalidate_recordset()
        member.invalidate_recordset()
        member, slide, item = service._activity(member_id, slide_id)
        protocol.require(item["kind"] == "lti")
        dep = slide.lti_deployment_id
        company = member.channel_id.learning_company_id
        dep.flush_recordset(["enabled", "tool_id"])
        dep.tool_id.flush_recordset(["enabled", "issuer_id"])
        dep.tool_id.issuer_id.flush_recordset(["enabled", "origin"])
        # Shared locks allow parallel launches and serialize administrative revocations.
        self.env.cr.execute("""
            SELECT d.id FROM training_lti_deployment d
            JOIN training_lti_tool t ON t.id=d.tool_id
            JOIN training_lti_issuer i ON i.id=t.issuer_id
            WHERE d.id=%s AND d.enabled AND t.enabled AND i.enabled AND i.origin=%s
            FOR SHARE OF d,t,i
        """, [dep.id, origin])
        protocol.require(self.env.cr.fetchone())
        grant = protocol.digest(str(member.id), str(member.learning_started_at), str(member.learning_ends_at))
        revision = protocol.digest(str(slide.id), str(dep.id), item["link"])
        return dep, (company, self.env.user, session, grant, revision, item["link"])

    @api.private
    def _lti_start(self, member_id, slide_id, session, origin):
        dep, args = self._lti_context(member_id, slide_id, session, origin)
        return dep._initiate(*args, route=(session, member_id, slide_id))

    @api.private
    def _lti_finish(self, pairs, session, origin):
        protocol.require(len(pairs) == 10)
        hints = dict(pairs)
        ids = self.env["training.lti.replay"]._locate(session, hints.get("login_hint"), hints.get("lti_message_hint"))
        dep, args = self._lti_context(*ids, session, origin)
        subject = self.env["training.lti.subject"]._for_tool(dep.tool_id, self.env.user)
        return dep._authorize(*args, subject, pairs)


class LaunchEvent(models.Model):
    """Short-lived technical events. Never store personal identities or OIDC parameters."""
    _name = "training.lti.event"
    _description = "Trace technique LTI"
    _order = "id desc"
    _rec_name = "reference"
    _log_access = False

    company_id = fields.Many2one("res.company", string="Société", required=True, ondelete="cascade")
    reference = fields.Char("Référence", required=True, index=True)
    event_at = fields.Datetime("Date", required=True, default=fields.Datetime.now, index=True)
    step = fields.Selection([("init", "Départ"), ("authorize", "Autorisation")], string="Étape", required=True)
    outcome = fields.Selection([
        ("issued", "Formulaire émis"), ("disabled", "Accès ou ressource indisponible"),
        ("invalid", "Demande refusée"), ("busy", "Accès concurrent"),
        ("config", "Configuration à vérifier"),
    ], string="Résultat technique", required=True)

    @api.autovacuum
    def _purge(self):
        self.env.cr.execute("""
            DELETE FROM training_lti_event WHERE id IN (
                SELECT id FROM training_lti_event
                WHERE event_at < (clock_timestamp() AT TIME ZONE 'UTC') - interval '14 days'
                ORDER BY event_at LIMIT 5000 FOR UPDATE SKIP LOCKED
            )
        """)
        return self.env.cr.rowcount, int(self.env.cr.rowcount == 5000)
