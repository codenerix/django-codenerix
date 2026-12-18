.PHONY: cleancache lint test tox locales release-guards build-check publish

VERSION := $(shell grep -oP '__version__ = "\K[^"]+' codenerix/__init__.py)

cleancache:
	-# Clean cache...
	@for d in __pycache__ .mypy_cache .pytest_cache .cache .tox ; do \
		find . -type d -name "$$d" -exec rm -rf {} +; \
	done
	@pyclean . || true

lint:
	-# Lint and type checks, same commands as the CI workflow...
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy codenerix
	uv run basedpyright codenerix
	uv run python scripts/check-python-floor.py

test:
	-# Run tests...
	uv run python -m pytest

locales:
	-# Rebuild and compile the translation catalogues (needs gettext)...
	@# Run from the package with the test settings, so the catalogue holds this
	@# package's strings only, whatever project it is linked into.
	cd codenerix && DJANGO_SETTINGS_MODULE=codenerix.tests.settings \
		uv run django-admin cdnx_makemessages -l en -l es --ignore 'tests/*'
	cd codenerix && DJANGO_SETTINGS_MODULE=codenerix.tests.settings \
		uv run django-admin compilemessages

tox:
	-# Run tests in all environments...
	uv run tox
release-guards:
	-# Pre-flight checks for $(VERSION)...
	@test -n "$(VERSION)" || { echo "ERROR: could not read __version__"; exit 1; }
	@# `publish` pushes the local master, so the release must be cut from it
	@branch=$$(git rev-parse --abbrev-ref HEAD); test "$$branch" = master || { \
		echo "ERROR: on branch $$branch, releases are cut from master"; exit 1; }
	@# HEAD must contain origin/master as it is now (equal, or plus the
	@# uncommitted or committed version bump), so the push is a fast-forward
	@git fetch --quiet origin +refs/heads/master:refs/remotes/origin/master || { \
		echo "ERROR: could not fetch master from origin"; exit 1; }
	@git merge-base --is-ancestor origin/master HEAD || { \
		echo "ERROR: origin/master is not an ancestor of HEAD (pull or rebase first)"; exit 1; }
	@if git rev-parse "v$(VERSION)" >/dev/null 2>&1; then \
		echo "ERROR: tag v$(VERSION) already exists locally (forgot to bump __version__?)"; exit 1; fi
	@if git ls-remote --tags --exit-code origin "refs/tags/v$(VERSION)" >/dev/null 2>&1; then \
		echo "ERROR: tag v$(VERSION) already exists on origin (forgot to bump __version__?)"; exit 1; fi
	@grep -q "^## \[$(VERSION)\]" CHANGELOG || { \
		echo "ERROR: no CHANGELOG entry for $(VERSION)"; exit 1; }
	@# The catalog tests skip without gettext outside CI, so a release cut on a
	@# machine without it would not run them
	@command -v msgfmt >/dev/null 2>&1 && command -v xgettext >/dev/null 2>&1 || { \
		echo "ERROR: gettext (msgfmt, xgettext) not found: the catalog tests would be skipped"; exit 1; }
	@# `git commit -am` below commits every tracked change: with the bump not
	@# yet committed, only the version and the CHANGELOG may differ from HEAD
	@other=$$(git diff --name-only HEAD -- . ':!CHANGELOG' ':!codenerix/__init__.py'); \
	 if [ -n "$$other" ]; then \
		echo "ERROR: tracked changes besides the version bump -- commit or drop them:"; \
		echo "$$other" | sed 's/^/  /'; exit 1; fi
	@# `git commit -am` below only picks up TRACKED files, so an untracked file
	@# that belongs in the release would be silently left out of it.
	@untracked=$$(git ls-files --others --exclude-standard); \
	 if [ -n "$$untracked" ]; then \
		echo "ERROR: untracked files present -- git add them, or add them to .gitignore:"; \
		echo "$$untracked" | sed 's/^/  /'; exit 1; fi
	@echo "OK: $(VERSION) ready (tag free locally and on origin, changelog present, no untracked files)"

