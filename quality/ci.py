# SPDX-FileCopyrightText: 2026 CivicActions
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The steps that .github/workflows/docs-quality.yml runs: prepare, plan and run.

    python3 baseline/quality/ci.py prepare   # validate inputs; check the configuration revision
    python3 baseline/quality/ci.py plan      # choose base and head, write plan.json, decide installs
    python3 baseline/quality/ci.py run       # run the checks, write report.json and the job summary

Every input and event field arrives through an environment variable set by the workflow, never
through the command line or the shell (quality/docs/phase-3-design.md, section 8):

    QUALITY_PROFILE, QUALITY_LOCALE, QUALITY_CHECKS, QUALITY_PATHS, QUALITY_EXTERNAL_LINKS,
    QUALITY_REPORT_NAME, QUALITY_TIMEOUT_MINUTES     the workflow inputs
    QUALITY_WORKFLOW_SHA, QUALITY_WORKFLOW_REPOSITORY job.workflow_sha and job.workflow_repository
    QUALITY_PR_HEAD_SHA                               github.event.pull_request.head.sha
    GITHUB_EVENT_NAME, GITHUB_REPOSITORY, GITHUB_OUTPUT, GITHUB_STEP_SUMMARY, RUNNER_TEMP

Output from the checks contains text from the repository (file names, words, link targets), so
workflow commands are paused around it with ::stop-commands:: and a fresh random token. Step
outputs are written to GITHUB_OUTPUT and only ever take values from a fixed character set.

