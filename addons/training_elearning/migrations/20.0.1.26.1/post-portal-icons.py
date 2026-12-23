"""Refresh only the original noupdate artwork. Keep custom and hidden cards and the previous files."""

from hashlib import sha256

from odoo import SUPERUSER_ID, api
from odoo.tools import BinaryBytes, file_open

ICONS = (
    (
        "training_elearning.portal_entry_learning_paths",
        "training_elearning/static/src/img/portal-learning-paths.svg",
        "dd0b912bcf58ab4a2638499cd0a7929e29ece669323783fb560837912930a416",
    ),
    (
        "training_elearning.portal_entry_learning_certificates",
        "training_elearning/static/src/img/portal-learning-certificates.svg",
        "7c2f86ae6b49e35c2b9866f883ea51ccc324446f167c0a23505cee4ad4b0d49e",
    ),
)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid, path, original in ICONS:
        entry = env.ref(xmlid, raise_if_not_found=False)
        if not entry or not entry.image or sha256(entry.image.content).hexdigest() != original:
            continue
        # Upgrades keep every stored file referenced: retire the previous artwork as a
        # detached attachment of the card instead of overwriting its file.
        previous = env["ir.attachment"].search(
            [("res_model", "=", entry._name), ("res_id", "=", entry.id), ("res_field", "=", "image")]
        )
        previous.write({"res_field": False})
        entry.invalidate_recordset(["image"])
        with file_open(path, "rb") as stream:
            entry.write({"image": BinaryBytes(stream.read())})