build-check:
	-# Local build of the tracked files and archive content verification...
	@rm -rf dist
	@# Built from a copy of the tracked files, uncommitted changes included:
	@# hatchling drops every .gitignore exclusion when the checkout path itself
	@# matches a pattern (a `var` component, say), and would then build in the
	@# ignored files of the package
	@src=$$(mktemp -d) && trap 'rm -rf "$$src"' EXIT && \
	 git ls-files -z | tar --null -T - -cf - | tar -xf - -C "$$src" && \
	 uv build --out-dir "$(CURDIR)/dist" "$$src"
	@# Same guards as release.yml: wheel and sdist ship exactly the tracked
	@# files, and the wheel static assets (the file list alone would pass if
	@# they stopped being tracked)
	bash scripts/check-wheel-files.sh
	@n=$$(unzip -Z1 dist/*.whl | grep -cE '\.(js|css|html)$$'); \
	 echo "Static assets in wheel: $$n"; \
	 test "$$n" -gt 0 || { echo "ERROR: wheel is missing static assets" >&2; exit 1; }

publish: release-guards lint test build-check
	-# Commit, tag and push $(VERSION)...
	@# Skip the commit when the version bump is already committed
	git diff --quiet HEAD || git commit -am "Release $(VERSION)"
	@# Annotated tag, so the release notes live in the tag itself. The message
	@# is the CHANGELOG section for this version, which release-guards already
	@# verified is present.
	@awk '/^## \[$(VERSION)\]/{f=1;print;next} f&&/^## \[/{exit} f' CHANGELOG > .tagmsg
	@# --cleanup=verbatim: the default cleanup drops every line starting with
	@# "#", which would strip the CHANGELOG headings from the release notes
	git tag -a --cleanup=verbatim "v$(VERSION)" -F .tagmsg
	@rm -f .tagmsg
	@# --atomic: if origin rejects the master push, the tag is not pushed either.
	@# Only this release's tag: --tags would publish every local tag
	git push --atomic origin master "v$(VERSION)"
	-# Wait for CI on the pushed commit BEFORE publishing anything...
	@# The local gate only covers one Python; CI runs the whole matrix. A red
	@# CI must stop the release, not be discovered after it is public.
	@# `// empty` matters: without it jq prints the literal string "null" when
	@# no run exists yet, the -n test passes and the loop breaks on the very
	@# race it is here to absorb.
	@sha=$$(git rev-parse HEAD); \
	 echo "Waiting for a CI run on $$sha..."; \
	 for i in $$(seq 1 30); do \
		id=$$(gh run list --commit "$$sha" --workflow CI --limit 1 \
			--json databaseId --jq '.[0].databaseId // empty' 2>/dev/null); \
		[ -n "$$id" ] && break; \
		sleep 5; \
	 done; \
	 test -n "$$id" || { echo "ERROR: no CI run found for $$sha after 150s"; exit 1; }; \
	 gh run watch "$$id" --exit-status
	-# CI is green, publish the release (this triggers the PyPI workflow)...
	gh release create "v$(VERSION)" --title "$(VERSION)" --notes-from-tag
	-# Wait for the PyPI publish run, matched to this commit...
	@# Bare `gh run watch` looks at whatever is in progress right now, so just
	@# after creating the release it finds nothing, prints "found no in progress
	@# runs to watch" and exits 0 -- success that was never checked. Poll for
	@# the Release run whose head commit is ours instead.
	@sha=$$(git rev-parse HEAD); \
	 echo "Waiting for the Release run on $$sha..."; \
	 for i in $$(seq 1 30); do \
		id=$$(gh run list --workflow Release --event release --limit 10 \
			--json databaseId,headSha \
			--jq "[.[] | select(.headSha==\"$$sha\")] | .[0].databaseId // empty" \
			2>/dev/null); \
		[ -n "$$id" ] && break; \
		sleep 5; \
	 done; \
	 test -n "$$id" || { echo "ERROR: no Release run found for $$sha after 150s"; exit 1; }; \
	 gh run watch "$$id" --exit-status
