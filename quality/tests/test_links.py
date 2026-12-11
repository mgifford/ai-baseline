# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plan step 2.6: link checking with Lychee, and the adapter that classifies what it reports.

Four layers, from the one that always runs to the one that needs the most:
1. The adapter on Lychee reports saved as JSON. No tool and no network needed.
   quality/fixtures/links/samples/recorded/ holds real Lychee output. samples/synthesized/ holds
   output written by hand for statuses that could not be recorded; its files say so, and a test
   makes sure they keep saying so.
2. The runner against a stand-in for the lychee program, to test how failures of the tool itself
   are reported (these are errors, never findings and never a pass).
3. Real Lychee offline on Markdown fixtures. Skipped, with the reason, when lychee is not
   installed. With QUALITY_REQUIRE_TOOLS=1 a missing tool fails instead.
4. Real Lychee against a small local web server that answers each HTTP status. Skipped, with the
   reason, where the machine does not allow a local server to listen.
"""
import copy
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from quality import check_links
from quality.tools import ToolError, ToolMissing
from quality.tests.support import FIXTURES, ROOT, path_tool

SAMPLES = FIXTURES / "links" / "samples"
MARKDOWN = "quality/fixtures/links/markdown/"
SHARED = ROOT / "quality" / "config" / "lychee" / "lychee.toml"
STAMP = "2026-12-11T12:00:00Z"
LYCHEE_HINT = "see https://lychee.cli.rs/guides/getting-started/"


def load(relative):
    return json.loads((SAMPLES / relative).read_text(encoding="utf-8"))


def parse(report, offline=False, added=None):
    return check_links.parse(report, root="/repo", checked_at=STAMP, offline=offline, added=added)


def classes(result, source=None):
    return sorted(f.classification for f in result.findings if source is None or f.source.endswith(source))


class RecordedOffline(unittest.TestCase):
    """Real output of `lychee --offline` over quality/fixtures/links/markdown/."""

    def setUp(self):
        self.result = parse(load("recorded/offline-fixtures.json"), offline=True)

    def test_missing_file_and_missing_image_fail(self):
        self.assertEqual(classes(self.result, "missing-target.md"), ["broken-internal-target"] * 2)

    def test_missing_anchors_fail_in_this_file_and_in_another(self):
        self.assertEqual(classes(self.result, "missing-anchor.md"), ["broken-internal-anchor"] * 2)

    def test_an_address_that_cannot_be_parsed_fails_and_names_the_address(self):
        (finding,) = [f for f in self.result.findings if f.classification == "invalid-url"]
        self.assertEqual(finding.target, "http://example.com:99999/")
        self.assertEqual(finding.severity, "fail")
        self.assertEqual((finding.line, finding.column), (3, 6))

    def test_every_failure_is_one_of_these_and_nothing_else_was_reported(self):
        self.assertEqual(len(self.result.findings), 5)
        self.assertEqual({f.severity for f in self.result.findings}, {"fail"})

    def test_local_targets_are_shown_relative_to_the_repository(self):
        targets = [f.target for f in self.result.findings if f.classification.startswith("broken-internal")]
        self.assertIn(MARKDOWN + "no-such-file.md", targets)
        self.assertIn(MARKDOWN + "target.md#no-such-section", targets)
        self.assertFalse([t for t in targets if t.startswith("file:") or "/repo" in t])

    def test_web_mail_and_phone_links_are_counted_as_skipped_never_as_checked(self):
        self.assertEqual(len(self.result.skipped), 3)
        self.assertEqual(check_links.skipped_by_scheme(self.result), {"https": 1, "mailto": 1, "tel": 1})
        self.assertEqual(self.result.verified, 6)
        self.assertEqual(self.result.found, 14)

    def test_the_run_is_marked_offline_and_stamped(self):
        self.assertTrue(self.result.offline)
        self.assertEqual(self.result.checked_at, STAMP)

    def test_a_failure_gives_exit_code_1(self):
        self.assertEqual(check_links.exit_code(self.result), 1)

    def test_changed_lines_are_marked_when_the_changes_are_known(self):
        added = {MARKDOWN + "missing-target.md": {3}}
        result = parse(load("recorded/offline-fixtures.json"), added=added)
        marks = {(f.source.rsplit("/", 1)[1], f.line_changed) for f in result.findings}
        self.assertIn(("missing-target.md", True), marks)
        self.assertIn(("missing-anchor.md", False), marks)
        self.assertEqual({f.line_changed for f in self.result.findings}, {None})


class RecordedWithoutDetail(unittest.TestCase):
    """The same run without -v: findings are the same, only the list of successes is missing."""

    def test_the_terse_report_gives_the_same_findings_and_counts(self):
        verbose = parse(load("recorded/offline-fixtures.json"), offline=True)
        terse = parse(load("recorded/offline-fixtures-terse.json"), offline=True)
        self.assertEqual(terse.findings, verbose.findings)
        self.assertEqual((terse.found, terse.verified, len(terse.skipped)),
                         (verbose.found, verbose.verified, len(verbose.skipped)))


class RecordedNetworkErrors(unittest.TestCase):
    """Real output where every request failed before an HTTP status arrived."""

    def setUp(self):
        self.result = parse(load("recorded/sandbox-network-errors.json"))

    def test_a_network_error_is_reported_as_not_verified_and_is_not_a_failure(self):
        self.assertEqual(classes(self.result), ["network-error"] * 3)
        self.assertEqual({f.severity for f in self.result.findings}, {"report"})
        self.assertEqual(check_links.exit_code(self.result), 0)

    def test_a_redirect_seen_before_the_error_is_kept(self):
        (finding,) = [f for f in self.result.findings if f.target == "http://github.com/lycheeverse/lychee"]
        self.assertEqual(finding.redirect_to, "https://github.com/lycheeverse/lychee")

    def test_an_excluded_link_is_skipped_not_passed(self):
        self.assertEqual([s.target for s in self.result.skipped], ["https://example.org/"])
        self.assertEqual(self.result.verified, 0)

    def test_the_limitation_says_the_link_was_not_verified(self):
        fields = check_links.finding_dict(self.result.findings[0], STAMP)
        self.assertIn("not verified", fields["limitations"].lower())


class SynthesizedStatuses(unittest.TestCase):
    """Statuses that could not be recorded. These test the adapter's rules, not Lychee's wording."""

    def setUp(self):
        self.report = load("synthesized/http-statuses.json")
        self.result = parse(self.report)
        self.by_url = {f.target.rsplit("/", 1)[1]: f for f in self.result.findings}

    def check(self, name, classification, severity="report"):
        finding = self.by_url[name]
        self.assertEqual((finding.classification, finding.severity), (classification, severity))
        return finding

    def test_404_and_410_are_reported_for_confirmation(self):
        self.check("missing", "not-found")
        self.check("gone", "not-found")

    def test_401_and_403_are_restricted_and_unverified(self):
        self.check("private", "restricted")
        self.check("forbidden", "restricted")

    def test_429_is_rate_limited(self):
        self.check("busy", "rate-limited")

    def test_server_errors_are_temporarily_unavailable(self):
        self.check("broken", "unavailable")
        self.check("maintenance", "unavailable")

    def test_any_other_http_status_is_reported_not_passed(self):
        self.check("teapot", "http-error")

    def test_the_status_code_decides_when_the_text_disagrees(self):
        self.check("code-beats-text", "not-found")

    def test_a_status_nobody_recognises_is_reported_not_passed(self):
        self.check("new-kind-of-status", "unclassified")

    def test_an_unreadable_local_target_fails_because_the_repository_owns_it(self):
        finding = self.by_url["odd.md"]
        self.assertEqual((finding.classification, finding.severity), ("broken-internal-target", "fail"))

    def test_a_timeout_is_unverified(self):
        self.check("slow", "timeout")

    def test_a_cached_answer_is_marked_as_cached(self):
        self.assertTrue(self.by_url["cached-missing"].from_cache)
        self.assertFalse(self.by_url["missing"].from_cache)
        self.assertEqual(self.result.cached, 1)

    def test_a_permanent_redirect_says_to_update_the_link(self):
        finding = self.check("old", "redirect")
        self.assertEqual(finding.redirect_to, "https://example.com/new")
        self.assertIn("update the link", check_links.finding_dict(finding, STAMP)["suggested_action"].lower())

    def test_a_temporary_redirect_says_to_confirm_first(self):
        finding = self.check("campaign", "redirect-temporary")
        self.assertIn("temporary", check_links.finding_dict(finding, STAMP)["suggested_action"].lower())

    def test_reports_alone_do_not_fail_the_run(self):
        report = copy.deepcopy(self.report)
        report["error_map"]["docs/page.md"] = [
            e for e in report["error_map"]["docs/page.md"] if not e["url"].startswith("file:")]
        report["errors"] -= 1
        result = parse(report)
        self.assertFalse([f for f in result.findings if f.severity == "fail"])
        self.assertEqual(check_links.exit_code(result), 0)

    def test_every_synthesized_file_says_so_and_no_recorded_file_does(self):
        synthesized = sorted((SAMPLES / "synthesized").glob("*.json"))
        recorded = sorted((SAMPLES / "recorded").glob("*.json"))
        self.assertTrue(synthesized and recorded)
        for path in synthesized:
            self.assertTrue(json.loads(path.read_text())["_provenance"].startswith("SYNTHESIZED"), path.name)
        for path in recorded:
            self.assertNotIn("_provenance", json.loads(path.read_text()), path.name)


class ReportShape(unittest.TestCase):
    FIELDS = {"source", "line", "column", "target", "status", "code", "checked_at", "classification",
              "severity", "from_cache", "suggested_action", "limitations", "redirect_to", "line_changed"}

    def setUp(self):
        self.result = parse(load("synthesized/http-statuses.json"))

    def test_each_finding_carries_the_fields_brief_nine_asks_for(self):
        for finding in self.result.findings:
            fields = check_links.finding_dict(finding, STAMP)
            self.assertEqual(set(fields), self.FIELDS)
            self.assertEqual(fields["checked_at"], STAMP)
            self.assertTrue(fields["suggested_action"] and fields["limitations"])

    def test_every_class_the_adapter_can_produce_has_an_action_and_a_limitation(self):
        for name, (severity, action, limitation) in check_links.CLASSES.items():
            self.assertIn(severity, ("fail", "report"), name)
            self.assertTrue(action.strip() and limitation.strip(), name)

    def test_text_output_names_every_finding_and_explains_each_class_once(self):
        text = check_links.render(self.result)
        self.assertEqual(text.count("REPORT"), len(self.result.findings) - 1)
        self.assertEqual(text.count("FAIL"), 1)
        self.assertEqual(text.count("Notes:"), 1)
        self.assertEqual(text.count("  not-found:"), 1)

    def test_text_output_states_what_was_not_checked_and_when(self):
        offline = parse(load("recorded/offline-fixtures.json"), offline=True)
        text = check_links.render(offline)
        self.assertIn("3 skipped, not checked (https 1, mailto 1, tel 1)", text)
        self.assertIn("offline: yes", text)
        self.assertIn(STAMP, text)

    def test_json_output_round_trips(self):
        document = json.loads(check_links.render_json(self.result))
        self.assertEqual(document["checked_at"], STAMP)
        self.assertEqual(len(document["findings"]), len(self.result.findings))
        self.assertEqual(set(document["findings"][0]), self.FIELDS)
        self.assertIn("skipped", document)
        self.assertIn("summary", document)


class ADisagreementIsAnError(unittest.TestCase):
    """If Lychee's summary and its detail disagree, the report format has changed. That must not pass."""

    def test_more_errors_counted_than_listed(self):
        report = load("recorded/offline-fixtures.json")
        report["errors"] += 1
        with self.assertRaisesRegex(ToolError, "errors"):
            parse(report)

    def test_more_exclusions_counted_than_listed(self):
        report = load("recorded/offline-fixtures.json")
        report["excludes"] += 1
        with self.assertRaisesRegex(ToolError, "excludes"):
            parse(report)

    def test_a_missing_key_is_named(self):
        report = load("recorded/offline-fixtures.json")
        del report["error_map"]
        with self.assertRaisesRegex(ToolError, "error_map"):
            parse(report)


