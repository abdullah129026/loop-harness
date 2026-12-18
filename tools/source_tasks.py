#!/usr/bin/env python3
"""Mechanical task sourcing for patchpilot-v2 same-library sets.

Candidates: closed issues in the target repo whose body contains a
traceback with a concrete exception signature and a code snippet, and
whose timeline cross-references a merged fix PR. For each candidate we
extract base_commit (first parent of the fix merge), fix_commit,
error_signature, flags, and a repro script that runs the library CLI
on the snippet. Verification (signature at base, absent at fix, in
GitHub Actions Docker confinement) is a separate step; this script
only sources and records rejects with reasons. No human judgement
keeps a candidate alive: missing signature, snippet, flags parse, or
merged fix PR means discard.

Auth: GitHub token from LOOP_HARNESS_GITHUB_TOKEN env (surrogate in
operator use), header only, never logged.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

API = "https://api.github.com"
EXC_RE = re.compile(
    r"^([A-Za-z_][\w.]*(?:Error|Exception|Warning|Interrupt|Exit|"
    r"NotImplementedError|AssertionError|KeyError|IndexError|"
    r"ValueError|TypeError|AttributeError|SyntaxError|TokenError|"
    r"UnicodeEncodeError|UnicodeDecodeError|RecursionError|"
    r"StopIteration|RuntimeError|NameError|ImportError|"
    r"ModuleNotFoundError|ZeroDivisionError|OverflowError|"
    r"FileNotFoundError|IsADirectoryError|PermissionError|"
    r"LookupError|ArithmeticError|OSError|IOError|EOFError|"
    r"MemoryError|SystemError|IndentationError|TabError)"
    r"(?::\s*.+)?)$", re.M)
FLAG_RE = re.compile(r"--py\d+-plus|--py3-plus|--keep-runtime-typing|"
                     r"--keep-mock|--exit-zero-even-if-changed")
CODE_BLOCK_RE = re.compile(r"```[ \t]*(\w*)[ \t]*\r?\n(.*?)```", re.S)


def get(token: str, path: str):
    req = urllib.request.Request(API + path, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "loop-harness-sourcing"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def signature_from(body: str) -> str | None:
    if "Traceback (most recent call last)" not in body:
        return None
    matches = [m.group(1).strip() for m in EXC_RE.finditer(body)]
    # Last exception line in the traceback is the raised error.
    matches = [m for m in matches if ":" in m or m.endswith("Error")]
    if not matches:
        return None
    sig = matches[-1]
    # Normalize unstable message tails: object addresses, AST dumps,
    # and line-number tuples differ per run/version; keep the stable
    # prefix so the signature can match mechanically.
    sig = re.split(r"0x[0-9a-f]+", sig)[0].replace("<_ast.", "<ast.")
    if len(sig) > 80:
        sig = sig[:80].rsplit(" ", 1)[0]
    sig = re.sub(r", \(\d+, \d+\)\)$", "", sig)
    return sig.strip()


def snippet_from(body: str) -> str | None:
    for lang, code in CODE_BLOCK_RE.findall(body):
        code = code.strip("\n")
        if lang in ("text", "console", "bash", "sh", "shell", "diff"):
            continue
        if "Traceback (most recent call last)" in code:
            continue
        if len(code) < 3 or len(code) > 2000:
            continue
        if code.strip().startswith(("$", "pyupgrade ", "python -m")):
            continue
        if "conda list" in code or code.strip().startswith("("):
            continue
        # REPL transcripts: keep only the >>> input lines.
        if code.lstrip().startswith(">>> "):
            lines = [ln[4:] for ln in code.splitlines()
                     if ln.startswith(">>> ")]
            if not lines:
                continue
            code = "\n".join(lines)
        return code
    return None


def flags_from(title: str, body: str) -> list[str]:
    found = []
    for flag in FLAG_RE.findall(title + "\n" + body):
        if flag not in found:
            found.append(flag)
    # Keep at most one --pyXX-plus: the first mentioned wins, title
    # mentions come first in the concatenated text.
    py_flags = [f for f in found if f.startswith("--py")]
    rest = [f for f in found if not f.startswith("--py")]
    return (py_flags[:1] + rest) if py_flags else rest


def snippet_from_pr(token, owner, repo, fix_pr):
    """Fallback snippet: first code-like string literal added in the
    fix PR's tests. Heuristic generation only; the verification gate
    (signature at base, absent at fix) decides mechanically."""
    import ast as _ast
    try:
        files = get(token, f"/repos/{owner}/{repo}/pulls/{fix_pr}/files"
                           "?per_page=100")
    except Exception:
        return None
    for f in files:
        if "test" not in f["filename"]:
            continue
        patch = f.get("patch") or ""
        added = "\n".join(ln[1:] for ln in patch.splitlines()
                           if ln.startswith("+"))
        # Join adjacent string literal lines (implicit concat in tests)
        literals = re.findall(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"",
                              added)
        buf = ""
        for single, double in literals:
            raw = single or double
            try:
                val = _ast.literal_eval("'" + raw.replace("'", "\\'") + "'") \
                    if single else _ast.literal_eval('"' + raw + '"')
            except Exception:
                continue
            if not isinstance(val, str) or len(val) < 3:
                continue
            buf += val
            if val.endswith("\n"):
                continue
            candidate, buf = buf, ""
            if any(tok in candidate for tok in
                   ("(", "=", "import ", "class ", "def ")):
                if "Traceback" not in candidate and \
                        not candidate.startswith("--"):
                    return candidate
    return None


def flags_from_pr(token, owner, repo, fix_pr):
    """Infer --pyXX-plus from the fix PR's added test lines."""
    try:
        files = get(token, f"/repos/{owner}/{repo}/pulls/{fix_pr}/files"
                           "?per_page=100")
    except Exception:
        return []
    for f in files:
        patch = f.get("patch") or ""
        added = "\n".join(ln[1:] for ln in patch.splitlines()
                           if ln.startswith("+"))
        m = re.search(r"min_version=\(3,\s*(\d+)\)", added)
        if m:
            return [f"--py3{m.group(1)}-plus"]
        m = re.search(r"--py(\d+)-plus", added)
        if m:
            return [f"--py{m.group(1)}-plus"]
        m = re.search(r"^\+?\s*\(3,\s*(\d+)\),?$", added, re.M)
        if m:
            return [f"--py3{m.group(1)}-plus"]
        for feature, flag in (("pep604", "--py310-plus"),
                              ("pep585", "--py39-plus"),
                              ("pep584", "--py39-plus")):
            if feature in f["filename"]:
                return [flag]
        if "Settings(" in added and "min_version" not in added:
            continue
    return []


