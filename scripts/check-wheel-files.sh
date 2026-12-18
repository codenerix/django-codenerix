#!/usr/bin/env bash
# The wheel in dist/ must ship exactly the tracked files of the package: this
# catches missing package data and stray files (caches, untracked files) alike.
# Used by `make build-check` and by .github/workflows/release.yml.
set -euo pipefail

pkg=codenerix

# Without its tools the comparison below would see two empty lists and pass
for tool in git unzip; do
    command -v "$tool" >/dev/null 2>&1 || { echo "ERROR: $tool not found" >&2; exit 1; }
done

shopt -s nullglob
wheels=(dist/*.whl)
if [[ "${#wheels[@]}" -ne 1 ]]; then
    echo "ERROR: expected one wheel in dist/, found ${#wheels[@]}" >&2
    exit 1
fi

tracked=$(git ls-files "$pkg") || { echo "ERROR: git ls-files failed" >&2; exit 1; }
if [[ -z "$tracked" ]]; then
    echo "ERROR: git ls-files lists no file under $pkg" >&2
    exit 1
fi
listing=$(unzip -Z1 "${wheels[0]}") || { echo "ERROR: could not list ${wheels[0]}" >&2; exit 1; }

# Drop the .dist-info entries. LC_ALL=C and -a: a name that is not valid UTF-8
# is still compared as a line, not skipped as binary. Status 1 (no line left)
# is the only failure tolerated.
rc=0
files=$(printf '%s\n' "$listing" | LC_ALL=C grep -a -v '\.dist-info/') || rc=$?
if [[ "$rc" -gt 1 ]]; then
    echo "ERROR: grep failed on the listing of ${wheels[0]}" >&2
    exit 1
fi

# "-" lines: tracked but missing from the wheel; "+" lines: in the wheel but not tracked
if ! diff -u --label "git ls-files $pkg" --label "${wheels[0]}" \
    <(printf '%s\n' "$tracked" | LC_ALL=C sort) \
    <(printf '%s\n' "$files" | LC_ALL=C sort); then
    echo "ERROR: the wheel does not ship exactly the tracked files of $pkg" >&2
    exit 1
fi

echo "OK: the wheel ships the $(printf '%s\n' "$tracked" | wc -l) tracked files of $pkg"
