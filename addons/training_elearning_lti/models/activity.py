"""Optional external resources. Launching is never a completion event."""
from uuid import uuid4
from datetime import timedelta
from .. import labs_core as core

from odoo import api, fields, models
from odoo.exceptions import AccessError, LockError, ValidationError
from odoo.addons.training_elearning.models.practical_progress import prepare_counter

from odoo.addons.training_lti import protocol

CATEGORY = "learning_lti"


# Identity checks prevent an RPC context from opting into this internal validation mode.
_PLAN_CHECK = object()
_PUBLISH = object()


def same_company(deployment, company):
    return bool(company and deployment and deployment.company_id == company
                == deployment.tool_id.company_id == deployment.tool_id.issuer_id.company_id)


def usable(deployment, company):
    return bool(same_company(deployment, company) and deployment.enabled
                and deployment.tool_id.enabled and deployment.tool_id.issuer_id.enabled)


class Channel(models.Model):
    _inherit = "slide.channel"
    nbr_learning_lti = fields.Integer(compute="_compute_slides_statistics", store=True)

    def _auto_init(self):
        prepare_counter(self, "nbr_learning_lti")
        return super()._auto_init()

    def action_learning_publish(self):
        # Republishing must be as strict as the first publication.
        courses = self.with_context(_lti_check=_PUBLISH)
        return super(Channel, courses).action_learning_publish()

    @api.private
    def _learning_check_contents(self):
        # Confirmation and first activation revalidate an already published plan.
        # Preserve every native check, including explicit withdrawal of a slide.
        if self.env.context.get("_lti_check") is _PUBLISH:
            return super()._learning_check_contents()
        courses = self.with_context(_lti_check=_PLAN_CHECK)
        return super(Channel, courses)._learning_check_contents()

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
        if not self._learning_available() or not self.learning_optional or not self.lti_link:
            return False
        dep = self.sudo().lti_deployment_id
        company = self.channel_id.learning_company_id
        if self.env.context.get("_lti_check") is _PLAN_CHECK and self.channel_id.learning_state == "published":
            return same_company(dep, company)
        return usable(dep, company)

    @api.private
    def _learning_plan_item(self):
        if self.slide_category != CATEGORY:
            return super()._learning_plan_item()
        return {"id": self.id, "kind": "lti", "title": self.name, "required": False,
                "prerequisites": self.learning_prerequisite_ids.ids, "link": self.lti_link,
                "deployment": self.lti_deployment_id.id, "instructions": self.lti_instructions}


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
            labs = self.env['training.lab'].sudo().search([('slide_id', '=', item['id'])], limit=1)
            blocked = bool(labs and not labs.current_id) or status["unavailable"] or not usable(dep, member.sudo().channel_id.learning_company_id)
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
                required = [i for i in chapter["items"] if i["required"]]
                others = [i for i in chapter["items"] if i["kind"] != "lti"]
                chapter["done"] = all(i["done"] for i in required or others)
                opened = opened and (chapter["done"] or not required)
        return chapters

    @api.private
    def _activity(self, membership_id, slide_id, *, lock=False):
        member, slide, item = super()._activity(membership_id, slide_id, lock=lock)
        if item["kind"] == "lti":
            dep = slide.lti_deployment_id
            labs = self.env['training.lab'].sudo().search([('slide_id', '=', slide.id)], limit=1)
            if labs and not labs.current_id:
                raise AccessError(self.env._("Atelier désactivé."))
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
        grant = protocol.digest(str(member.id), str(member.learning_started_at), str(member.learning_ends_at))
        revision = protocol.digest(str(slide.id), str(dep.id), item["link"])
        lab = self.env['training.lab'].sudo().search([('slide_id', '=', slide.id)], limit=1)
        if lab:
            self.env.cr.execute('SELECT current_id FROM training_lab WHERE id=%s FOR SHARE SKIP LOCKED', [lab.id])
            current = self.env.cr.fetchone()
            if not current:
                raise LockError(self.env._("Atelier en cours de modification."))
            protocol.require(current[0] and current[0] == lab.current_id.id)
            revision = protocol.digest(revision, str(current[0]))
        return dep, (company, self.env.user, session, grant, revision, item["link"])

    @api.private
    def _lti_start(self, member_id, slide_id, session, origin):
        return self.env["training.lti.launch"]._begin("el", member_id, slide_id, session, origin)

    @api.private
    def _lti_finish(self, pairs, session, origin):
        return self.env["training.lti.launch"]._finish(pairs, session, origin)


class LearningLaunch(models.AbstractModel):
    _inherit = "training.lti.launch"

    @api.private
    def _resolve(self, source, grant, resource, session, origin):
        if source == "el":
            return self.env["training.elearning.service"]._lti_context(grant, resource, session, origin)
        return super()._resolve(source, grant, resource, session, origin)

    @api.private
    def _finish(self, pairs, session, origin):
        hints = dict(pairs)
        source, member, slide = self.env['training.lti.replay']._locate(
            session, hints.get('login_hint'), hints.get('lti_message_hint'))
        result = super()._finish(pairs, session, origin)
        if source == 'el':
            lab = self.env['training.lab'].sudo().search([('slide_id', '=', slide)], limit=1)
            if lab:
                dep, args, role = self._launch_context(source, member, slide, session, origin)
                protocol.require(role == protocol.LEARNER and lab.current_id)
                subject = self.env['training.lti.subject']._for_tool(dep.tool_id, self.env.user)
                scope = (args[-1], subject, dep.deployment_id, dep.tool_id.client_id)
                self.env['training.lab.session'].sudo().create(dict(
                    ticket=core.digest('open', hints['nonce'], *scope), member=member,
                    expires=fields.Datetime.now() + timedelta(seconds=90),
                    lab_id=lab.id, version_id=lab.current_id.id, user_id=self.env.uid,
                    origin=origin, binding=core.digest(*args[3:]),
                    owner=core.digest(origin, lab.company_id.id, *scope)))
        return result
