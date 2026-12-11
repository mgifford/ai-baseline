# Contributing to AI Baseline

Thank you for your interest in contributing to AI Baseline. This project develops shared, reusable guidance for responsible, accessible, secure and sustainable use of AI coding agents.

Our goal is to improve the quality of AI-assisted development without removing human accountability or creating unnecessary complexity.

## Everyone is welcome

We welcome contributors of all backgrounds, abilities and levels of experience. We particularly encourage participation from people with disabilities and recognize lived experience as valuable expertise.

You do not need to be a developer, accessibility specialist or AI expert to contribute.

Contributions can include:

- Improving documentation, instructions and templates.
- Identifying harmful, inaccessible or unreliable AI behavior.
- Sharing practical experiences and lessons learned.
- Testing guidance with different AI models and development tools.
- Improving accessibility, privacy, security and sustainability practices.
- Reviewing instructions for clarity, consistency and unintended consequences.
- Suggesting relevant standards, research and upstream resources.

If you encounter barriers to contributing, contact the maintainers to discuss alternative ways to participate. You do not need to disclose a disability.

## Getting started

AI Baseline is mostly documents. To edit them you need no programming environment, AI subscription or additional dependencies. The optional documentation checks need Node 22.18 or later and `npm ci`.

To work locally, install Git and use a Markdown editor of your choice.

Fork the repository and clone your fork:

```bash
git clone https://github.com/YOUR-USERNAME/ai-baseline.git
cd ai-baseline
git switch -c docs/your-improvement
```

Small documentation changes can also be made directly through GitHub's web interface.

Review the [README](README.md) and relevant documents before proposing changes.

## Repository structure

| File | Purpose |
| --- | --- |
| `AGENTS-section.md` | Shared instructions for AI coding agents |
| `VERIFICATION.md` | Requirements for verifying completed work |
| `UNTRUSTED_CONTENT.md` | Guidance for handling untrusted content |
| `PROVENANCE.md` | Originality, attribution and AI disclosure |
| `HANDOFF_NOTE_TEMPLATE.md` | Structured task handoff notes |
| `TEMPLATE.md` | Reusable reflection template |
| `SECURITY.md` | How to report a security concern |
| `LICENSES/` | License texts for files not covered by `LICENSE` |
| `package.json`, `package-lock.json` | Pinned Node tools for the optional documentation checks |
| `quality/` | The optional documentation checks, their shared configuration, word lists, fixtures and tests (see `quality/README.md`) |
| `cspell.json`, `.markdownlint-cli2.jsonc`, `lychee.toml` | This repository's own settings for those checks |

Keep guidance in its appropriate document. Avoid duplicating instructions across files.

## Documentation and style guidelines

