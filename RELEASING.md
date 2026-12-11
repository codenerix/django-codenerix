# Releasing django-codenerix

This document describes how to cut and publish a new release of
`django-codenerix` to PyPI.

## How it works

- **Single source of truth for the version:** `codenerix/__init__.py`
  (`__version__ = "X.Y.Z"`). Hatchling reads it at build time via
  `[tool.hatch.version]`.
- **Releases are driven by Git tags + GitHub Releases.** Publishing a
  GitHub Release triggers `.github/workflows/release.yml`, which builds
  the sdist + wheel and uploads them to PyPI.
- **No tokens or secrets.** Publishing uses PyPI Trusted Publishing
  (OIDC): the workflow proves its identity to PyPI with a short-lived
  token that only exists during the run.

The release workflow enforces two guards and refuses to publish if either
fails:

1. **Tag matches `__version__`:** the tag (`vX.Y.Z`) must match the
   version string in `codenerix/__init__.py`.
2. **Static assets are bundled:** the wheel must contain JS/CSS/HTML
   assets. This catches build regressions (e.g. the historical
   `_codenerix` symlink that produced an empty wheel).

## One-time setup

Done once per project; you do **not** repeat this for each release.

1. **PyPI Trusted Publisher.** On PyPI, go to the project
   (`django-codenerix`) then *Settings → Publishing → Add a new
   publisher*, and register:
   - Owner: `codenerix`
   - Repository: `django-codenerix`
   - Workflow: `release.yml`
   - Environment: `pypi`

   For a brand-new project that has never been uploaded, create a
   *pending publisher* from your PyPI account publishing settings instead.
2. **GitHub environment.** In GitHub, go to *Settings → Environments* and
   create an environment named `pypi`. Optionally add required reviewers
   there to require manual approval before each publish.

## Cutting a release

Example: releasing `5.0.81`.

1. **Bump the version.** Edit `codenerix/__init__.py`:

   ```python
   __version__ = "5.0.81"
   ```

2. **Update the changelog.** Add an entry for `5.0.81` to `CHANGELOG`.

3. **Commit:**

   ```bash
   git commit -am "Release 5.0.81"
   ```

4. **Tag and push.** The tag must be `v` + the exact version:

   ```bash
   git tag v5.0.81
   git push origin master --tags
   ```

