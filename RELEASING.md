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

The release workflow enforces three guards and refuses to publish if any
fails:

1. **Tag matches `__version__`:** the tag (`vX.Y.Z`) must match the
   version string in `codenerix/__init__.py`.
2. **Wheel and sdist ship exactly the tracked files:** the file list of
   the wheel (without its `.dist-info`) must equal
   `git ls-files codenerix`, and the sdist must hold the tracked files
   of its `only-include` paths plus `.gitignore`, `PKG-INFO` and
   `pyproject.toml`, so no module is missing and no cache or stray file
   slips in (`scripts/check-wheel-files.sh`).
3. **Static assets are bundled:** the wheel must contain JS/CSS/HTML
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
2. **GitHub environment.** In GitHub, go to *Settings → Environments* and
   create an environment named `pypi`. Optionally add required reviewers
   there to require manual approval before each publish.

## Cutting a release

1. **Bump the version** in `codenerix/__init__.py`.
2. **Update the changelog.** Add a `## [X.Y.Z] - YYYY-MM-DD` entry to
   `CHANGELOG`.
3. **Publish:**

   ```bash
   make publish
   ```

`make publish` runs, in order, stopping at the first failure:

1. `release-guards`: the version is readable, the current branch is
   `master` and contains `origin/master` (fetched first), the tag `vX.Y.Z`
   exists neither locally nor on origin, `CHANGELOG` has an entry for it,
   there are no untracked files, and, if the version bump is not committed
   yet, no tracked file differs from `HEAD` but `CHANGELOG` and
   `codenerix/__init__.py` (`git commit -am` would commit them all), and
   gettext (`msgfmt`, `xgettext`) is installed, since the catalog tests skip
   without it outside CI.
2. `lint` (ruff, mypy, basedpyright), `test` and `build-check` (a build of
   a copy of the tracked files, plus the file-list and static-asset guards).
3. Commits the pending changes as `Release X.Y.Z` (skipped if the bump is
   already committed), creates the annotated tag `vX.Y.Z` with the
   `CHANGELOG` section, headings included, as its message, and pushes
   `master` and that tag, no other, in one atomic push: if origin refuses
   either, it takes neither.
4. Waits for the CI run on that commit and stops if it is not green.
5. Creates the GitHub Release from the tag, which triggers
   `release.yml`, and follows that run until it finishes.

A green Release run means it is live on PyPI:
<https://pypi.org/project/django-codenerix/>

## Recovery

What is public after each step decides the way back. A file name PyPI has
served can never be uploaded again with other content, and not at all after
the file is deleted there.

- **The push is rejected** (for example `master` moved on origin after the
  guards ran). The push is atomic, so neither `master` nor the tag reached
  origin and nothing is public, but the release commit and the tag exist
  locally. Delete the local tag, put the release commit on top of origin and
  publish again (the commit step is skipped):

  ```bash
  git tag -d vX.Y.Z
  git pull --rebase origin master
  make publish
  ```

- **CI is red after the tag push.** `make publish` stops before the GitHub
  Release exists, so nothing reached PyPI; the version bump commit and the
  tag are on origin. If the run failed for a reason outside the code (a
  runner or network error), re-run it (`gh run rerun <run-id> --failed`, or
  *Re-run failed jobs* on the Actions page) and, once it is green, finish by
  hand: `gh release create vX.Y.Z --title X.Y.Z --notes-from-tag`, then
  follow the Release run. If the code must change, delete the tag (see
  below), fix and commit on `master`, and run `make publish` again: the
  commit step is skipped because the bump is already committed.
- **The Release run failed.** Read which step failed. If it failed before
  "Publish to PyPI" (tag guard, build, wheel guards) or that step
  uploaded nothing (for example the Trusted Publisher or the `pypi`
  environment is not set up yet), fix the cause outside the tag (PyPI or
  GitHub settings) and re-run the failed job on the same run: no new tag
  or release is needed. If the cause is in the tagged code, delete the
  release and the tag (below) and cut them again.
