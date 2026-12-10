# Engineering practices

## Implementation

- Define the expected behavior and observable acceptance criteria. Read the relevant code and tests, then trace the change through its entry point, callers, and affected contracts. Fix the root cause in the feature that owns it.
- Verify assumptions against the repository, installed dependency versions, or authoritative documentation. Confirm API behavior and supported platforms for the versions in use. For consequential design choices, compare a viable alternative and explain the trade-off.
- Follow the repository's style and Python idioms. Prefer suitable existing code, standard-library facilities, and installed dependencies. Keep changes cohesive and proportional. Comment on intent or constraints the code cannot express.
- Preserve existing behavior and unrelated work. Account for partial failure, shared state, and retries when they affect correctness. Surface failures through the existing interface.

## Verification

- Add regression tests for fixes and behavioral coverage for non-trivial changes. Use deterministic fixtures for routine tests. Give network policy, filesystem integrity, and cleanup focused coverage.
- Verify the affected behavior through its normal entry point. Check relevant failure behavior and integration wiring directly. Run the existing targeted tests and applicable build, lint, or type checks. Report what ran and identify anything still unverified.

GitHub Actions runs the Python suite on Windows x64 for pushes to `main` and pull requests targeting it. The job summary lists total statement and branch coverage first, followed by coverage and missed lines per file. The same runner generates `htmlcov/index.html` locally. Keep OpenSSL on `PATH` for the TLS fixtures and install Chromium on Windows x64.

```sh
python -m pip install -e ".[video-downloader,crawler-mcp,crawler-browser,test]"
python -m playwright install chromium  # Windows x64
python -W error scripts/coverage_report.py
```

## Documentation

- Keep READMEs brief and limited to the current system. Include the shortest useful invocation, essential prerequisites, and warnings readers need before running a command. Link to detailed guides and rely on CLI help and the UI for instructions they already provide.
- Update the relevant existing section. Include details that help readers set up, use, operate, or understand the current system. Record development commands and supported dependency versions alongside the setup that defines them.
- Keep change history, task-specific implementation notes, CI failure analyses, debugging measurements, test-run results, and unchanged-behavior summaries out of READMEs. Put enduring test details beside the tests and task evidence in the commit, PR, or an explicitly requested report.
