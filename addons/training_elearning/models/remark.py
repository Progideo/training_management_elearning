"""Learner remarks sent to the author of a course, from any of its pages."""

import logging
import re

from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError

_logger = logging.getLogger(__name__)

KINDS = [("error", "Erreur"), ("hard", "Trop difficile"), ("easy", "Trop simple"), ("idea", "Suggestion")]
COURSE_PAGE = re.compile(r"/my/learning/(\d+)(?:/[a-z]+/(\d+))?")
READER_PAGE = re.compile(r"/my/learning-interactive/attempt/(\d+)")


class Course(models.Model):
    _inherit = "slide.channel"

    learning_author_id = fields.Many2one(
        "res.partner",
        string="Auteur",
        domain="[('email', '!=', False)]",
        help="Reçoit par courriel les remarques des apprenants. Sans auteur, elles vont à l’adresse de la société.",
    )

    @api.constrains("learning_author_id")
    def _check_learning_author(self):
        if self.filtered(lambda course: course.learning_author_id and not course.learning_author_id.email):
            raise ValidationError(self.env._("Give the author an email address first."))


class Remark(models.Model):
    _name = "training.elearning.remark"
    _description = "Learner Remark"
    _order = "id desc"
    _rec_name = "course_id"

    membership_id = fields.Many2one("slide.channel.partner", required=True, readonly=True, ondelete="cascade")
    course_id = fields.Many2one(related="membership_id.channel_id", store=True, string="Module")
    company_id = fields.Many2one(related="course_id.learning_company_id", string="Société")
    learner_id = fields.Many2one(related="membership_id.partner_id", string="Apprenant")
    learner_email = fields.Char(related="membership_id.partner_id.email", string="Courriel de l’apprenant")
    author_id = fields.Many2one(related="course_id.learning_author_id", string="Auteur")
    slide_id = fields.Many2one("slide.slide", string="Activité", readonly=True, ondelete="set null")
    content_version = fields.Char("Version du contenu", readonly=True)
    place = fields.Char("Étape", readonly=True)
    kind = fields.Selection(KINDS, string="Type", readonly=True)
    message = fields.Text("Remarque", required=True, readonly=True)
    state = fields.Selection(
        [("new", "Nouvelle"), ("todo", "À traiter"), ("done", "Traitée")],
        string="État",
        default="new",
        required=True,
    )
    note = fields.Text("Suivi interne")
    request_key = fields.Char(required=True, readonly=True)
    mail_id = fields.Many2one("mail.mail", readonly=True, ondelete="set null")
    _one_request = models.Constraint("UNIQUE(membership_id, request_key)", "This remark is already recorded.")

    def write(self, vals):
        # What the learner sent stays as sent; the team only follows it up.
        if not self.env.su and set(vals) - {"state", "note"}:
            raise AccessError(self.env._("Only the follow-up of a remark can be changed."))
        return super().write(vals)

    @api.private
    def _target(self, page):
        """Course, activity and content version of a page, rechecked for the current learner."""
        service = self.env["training.elearning.service"]
        if match := READER_PAGE.fullmatch(page):
            attempt = self.env["training.elearning.interactive.attempt"].sudo().browse(int(match[1])).exists()
            member = service._membership(attempt.membership_id.id, history=True)
            return {
                "membership_id": member.id,
                "slide_id": attempt.slide_id.id,
                "content_version": attempt.version_id.number,
            }
        if match := COURSE_PAGE.fullmatch(page):
            member = service._membership(int(match[1]), history=True)
            values = {"membership_id": member.id}
            if match[2]:
                item = next((i for i in member._learning_plan()["slides"] if i["id"] == int(match[2])), None)
                if not item:
                    raise AccessError(self.env._("This private learning activity is unavailable."))
                version = self.env["training.elearning.version"].sudo().browse(item.get("version") or 0).exists()
                values.update(slide_id=item["id"], content_version=version.number or False)
            return values
        raise AccessError(self.env._("This private learning activity is unavailable."))

    @api.private
    def _place(self, values, place):
        """What the page says about the position of the learner, as plain text."""
        return " ".join(place.split())[:200] or False

    @api.private
    def _submit(self, page, message, request_key, *, kind=False, place=""):
        message = message.strip()
        if not message or len(message) > 4000 or not 8 <= len(request_key) <= 80:
            raise ValidationError(self.env._("Write a remark of 4,000 characters at most."))
        if kind and kind not in dict(KINDS):
            raise ValidationError(self.env._("Choose a listed kind of remark."))
        values = self._target(page)
        remarks = self.sudo().with_context({})
        known = [("membership_id", "=", values["membership_id"]), ("request_key", "=", request_key)]
        remark = remarks.search(known, limit=1)
        if not remark:
            place = self._place(values, place)
            remark = remarks.create(
                {
                    **values,
                    "place": place,
                    "kind": kind or False,
                    "message": message,
                    "request_key": request_key,
                }
            )
            remark._notify_author()
        return remark

    @api.private
    def _recipient(self):
        author = self.author_id
        return author if author.active and author.email else self.company_id.partner_id

    @api.private
    def _notify_author(self):
        """The remark is kept in Odoo even when its email cannot be prepared."""
        self.ensure_one()
        recipient = self._recipient()
        if not recipient.email:
            return
        try:
            with self.env.cr.savepoint():
                self.mail_id = self.env.ref("training_elearning.remark_mail").send_mail(
                    self.id, email_values={"recipient_ids": [(6, 0, recipient.ids)]}
                )
        except Exception:
            _logger.exception("The email of learner remark %s was not prepared", self.id)
