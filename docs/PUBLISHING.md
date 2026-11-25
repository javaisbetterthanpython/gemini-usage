# Publishing

Steps to turn this local project into a public repo and a `pip install`-able
package. No CI is configured by default.

## 1. Check the names

- **PyPI distribution: `gemini-usage-limits`** — `pip install gemini-usage-limits`.
- Import package: `gemini_usage` under `src/`.
- Console command: `gemini-usage`.
- GitHub repo: `javaisbetterthanpython/gemini-usage`.

Use `gemini-usage-limits` for the PyPI badge and install commands.
The Homepage/Issues URLs and generic contributor author are already filled in.

## 2. Run the tests locally

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e . pytest
.venv/bin/pytest -q
.venv/bin/gemini-usage --help
.venv/bin/gemini-usage --version
```

Tests use temporary config directories and mock HTTP and subprocess calls.
Check the Python 3.9 floor with `uv run --no-project --python 3.9 --with pytest
--with-editable . pytest -q`. For a live check, sign in with Antigravity and run
`gemini-usage -v --all` once. On Windows, use the executables in `.venv\Scripts`.

## 3. Create the public GitHub repo

Run from the project root when ready to publish:

```bash
gh repo create javaisbetterthanpython/gemini-usage --public --source=. --remote=origin --push
```

The README embeds `docs/demo.gif` by its raw GitHub URL, so it renders on PyPI
too once the repo is public.

## 4. Publish to PyPI

Activate the venv (`source .venv/bin/activate`) first, then:

```bash
python -m pip install --upgrade build twine
python -m build                 # creates dist/*.whl and dist/*.tar.gz
twine check dist/*
twine upload dist/*
```

Supply the PyPI token through twine's credential store or `TWINE_PASSWORD`.
Use a project-scoped token for subsequent releases. Keep the token out of
shell history, command arguments, and this repo. The build and upload tools
are only needed for publishing.

Then anyone can:

```bash
pip install gemini-usage-limits
gemini-usage
```

## 5. Versioning

Bump `version` in both `pyproject.toml` and `src/gemini_usage/__init__.py`, commit,
tag `vX.Y.Z`, and push the commit and tag:

```bash
git tag v0.1.0
git push origin main
git push origin v0.1.0
```

<details>
<summary>Optional: automate PyPI releases on tag (requires GitHub Actions)</summary>

If you later want automated releases, add `.github/workflows/release.yml`
using PyPI Trusted Publishing (OIDC):

```yaml
name: release
on:
  push:
    tags: ["v*"]
permissions:
  id-token: write
jobs:
  pypi:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - run: pip install build && python -m build
      - uses: pypa/gh-action-pypi-publish@release/v1
```

Configure the matching Trusted Publisher on PyPI for project **gemini-usage-limits**,
repository **javaisbetterthanpython/gemini-usage**, and that workflow filename.
No workflow is included in the initial project.
</details>

## Note on data & secrets

Nothing account-specific belongs in this repo. Virtualenvs, build output,
egg-info, and caches are git-ignored. Credentials stay in the system keyring
and usage caches stay in the local usage directory. Tokens are read at runtime.
