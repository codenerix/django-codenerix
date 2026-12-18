#!/usr/bin/env bash
# The wheel in dist/ must ship exactly the tracked files of the package, and
# the sdist exactly the tracked files of its only-include paths plus the files
# hatchling writes, minus the paths excluded on purpose below: this catches
# missing package data and stray files (caches, untracked files) alike.
# Used by `make build-check` and by .github/workflows/release.yml.
set -euo pipefail

pkg=codenerix

# [tool.hatch.build.targets.sdist] only-include in pyproject.toml, and the
# files hatchling adds to every sdist; keep in step with pyproject.toml
sdist_paths=(codenerix README.md CHANGELOG LICENSE)
sdist_added=(.gitignore PKG-INFO pyproject.toml)

# Tracked but shipped in neither archive; keep in step with the `exclude`
# lists in pyproject.toml
excluded=()

# Without its tools the comparisons below would see empty lists and pass
for tool in git unzip tar; do
    command -v "$tool" >/dev/null 2>&1 || { echo "ERROR: $tool not found" >&2; exit 1; }
done

shopt -s nullglob
wheels=(dist/*.whl)
sdists=(dist/*.tar.gz)
shopt -u nullglob
if [[ "${#wheels[@]}" -ne 1 ]]; then
    echo "ERROR: expected one wheel in dist/, found ${#wheels[@]}" >&2
    exit 1
fi
if [[ "${#sdists[@]}" -ne 1 ]]; then
    echo "ERROR: expected one sdist in dist/, found ${#sdists[@]}" >&2
    exit 1
fi

# Prints its input without the excluded paths
drop_excluded() {
    if [[ "${#excluded[@]}" -eq 0 ]]; then
        cat
    else
        # grep exits 1 when every line is excluded (caught by the diff)
        grep -vxF -f <(printf '%s\n' "${excluded[@]}") || [[ $? -eq 1 ]]
    fi
}

tracked=$(git ls-files "$pkg") || { echo "ERROR: git ls-files failed" >&2; exit 1; }
if [[ -z "$tracked" ]]; then
    echo "ERROR: git ls-files lists no file under $pkg" >&2
    exit 1
fi
sdist_tracked=$(git ls-files -- "${sdist_paths[@]}") || { echo "ERROR: git ls-files failed" >&2; exit 1; }

# A stale exclusion would hide nothing and mean this list no longer matches
# pyproject.toml, so each excluded path must still be tracked
for path in "${excluded[@]}"; do
    if ! grep -qxF -- "$path" <<< "$tracked"; then
        echo "ERROR: excluded path $path is not tracked; update this script and pyproject.toml" >&2
        exit 1
    fi
done
expected=$(printf '%s\n' "$tracked" | drop_excluded)
sdist_expected=$( (printf '%s\n' "$sdist_tracked" | drop_excluded; printf '%s\n' "${sdist_added[@]}") )

listing=$(unzip -Z1 "${wheels[0]}") || { echo "ERROR: could not list ${wheels[0]}" >&2; exit 1; }
# Only the top-level .dist-info directory is the wheel's own metadata. LC_ALL=C
# and -a: a name that is not valid UTF-8 is still compared as a line, not
# skipped as binary. Status 1 (no line left) is the only failure tolerated.
rc=0
shipped=$(printf '%s\n' "$listing" | LC_ALL=C grep -a -v -E '^[^/]+\.dist-info/') || rc=$?
if [[ "$rc" -gt 1 ]]; then
    echo "ERROR: grep failed on the listing of ${wheels[0]}" >&2
    exit 1
fi

members=$(tar -tzf "${sdists[0]}") || { echo "ERROR: could not list ${sdists[0]}" >&2; exit 1; }
# Members sit under one top directory; directory entries carry no file
rc=0
sdist_shipped=$(printf '%s\n' "$members" | LC_ALL=C grep -a -v '/$' | sed 's|^[^/]*/||') || rc=$?
if [[ "$rc" -gt 1 ]]; then
    echo "ERROR: grep failed on the listing of ${sdists[0]}" >&2
    exit 1
fi

# "-" lines: expected but missing from the archive; "+" lines: in the archive but not expected
if ! diff -u --label "git ls-files $pkg" --label "${wheels[0]}" \
    <(printf '%s\n' "$expected" | LC_ALL=C sort) \
    <(printf '%s\n' "$shipped" | LC_ALL=C sort); then
    echo "ERROR: the wheel does not ship exactly the tracked files of $pkg" >&2
    exit 1
fi
if ! diff -u --label "git ls-files ${sdist_paths[*]} and ${sdist_added[*]}" --label "${sdists[0]}" \
    <(printf '%s\n' "$sdist_expected" | LC_ALL=C sort) \
    <(printf '%s\n' "$sdist_shipped" | LC_ALL=C sort); then
    echo "ERROR: the sdist does not ship exactly the tracked files of ${sdist_paths[*]}" >&2
    exit 1
fi

echo "OK: the wheel ships the $(printf '%s\n' "$expected" | wc -l) tracked files of $pkg," \
    "the sdist $(printf '%s\n' "$sdist_expected" | wc -l) files (${#excluded[@]} excluded on purpose)"