def repro_code(snippet: str, flags: list[str], number: int,
               repo: str = "pyupgrade") -> str:
    if repo == "pyflakes":
        env = ""
        if flags and "doctest" in flags:
            env = "import os\nos.environ['PYFLAKES_DOCTEST'] = '1'\n"
        return (env + "from pyflakes.api import check\n"
                f"print('warnings:', check({snippet!r}, 'test.py'))\n")
    flag_args = ", ".join(repr(f) for f in flags)
    return (
        "import subprocess, sys\n"
        f"open('/tmp/t{number}.py', 'w').write({snippet!r} + '\\n')\n"
        f"r = subprocess.run([sys.executable, '-m', 'pyupgrade'"
        + (f", {flag_args}" if flag_args else "")
        + f", '/tmp/t{number}.py'], capture_output=True, text=True)\n"
        "print('rc:', r.returncode)\n"
        "print(r.stderr[-1200:])\n"
        "raise SystemExit(0 if r.returncode == 0 else 1)\n"
    )


def source(owner: str, repo: str, token: str, limit: int = 200):
    items, seen = [], set()
    for term in ("traceback", "crash", "AssertionError", "IndexError",
                 "KeyError", "NotImplementedError", "ValueError"):
        q = urllib.parse.quote(
            f"repo:{owner}/{repo} is:issue is:closed {term}")
        page = 1
        while len(items) < limit:
            data = get(token,
                       f"/search/issues?q={q}&per_page=50&page={page}")
            for item in data["items"]:
                if item["number"] not in seen:
                    seen.add(item["number"])
                    items.append(item)
            if len(data["items"]) < 50:
                break
            page += 1
    candidates, rejects = [], []
    for issue in items:
        num = issue["number"]
        body = issue.get("body") or ""
        title = issue["title"]
        sig = signature_from(body)
        if not sig:
            rejects.append({"number": num, "reason": "no traceback signature"})
            continue
        snippet = snippet_from(body)
        timeline = get(
            token, f"/repos/{owner}/{repo}/issues/{num}/timeline?per_page=100")
        fix_pr = None
        for event in timeline:
            if event.get("event") != "cross-referenced":
                continue
            src = (event.get("source") or {}).get("issue") or {}
            same_repo = (src.get("repository_url") or "").endswith(
                f"/repos/{owner}/{repo}")
            if same_repo and "pull_request" in src \
                    and src.get("state") == "closed":
                fix_pr = src["number"]
                break
        if fix_pr is None:
            rejects.append({"number": num, "reason": "no cross-referenced fix PR"})
            continue
        pr = get(token, f"/repos/{owner}/{repo}/pulls/{fix_pr}")
        if not pr.get("merged_at") or not pr.get("merge_commit_sha"):
            rejects.append({"number": num, "reason": f"fix PR #{fix_pr} not merged"})
            continue
        fix_commit = pr["merge_commit_sha"]
        commit = get(token, f"/repos/{owner}/{repo}/commits/{fix_commit}")
        parents = commit.get("parents") or []
        if not parents:
            rejects.append({"number": num, "reason": "fix commit has no parent"})
            continue
        if not snippet:
            snippet = snippet_from_pr(token, owner, repo, fix_pr)
        if not snippet:
            rejects.append({"number": num, "reason": "no code snippet"})
            continue
        flags = flags_from(title, body)
        if "PYFLAKES_DOCTEST" in body:
            flags = flags + ["doctest"]
        if not any(f.startswith("--py") for f in flags):
            flags = flags_from_pr(token, owner, repo, fix_pr) + flags
        if not any(f.startswith("--py") for f in flags) \
                and ".format(" in snippet:
            # f-string conversion crashes only occur with --py36-plus.
            flags = ["--py36-plus"] + flags
        candidates.append({
            "id": f"{repo}-{num}",
            "owner": owner, "repo": repo, "number": num,
            "title": title,
            "base_commit": parents[0]["sha"],
            "fix_commit": fix_commit,
            "fix_pr": fix_pr,
            "error_signature": sig,
            "flags": flags,
            "snippet": snippet,
            "repro_code": repro_code(snippet, flags, num, repo),
        })
    return candidates, rejects


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", default="asottile")
    parser.add_argument("--repo", default="pyupgrade")
    parser.add_argument("--out", default="candidates.json")
    args = parser.parse_args()
    token = os.environ.get("LOOP_HARNESS_GITHUB_TOKEN") or \
        os.environ.get("GITHUB_TOKEN")
    if not token:
        print("error: set LOOP_HARNESS_GITHUB_TOKEN", file=sys.stderr)
        return 2
    candidates, rejects = source(args.owner, args.repo, token)
    with open(args.out, "w") as f:
        json.dump({"candidates": candidates, "rejects": rejects}, f, indent=2)
    print(f"candidates {len(candidates)} rejects {len(rejects)} -> {args.out}")
    for c in candidates:
        print(c["id"], c["error_signature"][:70], c["flags"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
