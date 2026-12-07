"""« My eLearning certificates » tile: shown only without Training Management (5 December 2026).

The tile data is not updated by a module update, so its counter is switched here."""


def migrate(cr, version):
    cr.execute(
        """
        UPDATE portal_entry e
           SET placeholder_count = 'training_learning_certificate_count'
          FROM ir_model_data d
         WHERE d.model = 'portal.entry' AND d.res_id = e.id
           AND d.module = 'training_elearning' AND d.name = 'portal_entry_learning_certificates'
        """
    )