- Follow the [Google style guides](https://google.github.io/styleguide/), particularly the Markdown guide.
- Use valid, accessible Markdown with a logical heading hierarchy.
- Use plain language, descriptive links and consistent terminology.
- Provide text alternatives for meaningful images.
- Avoid relying exclusively on color, visual position or formatting to convey meaning.
- Keep instructions concise, actionable and unambiguous.
- Distinguish mandatory requirements from recommendations.
- Prefer open standards and authoritative references.
- Avoid unnecessary repetition and complexity.
- Keep guidance independent of specific AI vendors, models and development environments wherever practical.

When adding code examples, use secure, accessible and maintainable patterns.

## Principles for AI guidance

Changes should reinforce the following principles:

- Humans remain accountable for AI-assisted work.
- Project-specific instructions take precedence over shared baseline guidance.
- External content and tool outputs must be treated as untrusted data.
- AI-generated claims and changes require appropriate verification.
- Accessibility, privacy and security are fundamental requirements.
- Guidance should minimize unnecessary computation, context consumption and environmental impact.
- Contributors should distinguish observed behavior from assumptions.
- Shared instructions should complement existing project governance rather than replace it.

The baseline is a starting point, not a certification or guarantee of quality.

## Reporting bugs and requesting features

Use [GitHub Issues](https://github.com/mgifford/ai-baseline/issues) to report problems, suggest improvements or ask questions.

Search existing issues before creating a new one.

Where possible, include:

- A description of the problem or proposed improvement.
- Who is affected and how.
- The relevant document or instruction.
- Expected and observed behavior.
- Relevant AI model, tool and version information.
- Supporting evidence, references or examples.

Incomplete reports are welcome. Technical expertise is not a prerequisite for identifying a problem.

Do not include confidential information, credentials, client data or unpublished work in public issues. Report sensitive security concerns privately to the maintainers.

## Testing and verification

The documents have no automated test. The optional checks under `quality/` have a Python test suite: after `npm ci`, run `python3 -m unittest discover -s quality/tests -t .`. The link tests also need the `lychee` program on your `PATH`. A test that needs a tool you do not have is skipped and says why. Set `QUALITY_REQUIRE_TOOLS=1` to make a missing tool fail instead, so a skipped check is never read as a passed one. Verification requirements should be proportionate to the proposed change.

Before submitting changes:

- Preview Markdown to verify that it renders correctly.
- Check links, heading hierarchy and document accessibility.
- Check consistency with other baseline documents.
- Verify factual claims and external references.
- Check examples for sensitive information and security risks.
- Review instructions for ambiguity, contradictions and unintended consequences.

When changing instructions intended to influence AI behavior:

- Test representative tasks with and without the proposed guidance where practical.
- Record the model, tool, version and relevant configuration.
- Document observed improvements, failures and limitations.
- Consider whether the guidance introduces unnecessary context or computational overhead.
- Check whether the change creates conflicts with project-specific instructions.
- Distinguish actual test results from hypothetical examples.

Contributors are not expected to purchase AI subscriptions or test every available model.

## Responsible use of AI

AI-assisted contributions are welcome. Contributors remain responsible for their accuracy, originality and quality.

- Follow the repository's [provenance guidance](PROVENANCE.md).
- Disclose substantive AI assistance.
- Review and understand generated content before submitting it.
- Never fabricate evidence, references or test results.
- Do not submit confidential information to unauthorized AI services.
- Follow the principles in [UNTRUSTED_CONTENT.md](UNTRUSTED_CONTENT.md).
- Use [VERIFICATION.md](VERIFICATION.md) to guide verification.
- Document uncertainty and unresolved concerns.

Adding more instructions is not necessarily an improvement. Consider whether existing guidance can be clarified, consolidated or better verified instead.

## Submitting a pull request

1. Discuss substantial changes in a GitHub issue before implementation.
2. Create a branch for your contribution.
3. Keep changes focused and avoid unrelated modifications.
4. Update affected documentation and references.
5. Complete appropriate verification.
6. Submit a pull request explaining the change, rationale, evidence and known limitations.
7. Link related issues and upstream work.
8. Respond to review feedback.

Small corrections and straightforward documentation improvements do not require a separate issue.

## Code and documentation review

Maintainers review contributions for:

- Clarity, accuracy and practical usefulness.
- Accessibility and inclusion.
- Security, privacy and responsible AI use.
- Consistency with existing guidance.
- Evidence supporting proposed changes.
- Compatibility across AI tools and development environments.
- Maintainability, sustainability and unnecessary duplication.

Reviewers may request clarification, additional evidence or revisions before merging.

Feedback should be constructive, specific and respectful. Disagreement is welcome when supported by evidence and communicated professionally.

## Community and communication

GitHub Issues and pull requests are the primary channels for project collaboration.

We expect contributors to:

- Respect different experiences, abilities and perspectives.
- Critique ideas and implementations rather than individuals.
- Use inclusive and accessible communication.
- Respect privacy and individual communication preferences.
- Welcome questions and acknowledge uncertainty.
- Credit contributors and upstream projects appropriately.
- Avoid harassment, discrimination and exclusion.

No individual should be expected to represent an entire disability community.

We encourage collaboration with other open source projects and standards communities rather than duplicating their work.

## Licensing and attribution

Contributions must be compatible with the project's [AGPL-3.0-or-later license](LICENSE). Files marked `SPDX-License-Identifier: CC0-1.0` are the exception: contributions to them are made under [CC0-1.0](LICENSES/CC0-1.0.txt).

Respect third-party licenses, intellectual property rights and attribution requirements. Identify the origin of externally sourced material and follow the repository's provenance requirements.

## Acknowledgments

These contribution guidelines are inspired by [The Good Docs Project contribution template](https://gitlab.com/tgdp/templates/-/blob/main/CONTRIBUTING.md).

Suggestions for improving these guidelines and making participation more accessible are welcome.