5. **Create the GitHub Release.** This is the step that actually triggers
   the pipeline: pushing the tag alone does **not** publish. The release
   workflow listens for the *release published* event, so the tag just
   sits there until a Release is published from it.

   **Option A, CLI (recommended).** With the [GitHub CLI](https://cli.github.com/):

   ```bash
   gh release create v5.0.81 --title "5.0.81" --generate-notes
   ```

   - `--generate-notes` auto-builds the notes from commits/PRs since the
     previous release; use `--notes "..."` (or both) for custom text.
   - It publishes immediately (no `--draft`), which fires the workflow. If
     you pass `--draft`, nothing runs until you publish the draft later.

   **Option B, Web UI.** On GitHub, go to *Releases → Draft a new
   release*, pick the `v5.0.81` tag, write the notes, and click *Publish
   release*.

6. **Watch the Actions tab.** The `Release` workflow runs the guards,
   builds, and publishes. A green check means it is live on PyPI:
   <https://pypi.org/project/django-codenerix/>

   From the CLI you can follow the run directly:

   ```bash
   gh run watch
   ```

## Versioning convention

Semantic-ish `MAJOR.MINOR.PATCH`:

- **PATCH** (`5.0.80` → `5.0.81`): bug fixes, no API changes.
- **MINOR** (`5.0.x` → `5.1.0`): new backwards-compatible features.
- **MAJOR** (`5.x` → `6.0.0`): backwards-incompatible changes.

The Git tag is always `v` + the version (e.g. `v5.0.81`).

## Testing the pipeline on TestPyPI (optional)

Before a real release you can dry-run against TestPyPI:

1. Register a Trusted Publisher on <https://test.pypi.org> for this repo.
2. Temporarily add `--publish-url https://test.pypi.org/legacy/` to the
   `uv publish` step.
3. Push a test tag and publish a pre-release.

## Building locally (no publish)

```bash
uv build
unzip -l dist/*.whl | grep -cE '\.(js|css|html)$'
```

The second command is a coherence check that assets are bundled; it should
print a number greater than 0.

## Secret scanning

Every commit is checked for secrets with
[gitleaks](https://github.com/gitleaks/gitleaks), default rules only
(`.gitleaks.toml`):

- **Before the commit:** the `gitleaks` pre-commit hook scans the staged
  changes. pre-commit builds it from source on its first run, so that run
  needs Go (a system `go`, or one pre-commit downloads) and network access.
- **In CI:** the `Secrets (gitleaks)` job runs `scripts/gitleaks-scan.sh`
  over the commits of a pull request, and over the full history on every
  push, with the official gitleaks binary checked against the sha256
  written in `ci.yml`. The same script runs by hand over the full history:
  `GITLEAKS=/path/to/gitleaks scripts/gitleaks-scan.sh`.

Inline `gitleaks:allow` comments are ignored. A real secret is removed from
the change and rotated at its source. Only for a false positive, commit with
`SKIP=gitleaks git commit` and add, in the same change, one `[[allowlists]]`
entry to `.gitleaks.toml`: the reason in `description`, `condition = "AND"`,
the rule in `targetRules`, the exact file as `^path$` in `paths` and a
pattern of the matched text in `regexes`. Published commits are excepted by
fingerprint in `.gitleaksignore`, with the reason in a comment above. The
CI job refuses any wider exception, and any exception for a rule its canary
has no fake for.

The scan also reads merge commits, so a merge shows again, under its own
commit, what its branch added. An excepted finding that reaches the branch
through a merge therefore needs a second fingerprint, for the merge commit.

A push scans every branch and tag the runner fetches, so a finding on any of
them fails every push to master, and a release waits: the finding stays
until that branch or tag is deleted or the finding is excepted. Rotate the
secret at its source first.

gitleaks does not read binary files, so a secret inside a binary file is
not seen by the hook or by the CI job. PKCS12 keystores are refused by
name instead, `.p12` and `.pfx` in any case: the `no-keystore` pre-commit
hook refuses them when staged, except under a path the top-level `exclude`
of `.pre-commit-config.yaml` skips, and the CI job fails on such a name in
the commits of a pull request or, on a push, anywhere in the history.
Neither check can be excepted. `SKIP=no-keystore` skips only the local
hook; the CI job still fails. A keystore must stay out of the repository.

A keystore in a branch or tag fails every push to master until that ref is
deleted or its history is rewritten; rotate its password and key first.

A diff driver mapped from an in-tree `.gitattributes` or from
`.git/info/attributes` to a textconv command in your git config still
converts the staged diff the hook reads; the CI job, whose runner has no
such config, is the backstop.

The hook's `rev` and `GITLEAKS_VERSION` and the two sha256 values in
`ci.yml` name the same gitleaks release and change together.

## Troubleshooting

- **I pushed the tag but nothing ran / nothing was published.** The tag
  push does not trigger anything on its own. The workflow runs on the
  *release published* event, so you must create **and publish** a GitHub
  Release from the tag (step 5: `gh release create vX.Y.Z --generate-notes`,
  or the web UI). A *draft* release also does nothing until published.
- **Workflow fails on "Tag must match `__version__`".** You tagged a
  version that does not match `codenerix/__init__.py`. Fix the version
  string (or the tag) so they agree, then re-tag.
- **Workflow fails on "Verify static assets are bundled" (count 0).** The
  wheel was built without its static/template files. Make sure the
  `_codenerix` symlink is **not** present in the repo; with it gone the
  default build is correct. The `[tool.hatch.build.targets.sdist]
  only-include` block also keeps the source tarball clean.
- **`uv publish` is rejected by PyPI.** The Trusted Publisher config on
  PyPI does not match this repo/workflow/environment. Re-check owner,
  repository, workflow filename, and environment name.
