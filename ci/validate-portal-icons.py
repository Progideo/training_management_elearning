"""Upgrade from the last release with the old artwork in a disposable database."""

from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TM = ROOT / ".dependencies/training_management"
PREVIOUS = ROOT / ".dependencies/previous_portal/addons"
sys.path.insert(0, str(TM / "tests/ci"))
from run_suite import Database, checked  # noqa: E402

folder = ROOT / "ci-results/portal-icons"
with Database("portal_icons", folder) as db:

    def command(source, *args):
        cmd = db.odoo(
            *args, "--addons-path=/usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons,/mnt/elearning-addons"
        )
        index = cmd.index("-e")
        cmd[index:index] = ["-v", f"{source}:/mnt/elearning-addons:ro"]
        return cmd

    for source, flag, phase in (
        (PREVIOUS, "-i", "before"),
        (ROOT / "addons", "-u", "after"),
        (ROOT / "addons", "-u", "preserved"),
    ):
        checked(
            command(source, flag, "training_elearning", "--without-demo", "--stop-after-init"),
            folder / f"{phase}.log",
        )
        with tempfile.TemporaryFile(mode="w+") as stream:
            stream.write(f"phase = {phase!r}\n" + (ROOT / "ci/probe-portal-icons.py").read_text())
            stream.seek(0)
            result = checked(command(source, "shell", "--no-http"), folder / f"{phase}-check.log", stdin=stream)
            assert f"PORTAL_ICONS_OK {phase}" in result