Exit codes: 0, 1 and 2 as in quality/run.py. prepare and plan exit 0 or 2.
"""
import argparse
import contextlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from collections import namedtuple

if __package__ in (None, ""):  # started as "python3 quality/ci.py"
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from quality import check_spelling, detect_changes, impact, report, run, tools  # noqa: E402

REPORT_NAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
OUTPUT_VALUE = re.compile(r"^[A-Za-z0-9._-]*$")
TIMEOUT_RANGE = (1, 60)

Inputs = namedtuple("Inputs", "profile locale checks checks_text paths external_links report_name timeout_minutes")


class InputError(Exception):
    """One or more workflow inputs are not acceptable. The message names each one."""


def read_inputs(env):
    """The workflow inputs, validated. Raises InputError listing every problem."""
    problems = []
    profile = env.get("QUALITY_PROFILE", "")
    checks_text = env.get("QUALITY_CHECKS", "")
    checks = ()
    try:
        checks = impact.selected_checks(profile, checks_text)
    except ValueError as error:
        problems.append(("profile" if profile not in impact.PROFILES else "checks", str(error)))
    locale = env.get("QUALITY_LOCALE", "")
    if locale and locale not in check_spelling.LOCALES:
        problems.append(("locale", "%r is not supported; use one of %s, or leave it empty"
                         % (locale, ", ".join(check_spelling.LOCALES))))
    paths = env.get("QUALITY_PATHS", "")
    try:
        detect_changes.PathFilter(paths)
    except ValueError as error:
        problems.append(("paths", str(error)))
    external = env.get("QUALITY_EXTERNAL_LINKS", "")
    if external not in ("true", "false"):
        problems.append(("external-links", "%r is not true or false" % external))
    name = env.get("QUALITY_REPORT_NAME", "")
    if not REPORT_NAME.match(name):
        problems.append(("report-name", "%r must be 1 to 64 of A-Z a-z 0-9 . _ -" % name))
    timeout_text = env.get("QUALITY_TIMEOUT_MINUTES", "")
    timeout = int(timeout_text) if timeout_text.isdigit() else None
    if timeout is None or not TIMEOUT_RANGE[0] <= timeout <= TIMEOUT_RANGE[1]:
        problems.append(("timeout-minutes", "%r must be a whole number from %d to %d" % ((timeout_text,) + TIMEOUT_RANGE)))
    if problems:
        raise InputError("; ".join("input %s: %s" % pair for pair in problems))
    return Inputs(profile, locale, checks, checks_text, paths, external == "true", name, timeout)


def git_head(path, ref="HEAD"):
    done = subprocess.run(["git", "rev-parse", "--verify", "--quiet", ref], cwd=str(path), capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def choose_range(event, pr_head, cwd):
    """(base, head, reason). base is None for a full run, and reason then says why.

    For pull_request the checkout is GitHub's merge commit. Its first parent is the base branch
    tip it merged onto and its second parent must be the pull request head; then the diff from
    the first parent is what the merge changes. Anything else checks every file in scope.
    """
    head = git_head(cwd)
    if event != "pull_request":
        return None, head, "%s event: every Markdown file in scope is checked" % (event or "unknown")
    first, second = git_head(cwd, "HEAD^1"), git_head(cwd, "HEAD^2")
    if not (first and second):
        return None, head, ("the pull request checkout is not a merge commit with two parents, so every Markdown "
                            "file in scope is checked")
    if second != pr_head:
        return None, head, ("the merge commit's second parent %s is not the pull request head %s, so every Markdown "
                            "file in scope is checked" % (second[:12], (pr_head or "(none)")[:12]))
    return first, head, None


@contextlib.contextmanager
def commands_paused(stream=None):
    """Stop GitHub from reading workflow commands in what is printed inside, when running in GitHub Actions."""
    stream = stream or sys.stdout
    if os.environ.get("GITHUB_ACTIONS") != "true":
        yield
        return
    token = secrets.token_hex(16)
    stream.write("::stop-commands::%s\n" % token)
    stream.flush()
    try:
        yield
    finally:
        sys.stderr.flush()
        stream.write("::%s::\n" % token)
        stream.flush()


def set_outputs(values, env):
    for name, value in values.items():
        if not OUTPUT_VALUE.match(str(value)):
            raise ValueError("output %s has a value outside the allowed characters" % name)
    path = env.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for name, value in values.items():
            handle.write("%s=%s\n" % (name, value))


def _out_dir(env):
    path = env.get("QUALITY_OUT") or os.path.join(env.get("RUNNER_TEMP") or tempfile.gettempdir(), "docs-quality")
    os.makedirs(path, exist_ok=True)
    return path


def _summarize_error(env, message):
    print("ERROR: %s" % message, file=sys.stderr)
    path = env.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("## Documentation quality: could not run\n\n- %s\n\n" % report.plain(message))


def prepare(env, cwd):
    with commands_paused():
        try:
            inputs = read_inputs(env)
        except InputError as error:
            _summarize_error(env, str(error))
            return 2
        expected = env.get("QUALITY_WORKFLOW_SHA", "")
        actual = git_head(str(tools.ROOT))
        if not expected:
            _summarize_error(env, "job.workflow_sha is empty; this workflow needs GitHub.com, where it is set")
            return 2
        if actual != expected:
            _summarize_error(env, "the configuration checkout is at %s but job.workflow_sha is %s" % (actual, expected))
            return 2
        print("configuration revision %s matches job.workflow_sha" % actual)
        print("inputs: profile %s; checks %s; locale %s; external links %s; paths %s" % (
            inputs.profile, ", ".join(inputs.checks), inputs.locale or "(from the repository)",
            "yes" if inputs.external_links else "no", ", ".join(detect_changes.PathFilter(inputs.paths).patterns) or "(all)"))
    _out_dir(env)
    set_outputs({"report-name": inputs.report_name}, env)
    return 0


def plan(env, cwd):
    out = _out_dir(env)
    nothing = {"scope": "none", "needs-node": "false", "needs-lychee": "false", "links-online": "false"}
    with commands_paused():
        try:
            inputs = read_inputs(env)
            base, head, reason = choose_range(env.get("GITHUB_EVENT_NAME", ""), env.get("QUALITY_PR_HEAD_SHA", ""), cwd)
            if head is None:
                raise detect_changes.DetectionError("the repository to check has no commit checked out")
            self_check = env.get("GITHUB_REPOSITORY", "").lower() == env.get("QUALITY_WORKFLOW_REPOSITORY", "").lower()
            built = detect_changes.build_plan(cwd, head=head, base=base, profile=inputs.profile, checks=inputs.checks_text,
                                              paths=inputs.paths, fallback=True, self_check=self_check,
                                              full_reason=reason)
        except (InputError, ValueError, detect_changes.DetectionError) as error:
            _summarize_error(env, str(error))
            set_outputs(nothing, env)
            return 2
        with open(os.path.join(out, "plan.json"), "w", encoding="utf-8") as handle:
            json.dump(built, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        print(detect_changes.describe(built))
    checks = {c["id"]: c for c in built["checks"]}
    links = checks.get("links", {})
    set_outputs({
        "scope": built["scope"],
        "needs-node": str(any(checks.get(n, {}).get("files") for n in ("spelling", "markdown"))).lower(),
        "needs-lychee": str(bool(links.get("files") or links.get("localOnlyFiles"))).lower(),
        "links-online": str(bool(links.get("files")) and inputs.external_links).lower(),
    }, env)
    return 0


def run_step(env, cwd):
    out = _out_dir(env)
    plan_path, report_path, summary_path = (os.path.join(out, n) for n in ("plan.json", "report.json", "summary.md"))
    code = 2
    with commands_paused():
        try:
            inputs = read_inputs(env)
        except InputError as error:
            _summarize_error(env, str(error))
            inputs = None
        if inputs and not os.path.exists(plan_path):
            _summarize_error(env, "there is no plan at %s; the plan step did not finish" % plan_path)
        elif inputs:
            argv = ["--profile", inputs.profile, "--plan", plan_path, "--report", report_path, "--summary", summary_path]
            argv += ["--locale", inputs.locale] if inputs.locale else []
            argv += [] if inputs.external_links else ["--offline"]
            os.environ["QUALITY_REQUIRE_TOOLS"] = "1"
            code = run.main(argv, cwd=cwd)
    result = "error"
    try:
        with open(report_path, encoding="utf-8") as handle:
            document = json.load(handle)
        result, code = document["result"], document["exitCode"]
    except (OSError, ValueError, KeyError):
        code = 2
    if os.path.exists(summary_path) and env.get("GITHUB_STEP_SUMMARY"):
        with open(summary_path, encoding="utf-8") as source, open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as target:
            target.write(source.read())
    set_outputs({"result": result, "exit-code": str(code)}, env)
    return code


STEPS = {"prepare": prepare, "plan": plan, "run": run_step}


def main(argv=None, cwd=None):
    parser = argparse.ArgumentParser(prog="python3 quality/ci.py", description=__doc__.split("\n")[0])
    parser.add_argument("step", choices=sorted(STEPS))
    args = parser.parse_args(argv)
    return STEPS[args.step](dict(os.environ), str(cwd or os.getcwd()))


if __name__ == "__main__":
    sys.exit(main())
