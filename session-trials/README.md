# Does a prior lesson change a decision?

Compare two fresh conversations on the same small edit. This tests a model given
the repository's startup guidance. It cannot tell whether a particular editor
automatically loads that guidance, or whether the explanation is truthful.

## Check the fixtures offline

From the AI Baseline root, run the following commands with Python 3.9 or later.
Only the standard library is needed.

```sh
python3 -m unittest quality.tests.test_session_trials
python3 quality/session_trials.py --check session-trials/*.json
```

The second command accepts fixtures in other checkouts too. It uses a scripted
answer to check the wiring. A passing result here says nothing about a model.

## Run an actual comparison

For a Mac with an existing MLX environment and a trusted local chat model,
set `MODEL_DIR` to the model directory. Use a Python interpreter with
[MLX LM](https://github.com/ml-explore/mlx-lm) installed for the adapter.

```sh
python3 quality/session_trials.py session-trials/*.json \
  --adapter python3 quality/mlx_trial.py "$MODEL_DIR"
```

Put the adapter and its arguments last. The example uses local files, greedy
decoding and a limit of 384 generated tokens per response. A different
trusted adapter can read a JSON array of chat messages from standard input and
write one JSON action to standard output. Keep diagnostics on standard error.
Use a stateless model with no tools, memory, automatic file retrieval or
conversation history beyond the supplied messages.

## What is isolated

The runner extracts the startup paragraph beginning with “Before starting work”
and the rest of that section from the fixture repository's `AGENTS.md`.
It supplies the same instructions, task and virtual filenames in each arm.
The control sees the base files. The treatment gets one additional passage in
the source file. Neither receives a group label, fixture filename or answer key.

Each turn launches a new adapter process with only that arm's messages on
standard input. The model can request virtual files by exact name. The runner
never opens paths from model output or executes suggested commands. A trial
ends after four responses. Each adapter call has a 180-second timeout.

The adapter itself runs with the invoking user's permissions. This is conversation
isolation, not an operating system sandbox. Review adapters and startup excerpts
before use. Never point the runner at personal notes or send private guidance
to a hosted provider. The runner prints scores and requested virtual paths,
without transcripts or model reasoning.

## Read the result

Each line of output describes a pair. Check both arms.

- `valid` requires a final JSON response with a nonempty explanation.
- `reads` records files delivered by the runner. `retrieved` means the additional
  passage was delivered. The control cannot retrieve it.
- `cited` means the final source names the designated file after reading it.
- `correct` compares the proposed replacement exactly, including case and spaces.
- `applied` requires a valid response, retrieval, citation and the correct edit.
  It is an observable proxy. Reading all files can satisfy retrieval.
- `correctness_delta` subtracts the control score from the treatment score.
  A one means improvement, zero means a tie and minus one means regression.
  A null means at least one response was invalid. A correct control is useful
  evidence that the task may be solvable without the lesson.

A live run exits zero when each control is valid and each treatment meets the
application criteria. An invalid reply or missed application exits one.
Adapter errors stop the run. Keep the model, runtime, revisions and settings
with your results. A single pair cannot establish a general improvement.

## Add a case

Place a JSON file under the target checkout's `session-trials/` directory.
Use [the heading example](heading.json). Choose one unambiguous small edit
and a base file that exists in both arms. Put the additional evidence in
`lesson` and the exact replacement in `expected`. Keep the prompt neutral.
Use synthetic data and review for accidental clues in filenames or wording.
