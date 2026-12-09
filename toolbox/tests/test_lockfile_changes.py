"""Tests for lockfile-changes, on temporary git repositories (no network, nothing faked)."""
import json
import os
import unittest

from helpers import GitRepos, load_piece, records, run_main

piece = load_piece("lockfile-changes")

CARGO = """version = 4

[[package]]
name = "rfd"
version = "{rfd}"
source = "registry+https://example.invalid"
dependencies = [
 "windows-sys",
]

[[package]]
name = "windows-sys"
version = "0.52.0"

[[package]]
name = "windows-sys"
version = "{ws}"
{extra}"""

UV = """version = 1

[[package]]
name = "requests"
version = "{v}"
dependencies = [
    {{ name = "idna" }},
]

[package.metadata]
name = "not-a-package"
"""


def npm(version, extra=None):
    packages = {"": {"name": "app", "version": "1.0.0"}, "node_modules/left-pad": {"version": version},
                "node_modules/@scope/tool": {"version": "2.0.0"}}
    packages.update(extra or {})
    return json.dumps({"lockfileVersion": 3, "packages": packages})


class LockfileChanges(unittest.TestCase):
    def setUp(self):
        self.repos = GitRepos()
        for folder in ("web", "py", "tools"):
            os.makedirs(os.path.join(self.repos.checkout, folder))
        self.base = self.repos.commit({"Cargo.lock": CARGO.format(rfd="0.17.2", ws="0.59.0", extra=""),
                                       "web/package-lock.json": npm("1.0.0"),
                                       "py/uv.lock": UV.format(v="2.31.0"),
                                       "go.sum": "golang.org/x/crypto v0.59.0 h1:x\ngolang.org/x/crypto v0.59.0/go.mod h1:y\n",
                                       "README.md": "x\n"}, "base")

    def tearDown(self):
        self.repos.cleanup()

    def changes(self, head, *argv):
        code, out, err = run_main(piece, ["-C", self.repos.checkout, self.base, head] + list(argv))
        return code, out, err

    def test_every_kind_of_lock_file(self):
        extra = '\n[[package]]\nname = "windows-core"\nversion = "0.61.0"\n'
        head = self.repos.commit({"Cargo.lock": CARGO.format(rfd="0.18.0", ws="0.60.2", extra=extra),
                                  "web/package-lock.json": npm("1.0.1", {"node_modules/new-dep": {"version": "0.1.0"}}),
                                  "py/uv.lock": UV.format(v="2.30.0"),
                                  "go.sum": "golang.org/x/crypto v0.60.0 h1:x\ngolang.org/x/crypto v0.60.0/go.mod h1:y\n"},
                                 "bump", branch="bump", start=self.base)
        code, out, _ = self.changes(head)
        self.assertEqual(code, 0)
        moved = {(r["file"], r["name"]): (r["old"], r["new"], r["change"]) for r in records(out)}
        self.assertEqual(moved, {
            ("Cargo.lock", "rfd"): ("0.17.2", "0.18.0", "upgraded"),
            ("Cargo.lock", "windows-sys"): ("0.59.0", "0.60.2", "upgraded"),   # 0.52.0 stayed: not reported
            ("Cargo.lock", "windows-core"): (None, "0.61.0", "added"),
            ("web/package-lock.json", "left-pad"): ("1.0.0", "1.0.1", "upgraded"),
            ("web/package-lock.json", "new-dep"): (None, "0.1.0", "added"),
            ("py/uv.lock", "requests"): ("2.31.0", "2.30.0", "downgraded"),
            ("go.sum", "golang.org/x/crypto"): ("v0.59.0", "v0.60.0", "upgraded"),
        })

    def test_changelog_line(self):
        head = self.repos.commit({"Cargo.lock": CARGO.format(rfd="0.18.0", ws="0.59.0", extra="")},
                                 "bump", branch="bump", start=self.base)
        _, out, _ = self.changes(head, "--format", "changelog", "--number", "12")
        self.assertEqual(out.strip(), "- Dependencies: rfd 0.17.2 -> 0.18.0 (#12)")
        _, out, _ = self.changes(head, "--format", "changelog", "--template", "* deps: {moves}")
        self.assertEqual(out.strip(), "* deps: rfd 0.17.2 -> 0.18.0")

    def test_changelog_line_names_the_first_few(self):
        extra = "".join(f'\n[[package]]\nname = "dep{i}"\nversion = "1.0.{i}"\n' for i in range(4))
        head = self.repos.commit({"Cargo.lock": CARGO.format(rfd="0.18.0", ws="0.59.0", extra=extra)},
                                 "bump", branch="bump", start=self.base)
        _, out, _ = self.changes(head, "--format", "changelog", "--max", "2")
        self.assertEqual(out.strip(), "- Dependencies: dep0 1.0.0 (new), dep1 1.0.1 (new) and 3 more")

    def test_an_unread_lock_file_is_named_and_other_files_ignored(self):
        head = self.repos.commit({"yarn.lock": "x\n", "README.md": "y\n"}, "yarn", branch="y", start=self.base)
        _, out, _ = self.changes(head, "--format", "text")
        self.assertEqual(out.strip(), "yarn.lock: changed, not read by this piece")

    def test_a_new_lock_file_counts_everything_as_added(self):
        head = self.repos.commit({"tools/Cargo.lock": CARGO.format(rfd="1.0.0", ws="0.59.0", extra="")},
                                 "new", branch="n", start=self.base)
        _, out, _ = self.changes(head)
        self.assertEqual({r["change"] for r in records(out)}, {"added"})

    def test_no_lock_file_moved_means_no_changelog_line(self):
        head = self.repos.commit({"README.md": "y\n"}, "docs", branch="d", start=self.base)
        code, out, err = self.changes(head, "--format", "changelog", "--number", "5")
        self.assertEqual((code, out), (0, ""))
        self.assertIn("no lock file changed", err)
        _, out, _ = self.changes(head, "--format", "text")
        self.assertEqual(out.strip(), "no lock file changed")

    def test_bad_revision(self):
        code, _, err = self.changes("no-such-ref")
        self.assertEqual(code, 4)


if __name__ == "__main__":
    unittest.main()
