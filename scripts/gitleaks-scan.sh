#!/usr/bin/env bash
# Secret scan, run by CI and by hand from any directory of the repository:
#   1. checks that every exception to the default gitleaks rules is narrow;
#   2. scans with gitleaks the commits of a pull request, or the full history
#      on a push, by hand, or when the pull request range cannot be resolved,
#      and fails on any .p12 or .pfx file name in those commits;
#   3. plants generated fake secrets in a scratch copy of the tree layout and
#      requires gitleaks to find every one, so a widened exception fails;
#   4. fails if any finding in either report is not redacted.
#
# Environment: GITLEAKS (binary, default "gitleaks"), EVENT (pull_request or
# anything else), BASE and HEAD_SHA (pull_request).
# By hand: GITLEAKS=/path/to/gitleaks scripts/gitleaks-scan.sh
set -euo pipefail

: "${GITLEAKS:=gitleaks}"
cd "$(git rev-parse --show-toplevel)"
echo "gitleaks $("$GITLEAKS" version)"

# tomllib needs Python 3.11 or later
python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 11))' || {
  echo "gitleaks-scan: python3 must be 3.11 or later (found $(python3 -V 2>&1))" >&2
  exit 1
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# Steps 1 and 3 in Python: tomllib parses the configuration and the
# exceptions decide where the canary fakes go.
cat > "$tmp/canary.py" <<'PY'
import base64
import json
import math
import os
import re
import secrets
import subprocess
import sys
import textwrap
import tomllib
from collections import Counter

root = sys.argv[1]


def fail(msg: str) -> None:
    print(f"gitleaks-scan: {msg}", file=sys.stderr)
    sys.exit(1)


with open(".gitleaks.toml", "rb") as f:
    cfg = tomllib.load(f)
if set(cfg) - {"title", "extend", "allowlists"}:
    fail(".gitleaks.toml may hold only title, [extend] and [[allowlists]]")
if cfg.get("extend") != {"useDefault": True}:
    fail(".gitleaks.toml [extend] must be exactly useDefault = true")

# Rules the canary has a fake for, and the lines each fake takes
# (192 random bytes are 256 base64 characters, 4 lines)
SPAN = {"generic-api-key": 1, "private-key": 6}

META = set(".^$*+?{}[]|()")


def literal(body: str) -> str | None:
    """Return the text a fully escaped regex matches, else None."""
    out, i = [], 0
    while i < len(body):
        c = body[i]
        if c == "\\":
            if i + 1 == len(body) or body[i + 1].isalnum():
                return None
            out.append(body[i + 1])
            i += 2
        elif c in META:
            return None
        else:
            out.append(c)
            i += 1
    return "".join(out) or None


def literal_path(pattern: str) -> str | None:
    """Return the path an anchored, fully escaped regex names, else None."""
    if not (pattern.startswith("^") and pattern.endswith("$")):
        return None
    return literal(pattern[1:-1])


# Each exception from .gitleaks.toml: one rule set, exact files, a pattern
allow = []
for n, entry in enumerate(cfg.get("allowlists", []), 1):
    if set(entry) - {"description", "condition", "targetRules", "paths", "regexTarget", "regexes"}:
        fail(f"[[allowlists]] {n}: only description, condition, targetRules, paths, regexTarget, regexes")
    if not str(entry.get("description", "")).strip():
        fail(f"[[allowlists]] {n}: description (the reason) is required")
    if entry.get("condition") != "AND":
        fail(f'[[allowlists]] {n}: condition must be "AND"')
    if not entry.get("targetRules") or not entry.get("regexes") or not entry.get("paths"):
        fail(f"[[allowlists]] {n}: targetRules, paths and regexes are all required")
    # Only rules the canary can plant may be excepted, or nothing checks the entry
    for rule in entry["targetRules"]:
        if rule not in SPAN:
            fail(f"[[allowlists]] {n}: no canary fake for rule {rule}; add its fake to this script first")
    if entry.get("regexTarget", "secret") not in {"secret", "match", "line"}:
        fail(f"[[allowlists]] {n}: unknown regexTarget")
    paths = [literal_path(p) for p in entry["paths"]]
    if None in paths:
        fail(f"[[allowlists]] {n}: each path must be one exact file, ^escaped/path$")
    # A pattern narrower than the canary fakes (a fixed length, a letter they
    # never use) would let them through and still hide real keys of its shape
    if None in (literal(r) for r in entry["regexes"]):
        fail(f"[[allowlists]] {n}: each regex must be the matched text, fully escaped")
    allow.append((entry["targetRules"], paths))

