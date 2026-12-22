"""Check installed portal images and a hidden card across two upgrades."""

from hashlib import sha256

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
for xmlid, path, old in cards:
    card = env.ref(xmlid)
    with file_open(path, "rb") as stream:
        expected = stream.read()
    assert card.image.content == expected
    assert (sha256(expected).hexdigest() == old) == (phase == "before")
    if phase == "before":
        card.write({"show_in_portal": False, "sequence": 327})
    else:
        assert not card.show_in_portal and card.sequence == 327
env.cr.commit()
print("PORTAL_ICONS_OK", phase)
