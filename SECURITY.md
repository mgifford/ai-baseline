# Security policy

## What this policy covers

AI Baseline is a set of documents for people who work with AI coding agents, plus optional scripts and pinned tools that check documentation. Report a problem here if it could cause harm when someone follows or runs what this repository provides. Examples:

- Wording that could lead an agent to reveal a secret, run an unsafe command, skip a review or hide an action.
- A script or workflow in this repository that runs untrusted text as a command, writes outside its working directory, or exposes a credential.
- A pinned dependency in `package-lock.json` with a published vulnerability that affects how this repository uses it.

Problems in a third-party tool itself belong with that tool's maintainers. Spelling, link and wording errors are ordinary issues, not security reports.

## Supported versions

Only the latest release and the default branch receive fixes. Older releases are not patched.

## How to report

Use GitHub's private vulnerability reporting for this repository: open the Security tab, then choose "Report a vulnerability". The report stays private to you and the maintainers.

If that option is not offered, open a public issue that says only that you need a private way to report a security concern. Do not put details in the issue. A maintainer will reply with a private channel.

In the report, include:

- The file or script affected and the version or commit.
- What you observed and what you expected.
- Steps to reproduce, if there are any.

Never include secrets, tokens, client data or unpublished work in a report. If you have found one in this repository, say where, and do not paste its value.

## What to expect

The maintainers have no fixed response time. They will acknowledge a private report, say whether they treat it as a security issue, and credit you in the release notes if you wish.

## Dependencies

Node tools are pinned to exact versions in `package.json` and locked in `package-lock.json`. Scripts that run them use only the Python standard library. Nothing in this repository needs a secret to run.
