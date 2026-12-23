"""The last check before a release: every file is there, whole, and nothing else."""
import unittest

import testkit
import hashlib
import io
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "tools"))
import release_check as rc

INSIDE = ("viola.exe", "ViolaDesktop.exe", "Viola.apk", "LICENSE.txt", "THIRD_PARTY_NOTICES.md", "python/pythonw.exe", "agent/viola_local.py")


def packed(*names):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n in names:
            z.writestr(n, "x")
    return out.getvalue()


class Release(unittest.TestCase):
    def setUp(self):
        self.dir = testkit.DATA / "release"
        self.dir.mkdir(exist_ok=True)
        for f in self.dir.iterdir():
            f.unlink()
        self.put(rc.SETUP, b"MZ program" + packed(*INSIDE) + b"rest" * 40_000)
        self.put(rc.PHONE, packed("AndroidManifest.xml"))
        self.sums()

    def put(self, name, data):
        (self.dir / name).write_bytes(data)

    def sums(self):
        self.put(rc.SUMS, "".join(f"{hashlib.sha256((self.dir / n).read_bytes()).hexdigest()}  {n}\n" for n in (rc.SETUP, rc.PHONE)).encode())

    def bad(self):
        return rc.release(self.dir, ["agent/viola_local.py"])

    def test_in_order(self):
        self.assertEqual(self.bad(), [])

    def test_changed_after_the_checksum(self):
        self.put(rc.PHONE, packed("AndroidManifest.xml", "new"))
        self.assertEqual(self.bad(), [f"{rc.PHONE}: its checksum in {rc.SUMS} is wrong"])

    def test_missing_and_extra_files(self):
        (self.dir / rc.PHONE).unlink()
        self.put("notes.log", b"x")
        self.assertEqual(self.bad(), ["notes.log: not a release file", f"{rc.PHONE} is missing", f"{rc.SUMS} lists {rc.PHONE}, which isn't there"])

    def test_inside_the_setup(self):
        self.put(rc.SETUP, b"MZ" + packed(*INSIDE[1:], "agent/test_x.py", "agent/testkit.py", "agent/.env"))
        self.sums()
        self.assertEqual(self.bad(), [f"{rc.SETUP}: viola.exe is missing inside", *(f"{rc.SETUP}: agent/{n} doesn't belong in it" for n in (".env", "test_x.py", "testkit.py"))])

    def test_no_app_at_all(self):
        self.put(rc.SETUP, b"MZ")
        self.put(rc.PHONE, b"no zip")
        self.sums()
        self.assertEqual(self.bad(), [f"{rc.SETUP}: there is no app inside", f"{rc.PHONE}: this is no phone app"])


if __name__ == "__main__":
    unittest.main()
