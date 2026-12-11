# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 3.4: installing a pinned release asset (owner decisions P2 and P3).

Every test builds its own archive in memory and serves it through a stand-in for urlopen, so no
test touches the network. The rules under test: the SHA-256 kept in this repository must match
before anything is written; only the named program is extracted, never a path from the archive;
the installed program must report the pinned version.
"""
import hashlib
import io
import json
import os
import re
import stat
import tarfile
import tempfile
import unittest
from unittest import mock

from quality import install_tool, tools
from quality.tests.support import ROOT

SCRIPT = b"#!/bin/sh\necho 'fake 9.9.9'\n"


def archive(members):
    """A .tar.gz in memory. members: (name, bytes) for files, or (name, None, target) for symlinks."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for member in members:
            info = tarfile.TarInfo(member[0])
            if member[1] is None:
                info.type, info.linkname = tarfile.SYMTYPE, member[2]
                tar.addfile(info)
            else:
                info.size, info.mode = len(member[1]), 0o755
                tar.addfile(info, io.BytesIO(member[1]))
    return buffer.getvalue()


def pins_for(data, version="9.9.9", digest=None):
    return {"fake": {"version": version, "member": "fake", "assets": {
        "linux-x86_64": {"url": "https://example.invalid/fake.tar.gz",
                         "sha256": digest or hashlib.sha256(data).hexdigest()}}}}


def serving(data):
    """A stand-in for urllib.request.urlopen that returns data for any request."""
    return lambda url, timeout=None: io.BytesIO(data)


class Truncated(io.BytesIO):
    """A response whose Content-Length promises more than the connection delivers, as a cut connection does."""

    def __init__(self, data, promised):
        super().__init__(data)
        self.headers = {"Content-Length": str(promised)}


def flaky(makers):
    """An opener that builds a fresh response from each maker in turn (the last one repeats) and counts calls."""
    calls = []

    def opener(url, timeout=None):
        calls.append(url)
        return makers[min(len(calls), len(makers)) - 1]()
    opener.calls = calls
    return opener


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dest = os.path.join(self.tmp.name, "bin")

    def install(self, data, **options):
        pins = options.pop("pins", None) or pins_for(data)
        return install_tool.install("fake", self.dest, platform="linux-x86_64", pins=pins, opener=serving(data), **options)

    def test_a_matching_checksum_installs_only_the_named_program(self):
        data = archive([("fake-9.9.9/fake", SCRIPT), ("fake-9.9.9/README.md", b"readme")])
        path = self.install(data)
        self.assertEqual(path, os.path.join(self.dest, "fake"))
        self.assertEqual(os.listdir(self.dest), ["fake"])
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), SCRIPT)
        self.assertTrue(os.stat(path).st_mode & stat.S_IXUSR)

    def test_a_checksum_mismatch_is_an_error_and_writes_nothing(self):
        data = archive([("fake", SCRIPT)])
        with self.assertRaises(install_tool.InstallError) as caught:
            self.install(data, pins=pins_for(data, digest="0" * 64))
        self.assertIn("checksum", str(caught.exception))
        self.assertFalse(os.path.exists(self.dest))

    def test_names_inside_the_archive_never_choose_where_files_go(self):
        data = archive([("../escape", b"x"), ("/tmp/absolute", b"x"), ("dir/fake", SCRIPT)])
        self.install(data)
        self.assertEqual(os.listdir(self.dest), ["fake"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "escape")))

    def test_a_candidate_with_a_parent_or_absolute_path_is_refused(self):
        for name in ("../fake", "/abs/fake"):
            with self.assertRaises(install_tool.InstallError, msg=name):
                self.install(archive([(name, SCRIPT)]))

    def test_a_symbolic_link_or_two_candidates_are_refused(self):
        for members in ([("fake", None, "/bin/sh")], [("a/fake", SCRIPT), ("b/fake", SCRIPT)], [("other", SCRIPT)]):
            with self.assertRaises(install_tool.InstallError, msg=repr(members)):
                self.install(archive(members))

    def test_a_program_that_reports_another_version_is_removed(self):
        data = archive([("fake", SCRIPT)])
        with self.assertRaises(install_tool.InstallError) as caught:
            self.install(data, pins=pins_for(data, version="1.0.0"))
        self.assertIn("1.0.0", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(self.dest, "fake")))

    def test_a_cut_connection_is_retried_and_then_reported_as_incomplete_not_as_a_checksum_error(self):
        data = archive([("fake", SCRIPT)])
        opener = flaky([lambda: Truncated(data[:20], len(data))])
        with self.assertRaises(install_tool.InstallError) as caught:
            install_tool.install("fake", self.dest, platform="linux-x86_64", pins=pins_for(data), opener=opener)
        self.assertIn("incomplete", str(caught.exception))
        self.assertNotIn("checksum", str(caught.exception))
        self.assertEqual(len(opener.calls), install_tool.ATTEMPTS)
        self.assertFalse(os.path.exists(self.dest))

    def test_a_retry_after_a_cut_connection_can_succeed(self):
        data = archive([("fake", SCRIPT)])
        opener = flaky([lambda: Truncated(data[:20], len(data)), lambda: io.BytesIO(data)])
        install_tool.install("fake", self.dest, platform="linux-x86_64", pins=pins_for(data), opener=opener)
        self.assertEqual(len(opener.calls), 2)

    def test_a_download_larger_than_the_limit_is_refused(self):
        data = archive([("fake", SCRIPT)])
        with mock.patch.object(install_tool, "MAX_BYTES", 10):
            with self.assertRaises(install_tool.InstallError):
                self.install(data)

    def test_an_unknown_tool_or_platform_is_an_error_that_says_what_exists(self):
        data = archive([("fake", SCRIPT)])
        with self.assertRaises(install_tool.InstallError) as caught:
            install_tool.install("fake", self.dest, platform="windows-arm64", pins=pins_for(data), opener=serving(data))
        self.assertIn("linux-x86_64", str(caught.exception))
        with self.assertRaises(install_tool.InstallError):
            install_tool.install("nothing", self.dest, platform="linux-x86_64", pins=pins_for(data), opener=serving(data))

    def test_platform_names(self):
        self.assertEqual(install_tool.platform_key("Linux", "x86_64"), "linux-x86_64")
        self.assertEqual(install_tool.platform_key("Linux", "AMD64"), "linux-x86_64")
        self.assertEqual(install_tool.platform_key("Darwin", "arm64"), "darwin-arm64")
        self.assertIsNone(install_tool.platform_key("Windows", "AMD64"))


