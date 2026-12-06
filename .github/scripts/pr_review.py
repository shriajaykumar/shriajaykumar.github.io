#!/usr/bin/env python3
"""PR review bot for this site.

Checks the files changed in a pull request and writes a Markdown report:
  - front matter of _posts, _projects and _news against JSON Schemas
  - hardcoded secrets
  - oversized images
  - broken external links (each link retried up to 3 times before it is reported)

Findings are sorted into Critical, High, Medium and Low.
Exit code is 1 if any Critical finding exists, so the check blocks the merge.

Usage:
  python .github/scripts/pr_review.py --base origin/main [--report pr-review.md]
  python .github/scripts/pr_review.py --files _posts/x.md assets/img/y.png
"""

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import jsonschema
import yaml

SEVERITIES = ["Critical", "High", "Medium", "Low"]
ICONS = {"Critical": "🔴", "High": "🟠", "Medium": "🟡", "Low": "🔵"}
SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas"
SCHEMA_FOR_FOLDER = {"_posts": "post.json", "_projects": "project.json", "_news": "news.json"}

SECRET_PATTERNS = {
    "AWS access key": r"AKIA[0-9A-Z]{16}",
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,}",
    "Slack token": r"xox[baprs]-[A-Za-z0-9-]{10,}",
    "Google API key": r"AIza[0-9A-Za-z_-]{35}",
    "Private key": r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----",
    "Generic secret assignment": r"(?i)(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][A-Za-z0-9_\-/+=]{16,}['\"]",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
IMAGE_HIGH_MB, IMAGE_MEDIUM_MB = 5, 1
LINK_RE = re.compile(r"https?://[^\s)\"'<>\]]+")
TEXT_EXTS = {".md", ".html", ".liquid", ".yml", ".yaml", ".json", ".js", ".bib", ".txt", ".py", ".scss"}
LINK_RETRIES = 3

findings = []


def add(severity, check, path, message):
    findings.append({"severity": severity, "check": check, "file": path, "message": message})


def changed_files(base):
    out = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=AM", f"{base}...HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def check_front_matter(path, text):
    folder = Path(path).parts[0]
    if folder not in SCHEMA_FOR_FOLDER or Path(path).suffix != ".md":
        return
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not match:
        add("Critical", "Front matter", path, "No front matter block. Jekyll will not render this page.")
        return
    try:
        data = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as e:
        add("Critical", "Front matter", path, f"Front matter is not valid YAML: {str(e).splitlines()[0]}")
        return
    schema = json.loads((SCHEMA_DIR / SCHEMA_FOR_FOLDER[folder]).read_text())
    # YAML dates load as datetime objects; compare them as strings.
    data = json.loads(json.dumps(data, default=str))
    for err in jsonschema.Draft7Validator(schema).iter_errors(data):
        field = ".".join(str(p) for p in err.path) or "(root)"
        add("High", "Front matter", path, f"`{field}`: {err.message}")
    if folder == "_posts":
        if not re.match(r"\d{4}-\d{2}-\d{2}-.+\.md$", Path(path).name):
            add("Medium", "Front matter", path, "Post file name should look like `YYYY-MM-DD-title.md`.")
        if "description" not in data:
            add("Low", "Front matter", path, "No `description`; it is used in previews and search results.")


def check_secrets(path, text):
    for name, pattern in SECRET_PATTERNS.items():
        for m in re.finditer(pattern, text):
            line = text.count("\n", 0, m.start()) + 1
            add("Critical", "Secrets", f"{path}:{line}", f"Possible {name} committed in plain text.")


def check_image(path):
    size_mb = Path(path).stat().st_size / 1_000_000
    if size_mb > IMAGE_HIGH_MB:
        add("High", "Image size", path, f"{size_mb:.1f} MB (limit {IMAGE_HIGH_MB} MB). Compress or resize it.")
    elif size_mb > IMAGE_MEDIUM_MB:
        add("Medium", "Image size", path, f"{size_mb:.1f} MB (recommended under {IMAGE_MEDIUM_MB} MB). Consider WebP.")


def fetch_status(url):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0 (pr-review-bot)"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        if e.code in (403, 405):  # some sites refuse HEAD; try GET
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (pr-review-bot)"})
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    return resp.status
            except urllib.error.HTTPError as e2:
                return e2.code
        return e.code


def check_link(path, url):
    """Retry up to LINK_RETRIES times so a slow or flaky site isn't reported as broken."""
    last_error = None
    for attempt in range(1, LINK_RETRIES + 1):
        try:
            status = fetch_status(url)
            if status in (404, 410):
                add("High", "Broken link", path, f"{url} returned {status}.")
                return
            if status < 500:
                return
            last_error = f"HTTP {status}"
        except Exception as e:  # timeouts, DNS errors, resets
            last_error = type(e).__name__
        if attempt < LINK_RETRIES:
            time.sleep(2 ** attempt)
    add("Medium", "Broken link", path, f"{url} failed {LINK_RETRIES} times ({last_error}). Possibly flaky; check by hand.")


def write_report(report_path, files):
    counts = {s: sum(f["severity"] == s for f in findings) for s in SEVERITIES}
    lines = ["<!-- pr-review-bot -->", "## 🤖 PR review bot", ""]
    if counts["Critical"]:
        lines.append(f"**❌ Blocked:** {counts['Critical']} critical finding(s) must be fixed before merging.")
    elif findings:
        lines.append("**✅ No critical findings.** The items below are advisory.")
    else:
        lines.append(f"**✅ All checks passed** on {len(files)} changed file(s).")
    lines += ["", "| Severity | Count |", "|---|---|"]
    lines += [f"| {ICONS[s]} {s} | {counts[s]} |" for s in SEVERITIES]
    for sev in SEVERITIES:
        items = [f for f in findings if f["severity"] == sev]
        if items:
            lines += ["", f"### {ICONS[sev]} {sev}", "", "| Check | File | Finding |", "|---|---|---|"]
            lines += [f"| {f['check']} | `{f['file']}` | {f['message']} |" for f in items]
    lines += ["", f"<sub>Checked {len(files)} file(s): front matter schema, secrets, image size, links (3 retries).</sub>"]
    Path(report_path).write_text("\n".join(lines) + "\n")
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="origin/main", help="branch to diff against")
    parser.add_argument("--files", nargs="*", help="check these files instead of the git diff")
    parser.add_argument("--report", default="pr-review.md")
    parser.add_argument("--no-links", action="store_true", help="skip the network link check")
    args = parser.parse_args()

    files = [f for f in (args.files or changed_files(args.base)) if Path(f).is_file()]
    for path in files:
        ext = Path(path).suffix.lower()
        if ext in IMAGE_EXTS:
            check_image(path)
        if ext not in TEXT_EXTS:
            continue
        text = Path(path).read_text(errors="ignore")
        check_front_matter(path, text)
        check_secrets(path, text)
        if not args.no_links and ext in (".md", ".html"):
            for url in sorted(set(LINK_RE.findall(text))):
                check_link(path, url.rstrip(".,;"))

    counts = write_report(args.report, files)
    print(Path(args.report).read_text())
    sys.exit(1 if counts["Critical"] else 0)


if __name__ == "__main__":
    main()
