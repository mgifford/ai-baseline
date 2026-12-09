# Verification

Before saying a task is done:

- Run the smallest meaningful check: a test, lint, type check, build, or a reproduction step. Report failures and remaining risk.
- A pass or fail claim rests on the exit code and the failure detail shown.
- If something could not be verified, say what and why.
- Do not claim completion without an artifact a reviewer can check: output, a log, a screenshot, a diff, or a command to rerun.
- When a user interface changes, run an automated accessibility check (for example axe-core) and report the result. Say what it did not cover, such as screen reader behaviour, keyboard flow, zoom and reflow, and content quality.
