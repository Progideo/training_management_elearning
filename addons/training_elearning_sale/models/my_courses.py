"""« My courses »: purchases mandated to the signed-in company representative."""

from odoo import api, models


class TrainingMyCourses(models.AbstractModel):
    _inherit = "training.my.courses"

    @api.private
    def _company_rows(self):
        rows = super()._company_rows()
        for purchase in self.env["training.elearning.company.service"]._list():
            rows.append(
                {
                    "label": "Achat mandaté",
                    "kind": "company",
                    "name": purchase["offer"].split("\n")[0],
                    "detail": f"{purchase['reference']} · {purchase['allocated']} siège(s) attribué(s) sur {purchase['quantity']}",
                    "url": f"/my/learning-purchases/{purchase['id']}",
                    "button": "Gérer",
                    "primary": False,
                    "progress": False,
                }
            )
        return rows
