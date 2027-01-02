"""Remarks sent from a mock exam or from its correction."""

import re

from odoo import api, models

EXAM_PAGE = re.compile(r"/my/learning-exams/(\d+)")


class Remark(models.Model):
    _inherit = "training.elearning.remark"

    @api.private
    def _target(self, page):
        match = EXAM_PAGE.fullmatch(page)
        if not match:
            return super()._target(page)
        attempt = self.env["survey.user_input"].sudo().browse(int(match[1])).exists()
        member = self.env["training.elearning.service"]._membership(attempt.learning_membership_id.id, history=True)
        return {
            "membership_id": member.id,
            "slide_id": attempt.learning_slide_id.id,
            "content_version": attempt.survey_id.training_version or False,
            "exam_attempt_id": attempt.id,
        }

    @api.private
    def _place(self, values, place):
        # Questions are drawn for each attempt: the number alone would not tell the author which one it is.
        attempt = self.env["survey.user_input"].sudo().browse(values.pop("exam_attempt_id", 0))
        if attempt and place.isdecimal():
            questions = attempt.predefined_question_ids.sorted(lambda q: (q.sequence, q.id))
            if 0 < int(place) <= len(questions):
                place = "Question %s : %s" % (int(place), questions[int(place) - 1].title)
        return super()._place(values, place)
