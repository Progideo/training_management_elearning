from odoo.tests import TransactionCase, tagged
from odoo.tools import convert_file


@tagged("post_install", "-at_install")
class TestCronChoiceKept(TransactionCase):
    """A module update never restarts a scheduled task stopped by the operator."""

    def test_update_keeps_the_operator_choice(self):
        for filename, names in {
            "notices.xml": ("cron_learning_notices",),
            "reminders.xml": ("cron_scoped_notifications",),
            "review_notices.xml": ("cron_review_notifications", "cron_review_closure"),
            "path_notices.xml": ("cron_path_starts", "cron_path_notifications"),
            "certificate_notices.xml": ("cron_certificate_notifications",),
        }.items():
            for name in names:
                with self.subTest(task=name):
                    cron = self.env.ref("training_elearning." + name)
                    # Databases installed before this rule have no protection on the record itself.
                    self.env["ir.model.data"].search(
                        [("module", "=", "training_elearning"), ("name", "=", name)]
                    ).noupdate = False
                    for active in (False, True):
                        cron.write({"active": active, "interval_number": 77})
                        convert_file(self.env, "training_elearning", "data/" + filename, {}, mode="update")
                        self.assertEqual(cron.active, active)
                        self.assertEqual(cron.interval_number, 77)