# Each exception from .gitleaksignore: a published commit's fingerprint
FP = re.compile(r"([0-9a-f]{40}):([^:]+):([a-z0-9-]+):([1-9][0-9]*)")
ignored = []
if os.path.exists(".gitleaksignore"):
    with open(".gitleaksignore", encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            m = FP.fullmatch(line)
            if not m:
                fail(f".gitleaksignore line {n}: only commit:file:rule:line fingerprints")
            ignored.append((m.group(2), m.group(3), int(m.group(4))))

# Fakes. The key alphabet holds no gitleaks stopword (they are matched as
# substrings) and the key ends in digits, so the generic rule never skips one.
ALPHABET = "BCFGJKLRSWYZbcfgjklrswyz2346789"


def entropy(text: str) -> float:
    n = len(text)
    return -sum(c / n * math.log2(c / n) for c in Counter(text).values())


def fake(rule: str) -> list[str]:
    if rule == "generic-api-key":
        # gitleaks drops a generic-api-key match under entropy 3.5: redraw below 4.0.
        # 4.0 needs more than 16 symbols, so the alphabet must stay well above that
        while True:
            key = "".join(secrets.choice(ALPHABET) for _ in range(28))
            key += "".join(secrets.choice("2346789") for _ in range(4))
            if entropy(key) >= 4.0:
                break
        return [f'api_key = "{key}"']
    body = base64.b64encode(secrets.token_bytes(192)).decode()
    # Split so that detect-private-key does not flag this script itself
    label = "PRIVATE" + " KEY"
    return [f"-----BEGIN {label}-----", *textwrap.wrap(body, 64), f"-----END {label}-----"]


plants: dict[str, dict[int, str]] = {}


def used(path: str) -> set[int]:
    # Fakes may touch: gitleaks finds each at its own line even with no blank
    # line between them, so fingerprints on adjacent lines can both be planted
    return {ln + k for ln, r in plants.get(path, {}).items() for k in range(SPAN[r])}


def plant(path: str, rule: str, line: int | None = None) -> None:
    if rule not in SPAN:
        print(f"Canary: no fake for rule {rule}, {path} not planted")
        return
    if line is None:
        line = max(used(path), default=0) + 1
    if any(line + k in used(path) for k in range(SPAN[rule])):
        fail(f"canary: overlapping plants in {path} at line {line}")
    plants.setdefault(path, {})[line] = rule


# NUL-separated: no quoting of non-ASCII names, no split on spaces
listing = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
tracked = [p for p in listing.decode("utf-8", "surrogateescape").split("\0") if p]
tops = sorted({p.split("/", 1)[0] for p in tracked if "/" in p})
for d in ["", *tops]:
    for rule in sorted(SPAN):
        plant(os.path.join(d, "gitleaks-canary.txt"), rule)
# An exact-line plant per fingerprint: a fingerprint without its commit
# would hide it
# Once per fingerprint location: a branch commit and the merge that brings it
# in share file, rule and line
for path, rule, line in sorted(set(ignored)):
    plant(path, rule, line)
for rules, paths in allow:
    for path in paths:
        for rule in rules:
            plant(path, rule)
for path in sorted({p for p, _, _ in ignored} | {p for _, ps in allow for p in ps}):
    plant(os.path.join(os.path.dirname(path), "gitleaks-canary.txt"), "generic-api-key")

expected = []
for path, by_line in plants.items():
    lines: list[str] = []
    for ln in sorted(by_line):
        lines += [""] * (ln - 1 - len(lines))
        lines += fake(by_line[ln])
        expected.append([path, ln, by_line[ln]])
    full = os.path.join(root, "scan", path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
with open(os.path.join(root, "planted.json"), "w", encoding="utf-8") as f:
    json.dump(expected, f)
PY

python3 -I "$tmp/canary.py" "$tmp"

zero=0000000000000000000000000000000000000000
have_commit() {
  local c=$1
  [[ -n "$c" && "$c" != "$zero" ]] && git cat-file -e "$c^{commit}" 2>/dev/null
}

# Only a pull request scans a range. A push scans the full history: a run
# cancelled by a newer push would otherwise leave its commits unscanned.
range=""
if [[ "${EVENT:-}" == pull_request ]] && have_commit "${BASE:-}" && have_commit "${HEAD_SHA:-}"; then
  range="$BASE..$HEAD_SHA"
fi

# git log output must stay plain whatever the local git config says:
# color.ui=always or log.showSignature=true make gitleaks miss every finding,
# and a textconv driver makes it read the converted text instead.
# -m shows each merge's diff against every parent, so a secret written while
# resolving a merge is scanned too.
hardened="-m --no-color --no-show-signature --no-ext-diff --no-textconv --default-prefix"
# gitleaks scans nothing and exits 0 when git rejects a log option (an older
# git, say), so git must accept every option before the scan runs
# shellcheck disable=SC2086
if ! gitout=$(git log --max-count=1 --format=%H $hardened --full-history --all --diff-filter=tuxdb 2>&1 > /dev/null); then
  echo "gitleaks-scan: $(git --version) failed on: git log $hardened --full-history --all --diff-filter=tuxdb" >&2
  echo "$gitout" >&2
  exit 1
fi
redact=(--redact)
common=(--no-banner "${redact[@]}" --ignore-gitleaks-allow -c .gitleaks.toml -f json -r "$tmp/scan.json")
rcs=(0 0)
if [[ -n "$range" ]]; then
  echo "Scanning commits $range"
  "$GITLEAKS" git "${common[@]}" --log-opts="$hardened --diff-filter=tuxdb $range" . 2>&1 \
    | tee "$tmp/scan.log" || rcs=("${PIPESTATUS[@]}")
else
  echo "Scanning the full history (event '${EVENT:-none}')"
  "$GITLEAKS" git "${common[@]}" --log-opts="$hardened --full-history --all --diff-filter=tuxdb" . 2>&1 \
    | tee "$tmp/scan.log" || rcs=("${PIPESTATUS[@]}")
fi
src=${rcs[0]}
# The ERR check below reads this log: a log that could not be written proves nothing
if [[ "${rcs[1]}" != 0 ]]; then
  echo "gitleaks-scan: could not write the scan log; the scan is incomplete" >&2
  exit 1
fi
# A git error while gitleaks reads the history (an unreadable object, a bad
# diff setting) is only logged: gitleaks then reports a partial or empty scan
# and exits 0. Its own log, redacted like everything else, tells.
python3 -I - "$tmp/scan.log" <<'PY'
import re
import sys

log = re.sub(r"\x1b\[[0-9;]*m", "", open(sys.argv[1], encoding="utf-8", errors="replace").read())
if re.search(r"^\S+ ERR ", log, re.M):
    sys.exit("gitleaks-scan: gitleaks logged an error while reading the history; the scan is incomplete")
PY
# One line per finding, read from the report: never the value itself
python3 -I - "$tmp/scan.json" <<'PY'
import json
import sys

try:
    findings = json.load(open(sys.argv[1]))
except FileNotFoundError:
    findings = []
for f in findings:
    # The name is JSON-escaped: a newline in it cannot start a new log line
    print(f"finding: {f['RuleID']} {json.dumps(f['File'])}:{f['StartLine']} {f['Commit'][:8]}")
PY
# gitleaks cannot read a binary file, and a real PKCS12 keystore is binary, so
# its pkcs12-file rule never fires on one: the names git reports are checked
# shellcheck disable=SC2086
if [[ -n "$range" ]]; then
  git log -z --format= --name-only $hardened --diff-filter=tuxdb "$range" > "$tmp/names" \
    || { echo "gitleaks-scan: git could not list the file names of $range" >&2; exit 1; }
else
  git log -z --format= --name-only $hardened --full-history --all --diff-filter=tuxdb > "$tmp/names" \
    || { echo "gitleaks-scan: git could not list the file names of the history" >&2; exit 1; }
fi
keystores=0
python3 -I - "$tmp/names" <<'PY' || keystores=1
import json
import re
import sys

names = open(sys.argv[1], "rb").read().decode("utf-8", "surrogateescape").split("\0")
found = sorted({n for n in names if re.search(r"(?i)\.p(12|fx)$", n)})
for name in found:
    print(f"finding: pkcs12-file {json.dumps(name)} (by name: gitleaks cannot read a binary keystore)")
sys.exit(1 if found else 0)
PY
[[ $keystores -eq 0 ]] || echo "gitleaks-scan: a .p12 or .pfx file is in the scanned commits; it must stay out of the repository" >&2

repo=$PWD
rc=0
( cd "$tmp/scan" && "$GITLEAKS" dir --no-banner "${redact[@]}" --ignore-gitleaks-allow \
    -c "$repo/.gitleaks.toml" -i "$repo/.gitleaksignore" \
    -f json -r "$tmp/canary.json" --exit-code 0 . ) > "$tmp/canary.log" 2>&1 || rc=$?
# The log holds only generated fakes; shown when the canary scan itself fails
[[ $rc -eq 0 ]] || cat "$tmp/canary.log" >&2
# Every planted fake must come back as a finding of its rule at its line
python3 -I - "$tmp/planted.json" "$tmp/canary.json" "$rc" <<'PY'
import json
import sys

planted = {tuple(p) for p in json.load(open(sys.argv[1]))}
found = {(f["File"], f["StartLine"], f["RuleID"]) for f in json.load(open(sys.argv[2]))}
missed = sorted(planted - found)
print(f"Canary: {len(planted) - len(missed)} of {len(planted)} planted fakes found")
if sys.argv[3] != "0" or missed:
    for path, line, rule in missed:
        print(f"gitleaks-scan: hidden by an exception: {rule} at {path}:{line}", file=sys.stderr)
    print(f"gitleaks-scan: canary failed (scan rc={sys.argv[3]})", file=sys.stderr)
    sys.exit(1)
PY

# No value may reach a log: every finding in both reports must be redacted
python3 -I - "$tmp/scan.json" "$tmp/canary.json" <<'PY'
import json
import sys

for report in sys.argv[1:]:
    try:
        findings = json.load(open(report))
    except FileNotFoundError:
        continue
    if any(f.get("Secret") != "REDACTED" or "REDACTED" not in f.get("Match", "") for f in findings):
        print(f"gitleaks-scan: unredacted finding in {report.rsplit('/', 1)[-1]}; is --redact missing?", file=sys.stderr)
        sys.exit(1)
PY
# A keystore fails the run only now, so every finding line above is printed first
[[ $keystores -eq 0 ]] || exit 1
exit "$src"