- **Deleting a tag and its GitHub Release.** Only when nothing of that
  version reached PyPI, that is when this prints `404`:

  ```bash
  curl -s -o /dev/null -w '%{http_code}\n' https://pypi.org/pypi/django-codenerix/X.Y.Z/json
  ```

  Then:

  ```bash
  gh release delete vX.Y.Z --cleanup-tag --yes   # release and remote tag
  git push origin :refs/tags/vX.Y.Z              # remote tag, if no release existed
  git tag -d vX.Y.Z                              # local tag
  ```

  If any file of that version is on PyPI, do not re-make it: bump to the
  next patch version and release that.
- **Partial upload** (one of the two files reached PyPI, the other did
  not). PyPI accepts the identical file again, but refuses a file of the
  same name with different content. Re-running the failed Release job
  rebuilds both files on a new runner, and the rebuilt archive can differ
  byte for byte from the one already uploaded (the build backend is not
  pinned), so it may be refused: when in doubt, release the next patch
  version.
- **A leftover `.tagmsg`.** It is ignored by git, so it does not trip the
  untracked-files guard; `make publish` overwrites it on the next run.

## Versioning convention

Semantic versioning, `MAJOR.MINOR.PATCH`:

- **PATCH:** bug fixes, no API changes.
- **MINOR:** new backwards-compatible features, or behaviour changes that
  need action from users (documented in `CHANGELOG`).
- **MAJOR:** backwards-incompatible changes.

The Git tag is always `v` + the version (e.g. `v6.5.0`).

## Building locally (no publish)

```bash
make build-check
```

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
  `GITLEAKS=/path/to/gitleaks scripts/gitleaks-scan.sh`. It needs `python3`
  3.11 or later on `PATH`, and scans only the commits the clone holds, so
  run it on a full clone, not a shallow one.

Inline `gitleaks:allow` comments are ignored. A real secret is removed from
the change and rotated at its source. Only for a false positive, commit with
`SKIP=gitleaks git commit` and add, in the same change, one `[[allowlists]]`
entry to `.gitleaks.toml`: the reason in `description`, `condition = "AND"`,
the rule in `targetRules`, the exact file as `^path$` in `paths` and the
matched text itself, fully escaped (no wildcard, class or repetition), in
`regexes`. Published commits are excepted by
fingerprint in `.gitleaksignore`, with the reason in a comment above. The
CI job refuses any wider exception, and any exception for a rule its canary
has no fake for. Its canary plants generated fakes in every tracked
top-level directory and requires gitleaks to find them, so a tracked
top-level `node_modules` or `bower_components`, which gitleaks skips by
default, fails it.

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

The hook's `rev` (the release's commit, with the tag in its `frozen`
comment) and `GITLEAKS_VERSION` and the two sha256 values in `ci.yml` name
the same gitleaks release and change together.

## Troubleshooting

- **I pushed the tag but nothing was published.** The tag push does not
  trigger anything on its own. The workflow runs on the *release
  published* event, so a GitHub Release must be created **and published**
  from the tag (`gh release create vX.Y.Z --notes-from-tag`, or the web
  UI). A *draft* release also does nothing until published.
- **Workflow fails on "Tag must match `__version__`".** You tagged a
  version that does not match `codenerix/__init__.py`. Fix the version
  string (or the tag) so they agree, then re-tag.
- **Workflow fails on "Verify the wheel and sdist file lists".** The diff in
  the log names each file: `-` lines are expected but missing from the
  archive, `+` lines are in the archive but not expected. Check
  `[tool.hatch.build.targets.wheel]` and `[tool.hatch.build.targets.sdist]`
  in `pyproject.toml`, `.gitignore`, and the lists at the top of
  `scripts/check-wheel-files.sh`.
- **Workflow fails on "Verify static assets are bundled" (count 0).** The
  wheel was built without its static/template files. Make sure the
  `_codenerix` symlink is **not** present in the repo and that the static
  files are tracked.
- **`uv publish` is rejected by PyPI.** The Trusted Publisher config on
  PyPI does not match this repo/workflow/environment. Re-check owner,
  repository, workflow filename, and environment name.
