from odoo.tests import TransactionCase, tagged
from odoo.tools import convert_file


@tagged("post_install", "-at_install")
class TestCronChoiceKept(TransactionCase):
    """A module update never restarts a scheduled task stopped by the operator."""

    def test_update_keeps_the_operator_choice(self):
        for filename, names in {
            "purchase_reports.xml": ("cron_purchase_report_closure",),
        }.items():
            for name in names:
                with self.subTest(task=name):
                    cron = self.env.ref("training_elearning_sale." + name)
                    # Databases installed before this rule have no protection on the record itself.
                    self.env["ir.model.data"].search(
                        [("module", "=", "training_elearning_sale"), ("name", "=", name)]
                    ).noupdate = False
                    for active in (False, True):
                        cron.write({"active": active, "interval_number": 77})
                        convert_file(self.env, "training_elearning_sale", "data/" + filename, {}, mode="update")
                        self.assertEqual(cron.active, active)
                        self.assertEqual(cron.interval_number, 77)
