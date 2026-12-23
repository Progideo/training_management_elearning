"""Check installed portal images and a hidden card across two upgrades."""

from hashlib import sha1, sha256

from odoo.tools import file_open

assert env.cr.dbname == "tm_suite_test"
cards = (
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
previous = []
for xmlid, path, old in cards:
    card = env.ref(xmlid)
    with file_open(path, "rb") as stream:
        expected = stream.read()
    assert card.image.content == expected
    assert (sha256(expected).hexdigest() == old) == (phase == "before")
    current = env["ir.attachment"].search(
        [("res_model", "=", card._name), ("res_id", "=", card.id), ("res_field", "=", "image")]
    )
    assert len(current) == 1 and current.store_fname
    if phase == "before":
        card.write({"show_in_portal": False, "sequence": 327})
        previous.append(f"{card.id}:{current.store_fname}:{current.checksum}")
    else:
        assert not card.show_in_portal and card.sequence == 327
params = env["ir.config_parameter"]
if phase == "before":
    params.set_str("tm_ci.portal_icons.previous_elearning", ",".join(previous))
else:
    # The upgrade must keep each previous file stored and referenced, detached from its card.
    for item in params.get_str("tm_ci.portal_icons.previous_elearning").split(","):
        card_id, store_fname, checksum = item.split(":")
        kept = env["ir.attachment"].search(
            [
                ("res_model", "=", "portal.entry"),
                ("res_id", "=", int(card_id)),
                ("res_field", "=", False),
                ("store_fname", "=", store_fname),
            ]
        )
        assert len(kept) == 1 and kept.checksum == checksum and sha1(kept.raw).hexdigest() == checksum
env.cr.commit()
print("PORTAL_ICONS_OK", phase)
