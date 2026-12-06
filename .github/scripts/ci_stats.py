#!/usr/bin/env python3
"""Collect GitHub Actions run data and write _data/ci_stats.json for the /status page.

Uses only the standard library. Set GITHUB_TOKEN to avoid API rate limits.

Usage:
  python .github/scripts/ci_stats.py --repo owner/name [--days 30] [--out _data/ci_stats.json]
"""

import argparse
import json
import os
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

DEPLOY_WORKFLOW = "Deploy site"

# Failure categories from the lesson (§5): build, test, infrastructure, deployment.
CATEGORY_BY_WORKFLOW = {
    "Deploy site": "deployment",
    "Check for broken links": "test",
    "Check for broken links on site": "test",
    "Prettier code formatter": "test",
    "Axe accessibility testing": "test",
    "Lighthouse Badger": "test",
    "PR review bot": "test",
    "CodeQL Advanced": "test",
    "Prettify gh-pages": "deployment",
    "Comment on pull request": "test",
    "Docker Image CI (Upload Tag)": "infrastructure",
    "Docker Image CI": "infrastructure",
    "Docker Slim": "infrastructure",
    "CI stats": "infrastructure",
}


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def fetch_runs(repo, since, token):
    """Page through workflow runs created on or after `since`."""
    runs, page = [], 1
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "ci-stats-script"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    while True:
        url = (
            f"https://api.github.com/repos/{repo}/actions/runs"
            f"?per_page=100&page={page}&created=>={since:%Y-%m-%d}"
        )
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as resp:
            batch = json.load(resp).get("workflow_runs", [])
        runs.extend(batch)
        if len(batch) < 100 or page >= 10:
            return runs
        page += 1


def minutes(delta):
    return round(delta.total_seconds() / 60, 2)


def mean(values):
    return round(sum(values) / len(values), 2) if values else None


def build_stats(runs, days):
    now = datetime.now(timezone.utc)
    completed = [r for r in runs if r["status"] == "completed" and r["conclusion"] in ("success", "failure", "timed_out")]
    failed = [r for r in completed if r["conclusion"] != "success"]

    durations = [minutes(parse_time(r["updated_at"]) - parse_time(r["run_started_at"])) for r in completed]
    queue = [
        max(0.0, minutes(parse_time(r["run_started_at"]) - parse_time(r["created_at"])))
        for r in completed
        if r.get("run_started_at")
    ]

    # Daily series for the charts.
    by_day = defaultdict(list)
    for r in completed:
        by_day[r["created_at"][:10]].append(r)
    dates, rate_series, duration_series, queue_series = [], [], [], []
    for i in range(days - 1, -1, -1):
        day = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        day_runs = by_day.get(day, [])
        dates.append(day[5:])
        ok = sum(r["conclusion"] == "success" for r in day_runs)
        rate_series.append(round(100 * ok / len(day_runs), 1) if day_runs else None)
        duration_series.append(mean([minutes(parse_time(r["updated_at"]) - parse_time(r["run_started_at"])) for r in day_runs]))
        queue_series.append(
            mean([max(0.0, minutes(parse_time(r["run_started_at"]) - parse_time(r["created_at"]))) for r in day_runs])
        )

    categories = Counter(CATEGORY_BY_WORKFLOW.get(r["name"], "build") for r in failed)

    # DORA-style metrics, based on the deploy workflow on the main branch.
    deploys = sorted(
        (r for r in completed if r["name"] == DEPLOY_WORKFLOW and r["head_branch"] in ("main", "master")),
        key=lambda r: r["created_at"],
    )
    good_deploys = [r for r in deploys if r["conclusion"] == "success"]
    change_failure_rate = round(100 * (len(deploys) - len(good_deploys)) / len(deploys), 1) if deploys else None

    # MTTR: time from a failed run to the next successful run of the same workflow on the same branch.
    recoveries = []
    by_workflow = defaultdict(list)
    for r in sorted(completed, key=lambda r: r["created_at"]):
        by_workflow[(r["name"], r["head_branch"])].append(r)
    for history in by_workflow.values():
        broken_at = None
        for r in history:
            if r["conclusion"] != "success" and broken_at is None:
                broken_at = parse_time(r["created_at"])
            elif r["conclusion"] == "success" and broken_at is not None:
                recoveries.append(minutes(parse_time(r["updated_at"]) - broken_at))
                broken_at = None

    return {
        "generated_at": now.strftime("%Y-%m-%d %H:%M UTC"),
        "window_days": days,
        "total_runs": len(completed),
        "failed_runs": len(failed),
        "success_rate": round(100 * (len(completed) - len(failed)) / len(completed), 1) if completed else None,
        "avg_build_minutes": mean(durations),
        "avg_queue_minutes": mean(queue),
        "targets": {"success_rate": 95, "queue_minutes": 5},
        "failures_by_category": {c: categories.get(c, 0) for c in ("build", "test", "infrastructure", "deployment")},
        "dora": {
            "deploys_per_week": round(len(good_deploys) / (days / 7), 2),
            "change_failure_rate": change_failure_rate,
            "mttr_minutes": mean(recoveries),
            "mttr_hours": round(mean(recoveries) / 60, 1) if recoveries else None,
        },
        "daily": {
            "dates": dates,
            "success_rate": rate_series,
            "build_minutes": duration_series,
            "queue_minutes": queue_series,
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"), required=not os.environ.get("GITHUB_REPOSITORY"))
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--out", default="_data/ci_stats.json")
    args = parser.parse_args()

    since = datetime.now(timezone.utc) - timedelta(days=args.days - 1)
    runs = fetch_runs(args.repo, since, os.environ.get("GITHUB_TOKEN"))
    stats = build_stats(runs, args.days)
    with open(args.out, "w") as f:
        json.dump(stats, f, indent=2)
        f.write("\n")
    print(f"{stats['total_runs']} completed runs, success rate {stats['success_rate']}% -> {args.out}")


if __name__ == "__main__":
    main()