def fake_lychee(directory, dump="", dump_rc=0, report="", rc=0, stderr=""):
    """A stand-in for the lychee program, to test what the runner does with each kind of answer."""
    path = Path(directory) / "lychee"
    path.write_text(textwrap.dedent('''\
        #!%s
        import json, os, sys
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "argv.log"), "a") as log:
            log.write(json.dumps(sys.argv[1:]) + "\\n")
        if "--dump-inputs" in sys.argv:
            sys.stdout.write(%r)
            sys.exit(%d)
        sys.stdout.write(%r)
        sys.stderr.write(%r)
        sys.exit(%d)
        ''') % (sys.executable, dump, dump_rc, report, stderr, rc))
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


CLEAN = json.dumps({"total": 2, "unique": 2, "successful": 2, "unknown": 0, "unsupported": 0, "timeouts": 0,
                    "redirects": 0, "remaps": 0, "excludes": 0, "errors": 0, "cached": 0, "success_map": {},
                    "error_map": {}, "timeout_map": {}, "suggestion_map": {}, "redirect_map": {},
                    "excluded_map": {}, "duration": 1, "detailed_stats": False})


class RunnerWithAStandIn(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for name in ("a.md", "b.md"):
            Path(self.dir, name).write_text("# T\n")
        self.config = Path(self.dir, "lychee.toml")
        self.config.write_text("")

    def run_check(self, files=("a.md", "b.md"), **fake):
        exe = fake_lychee(self.dir, **fake)
        return check_links.check(list(files), self.dir, config=self.config, exe=exe)

    def test_a_clean_run_passes_and_counts_the_files(self):
        result = self.run_check(dump="a.md\nb.md\n", report=CLEAN)
        self.assertEqual((result.checked_files, result.excluded_files), (2, ()))
        self.assertEqual(check_links.exit_code(result), 0)

    def test_an_offline_run_turns_the_cache_off_so_it_writes_no_file_into_the_repository(self):
        self.run_check(dump="a.md\nb.md\n", report=CLEAN)
        online = Path(self.dir, "argv.log").read_text().splitlines()[-1]
        Path(self.dir, "argv.log").unlink()
        exe = fake_lychee(self.dir, dump="a.md\nb.md\n", report=CLEAN)
        check_links.check(["a.md", "b.md"], self.dir, config=self.config, exe=exe, offline=True)
        offline = Path(self.dir, "argv.log").read_text().splitlines()[-1]
        self.assertNotIn("--cache=false", json.loads(online))
        self.assertIn("--offline", json.loads(offline))
        self.assertIn("--cache=false", json.loads(offline))

    def test_a_file_the_configuration_excludes_is_named_not_silently_dropped(self):
        result = self.run_check(dump="a.md\n", report=CLEAN)
        self.assertEqual((result.checked_files, result.excluded_files), (1, ("b.md",)))
        self.assertIn("1 file(s) excluded by the repository's lychee configuration: b.md", check_links.render(result))

    def test_a_long_list_of_excluded_files_is_cut_in_the_text_and_complete_in_the_json(self):
        names = ["f%d.md" % n for n in range(8)]
        for name in names:
            Path(self.dir, name).write_text("# T\n")
        result = self.run_check(files=names, dump="", report="")
        self.assertIn("f0.md, f1.md, f2.md, f3.md, f4.md and 3 more", check_links.render(result))
        self.assertEqual(json.loads(check_links.render_json(result))["excluded_files"], names)

    def test_when_everything_is_excluded_lychee_is_not_run_and_the_output_says_so(self):
        result = self.run_check(dump="", report="not json", rc=9)
        self.assertEqual((result.checked_files, result.excluded_files), (0, ("a.md", "b.md")))
        self.assertIn("0 file(s) checked", check_links.render(result))

    def test_exit_status_other_than_0_or_2_is_a_tool_error_with_the_message(self):
        with self.assertRaisesRegex(ToolError, "exited 3.*bad config"):
            self.run_check(dump="a.md\nb.md\n", rc=3, stderr="bad config")

    def test_a_failed_input_listing_is_a_tool_error(self):
        with self.assertRaisesRegex(ToolError, "exited 1"):
            self.run_check(dump_rc=1)

    def test_exit_2_with_no_readable_failure_is_a_tool_error_not_a_pass(self):
        with self.assertRaisesRegex(ToolError, "no failure"):
            self.run_check(dump="a.md\nb.md\n", report=CLEAN, rc=2)

    def test_output_that_is_not_json_is_a_tool_error(self):
        with self.assertRaisesRegex(ToolError, "JSON"):
            self.run_check(dump="a.md\nb.md\n", report="<html>")

    def test_a_named_file_that_does_not_exist_is_a_tool_error_before_anything_runs(self):
        with self.assertRaisesRegex(ToolError, "not a file: nope.md"):
            self.run_check(files=("a.md", "nope.md"), dump="a.md\n", report=CLEAN)

    def test_no_files_gives_an_empty_result_and_says_so(self):
        result = check_links.check([], self.dir, config=self.config, exe="/nonexistent")
        self.assertEqual(result.checked_files, 0)
        self.assertIn("0 file(s) checked", check_links.render(result))

    def test_a_missing_lychee_is_reported_with_how_to_install_it(self):
        with mock.patch("quality.tools.path_tool", return_value=None):
            with self.assertRaisesRegex(ToolMissing, "lychee is not installed"):
                check_links.check(["a.md"], self.dir, config=self.config)


class RepositoryConfiguration(unittest.TestCase):
    @staticmethod
    def settings(path):
        return [line.strip() for line in Path(path).read_text().splitlines()
                if line.strip() and not line.strip().startswith("#")]

    def test_the_repository_copy_keeps_every_shared_setting(self):
        own = self.settings(ROOT / "lychee.toml")
        for line in self.settings(SHARED):
            self.assertIn(line, own)

    def test_fixtures_are_excluded_by_the_repository_configuration_only(self):
        self.assertTrue([l for l in self.settings(ROOT / "lychee.toml") if l.startswith("exclude_path")])
        self.assertFalse([l for l in self.settings(SHARED) if l.startswith("exclude_path")])

    def test_anchors_are_checked_requests_are_bounded_and_answers_are_cached(self):
        shared = "\n".join(self.settings(SHARED))
        for needle in ('include_fragments = "anchor-only"', "max_concurrency = 8", "timeout = 20",
                       "max_retries = 1", "cache = true", 'cache_exclude_status = "429, 500.."'):
            self.assertIn(needle, shared)

    def test_the_cache_file_is_not_committed(self):
        self.assertIn(".lycheecache", (ROOT / ".gitignore").read_text().split())


def fixture_digest():
    digest = hashlib.sha256()
    for path in sorted((ROOT / MARKDOWN).glob("*")):
        if path.is_file():
            digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()


class OfflineWithLychee(unittest.TestCase):
    """Real Lychee, no network. These are the facts the shared configuration relies on."""

    @classmethod
    def setUpClass(cls):
        cls.exe = path_tool("lychee", LYCHEE_HINT)

    def run_check(self, names, config=SHARED, **options):
        files = [MARKDOWN + name for name in names]
        return check_links.check(files, ROOT, config=config, offline=True, **options)

    def test_every_fixture_gets_the_expected_classes(self):
        before = fixture_digest()
        result = self.run_check(["links-valid.md", "missing-target.md", "missing-anchor.md", "invalid-url.md",
                                 "external-only.md", "no-links.md", "code-spans.md"])
        self.assertEqual(classes(result, "links-valid.md"), [])
        self.assertEqual(classes(result, "missing-target.md"), ["broken-internal-target"] * 2)
        self.assertEqual(classes(result, "missing-anchor.md"), ["broken-internal-anchor"] * 2)
        self.assertEqual(classes(result, "invalid-url.md"), ["invalid-url"])
        self.assertEqual(classes(result, "external-only.md"), [])
        self.assertEqual(classes(result, "no-links.md"), [])
        self.assertEqual(classes(result, "code-spans.md"), [])
        self.assertEqual(check_links.skipped_by_scheme(result), {"https": 1, "mailto": 1, "tel": 1})
        self.assertEqual(check_links.exit_code(result), 1)
        self.assertEqual(fixture_digest(), before, "the check must not change any file")

    def test_a_file_that_is_all_valid_passes_and_a_file_with_no_links_passes_with_zero_found(self):
        valid = self.run_check(["links-valid.md"])
        self.assertEqual((valid.found, valid.verified, valid.checked_files), (6, 6, 1))
        self.assertEqual(check_links.exit_code(valid), 0)
        empty = self.run_check(["no-links.md"])
        self.assertEqual((empty.found, empty.checked_files), (0, 1))
        self.assertEqual(check_links.exit_code(empty), 0)

    def test_offline_mode_skips_web_links_instead_of_requesting_them(self):
        result = self.run_check(["external-only.md"])
        self.assertEqual((result.found, result.verified, len(result.skipped)), (3, 0, 3))
        self.assertIn("3 skipped, not checked", check_links.render(result))

    def test_the_repository_configuration_excludes_fixtures_and_the_result_says_so(self):
        result = check_links.check([MARKDOWN + "missing-target.md"], ROOT, config=ROOT / "lychee.toml",
                                   offline=True)
        self.assertEqual((result.checked_files, result.excluded_files), (0, (MARKDOWN + "missing-target.md",)))
        self.assertEqual(result.findings, [])

    def test_fact_without_include_fragments_a_missing_anchor_passes_silently(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory, "lychee.toml")
            config.write_text('include_fragments = "none"\n')
            result = self.run_check(["missing-anchor.md"], config=config)
        self.assertEqual(classes(result), [], "this is why the shared configuration sets include_fragments")
        self.assertEqual(classes(self.run_check(["missing-anchor.md"])), ["broken-internal-anchor"] * 2)

    def test_an_offline_run_leaves_no_cache_file_behind(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "page.md").write_text("# Page\n\n[home](#page)\n")
            result = check_links.check(["page.md"], directory, config=SHARED, offline=True)
            self.assertEqual(result.verified, 1)
            self.assertEqual(sorted(os.listdir(directory)), ["page.md"])

    def test_a_file_name_that_looks_like_an_option_is_still_a_file(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "-odd.md").write_text("# Odd\n\n[gone](missing.md)\n")
            result = check_links.check(["-odd.md"], directory, config=SHARED, offline=True)
        self.assertEqual(classes(result), ["broken-internal-target"])


class Routes(BaseHTTPRequestHandler):
    """A tiny web server for the integration test. Each path answers with one status."""

    STATUS = {"/ok": 200, "/missing": 404, "/gone": 410, "/private": 401, "/forbidden": 403,
              "/busy": 429, "/broken": 500, "/maintenance": 503}

    def do_GET(self):
        if self.path == "/redirect-permanent":
            self.send_response(301)
            self.send_header("Location", "/ok")
        elif self.path == "/redirect-temporary":
            self.send_response(302)
            self.send_header("Location", "/ok")
        elif self.path == "/slow":
            time.sleep(6)
            self.send_response(200)
        else:
            self.send_response(self.STATUS.get(self.path, 404))
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


class LocalServer(unittest.TestCase):
    """Real Lychee against real HTTP statuses, served from this machine."""

    EXPECTED = {
        "ok": None, "missing": "not-found", "gone": "not-found", "private": "restricted",
        "forbidden": "restricted", "busy": "rate-limited", "broken": "unavailable",
        "maintenance": "unavailable", "redirect-permanent": "redirect", "redirect-temporary": "redirect-temporary",
        "slow": "timeout",
    }

    @classmethod
    def setUpClass(cls):
        cls.exe = path_tool("lychee", LYCHEE_HINT)
        try:
            cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Routes)
        except OSError as error:
            message = "needs local port binding, which this machine does not allow: %s" % error
            if os.environ.get("QUALITY_REQUIRE_TOOLS") == "1":
                raise AssertionError(message)
            raise unittest.SkipTest(message)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        server = getattr(cls, "server", None)
        if server:
            server.shutdown()
            server.server_close()

    def test_each_status_is_classified(self):
        with tempfile.TemporaryDirectory() as directory:
            links = " ".join("[%s](http://127.0.0.1:%d/%s)" % (name, self.port, name) for name in self.EXPECTED)
            Path(directory, "page.md").write_text("# Page\n\n%s\n" % links.replace(" [", "\n\n["))
            result = check_links.check(["page.md"], directory, config=SHARED, offline=False,
                                       extra_args=["--cache=false", "--max-retries", "0", "--timeout", "2"])
        found = {f.target.rsplit("/", 1)[1]: f.classification for f in result.findings}
        expected = {name: kind for name, kind in self.EXPECTED.items() if kind}
        self.assertEqual(found, expected)
        self.assertEqual(check_links.exit_code(result), 0, "none of these is a failure of the repository")
        self.assertEqual(result.skipped, [])


if __name__ == "__main__":
    unittest.main()