class CommandLine(unittest.TestCase):
    def test_it_installs_and_says_what_it_verified(self):
        data = archive([("fake", SCRIPT)])
        with tempfile.TemporaryDirectory() as tmp:
            pins = os.path.join(tmp, "pins.json")
            with open(pins, "w", encoding="utf-8") as handle:
                json.dump(pins_for(data), handle)
            out = io.StringIO()
            with mock.patch("urllib.request.urlopen", serving(data)), mock.patch("sys.stdout", out):
                code = install_tool.main(["fake", "--dest", os.path.join(tmp, "bin"), "--platform", "linux-x86_64",
                                          "--pins", pins])
        self.assertEqual(code, 0)
        self.assertIn("SHA-256 verified", out.getvalue())

    def test_a_failure_exits_2(self):
        data = archive([("fake", SCRIPT)])
        with tempfile.TemporaryDirectory() as tmp:
            pins = os.path.join(tmp, "pins.json")
            with open(pins, "w", encoding="utf-8") as handle:
                json.dump(pins_for(data, digest="f" * 64), handle)
            err = io.StringIO()
            with mock.patch("urllib.request.urlopen", serving(data)), mock.patch("sys.stderr", err):
                code = install_tool.main(["fake", "--dest", os.path.join(tmp, "bin"), "--platform", "linux-x86_64",
                                          "--pins", pins])
        self.assertEqual(code, 2)
        self.assertIn("checksum", err.getvalue())


class Pins(unittest.TestCase):
    def setUp(self):
        self.pins = install_tool.load_pins()

    def test_every_asset_is_an_https_url_with_a_sha256_digest(self):
        for name, pin in self.pins.items():
            self.assertRegex(pin["version"], r"^\d+\.\d+\.\d+$", name)
            for platform, asset in pin["assets"].items():
                self.assertTrue(asset["url"].startswith("https://github.com/"), (name, platform))
                self.assertIn(pin["version"], asset["url"], (name, platform))
                self.assertRegex(asset["sha256"], r"^[0-9a-f]{64}$", (name, platform))

    def test_the_continuous_integration_platform_and_apple_silicon_are_pinned(self):
        self.assertEqual(set(self.pins), {"lychee", "actionlint"})
        for name, pin in self.pins.items():
            self.assertEqual(set(pin["assets"]), {"linux-x86_64", "darwin-arm64"}, name)

    def test_the_lychee_pin_matches_the_version_and_checksum_the_readme_records(self):
        with open(os.path.join(str(ROOT), "quality", "README.md"), encoding="utf-8") as handle:
            readme = handle.read()
        lychee = self.pins["lychee"]
        self.assertIn("Lychee %s" % lychee["version"], readme)
        self.assertIn(lychee["assets"]["darwin-arm64"]["sha256"], re.sub(r"\s+", "", readme.replace("`", "")))

    def test_a_pins_file_with_an_http_url_or_a_short_digest_is_refused(self):
        bad = {"x": {"version": "1.0.0", "member": "x", "assets": {"linux-x86_64": {"url": "http://e/x", "sha256": "0" * 64}}}}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pins.json")
            for pins in (bad, {"x": {"version": "1.0.0", "member": "x", "assets": {
                    "linux-x86_64": {"url": "https://e/x", "sha256": "abc"}}}}):
                with open(path, "w", encoding="utf-8") as handle:
                    json.dump(pins, handle)
                with self.assertRaises(install_tool.InstallError):
                    install_tool.load_pins(path)

    def test_the_pins_file_lives_with_the_shared_configuration(self):
        self.assertEqual(install_tool.PINS, tools.CONFIG / "pins.json")


if __name__ == "__main__":
    unittest.main()
