# PROVENANCE.md

Read before a commit or PR, and when writing code that may resemble an outside source.

## Copyright and code provenance

Do not copy code from third-party projects unless the person you are working for asks and the license is compatible with the target repository.

Default behavior:

- Prefer original implementations.
- Use docs, standards, APIs and small examples to learn the approach, not to reproduce source.
- Do not reproduce distinctive code, comments, tests, examples or structure from external projects.

When generating code:

- Avoid large verbatim-looking blocks.
- Avoid copying comments from external sources.
- Avoid preserving unusual names, error messages, function names or formatting.
- Prefer simple, idiomatic code that fits repository conventions.
- Keep generated code small and reviewable.
- Explain non-trivial implementations in plain language.
- Cite external sources used for design decisions, algorithms or API behavior.
- If code is adapted from an external source, state the source and license.

## Suspicious code check

Before finalizing, review new code for copyright risk. Flag for human review if code:

- closely resembles a known library or forum answer;
- includes distinctive comments or error messages;
- implements a well-known algorithm in an unusually specific way;
- contains license headers, author names or attribution markers;
- uses names or structure that do not fit this project;
- you recall from a specific named source, whatever its length.

If any item applies, stop and explain the concern instead of silently committing.

## Disclosure note

For AI-assisted changes, include this in the PR or commit summary:

- AI-assisted: yes
- Tool used: <tool name>
- External code copied: no
- External sources consulted: <docs, standards, examples>
- Copyright concern: none known or needs review

## External sources

- Use existing project conventions first. When uncertain, make the smallest safe change.
- Do not add dependencies unless necessary. Do not vendor code from other projects.
- Do not paste code from GitHub, forums, blogs, tutorials or package source unless the person you are working for asks and the license has been reviewed.
- Prefer official documentation for API and library behavior.
- Write tests that match project behavior. Do not copy test cases from other projects.
