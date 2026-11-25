# gemini-usage

Fourth sibling of `claude-usage`, `codex-usage`, and `cursor-usage`. Use the
`codex-usage` source layout, CLI flags, README sections, packaging, and test style.

## Names

- Distribution `gemini-usage-limits`, version `0.1.0`
- Command `gemini-usage`, package `gemini_usage`
- Repo `javaisbetterthanpython/gemini-usage`, MIT, Python 3.9+, stdlib

## Steps

- [x] Initialize the repository and scaffold the project.
- [x] Read the keyring, request and cache quota, parse the `agy` fallback, and render reports.
- [x] Mirror the README, publishing guide, discovery notes, and demo recorder.
- [x] Run the mocked tests on Python 3.12 and 3.9.
- [x] Run the two live invocations and validate both distribution artifacts.
- [ ] Render the demo GIF separately.
- [ ] Publish the GitHub and PyPI projects separately.

## Review

- 96 tests pass on Python 3.12.9 and 3.9.6.
- The live quota report showed both groups. The verbose detail run reused the
  quota cache and fetched the plan.
- The wheel and sdist pass `twine check`. The wheel installs on Python 3.9
  with zero dependencies, and the tests pass from the sdist.
