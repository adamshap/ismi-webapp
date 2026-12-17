"""One owner alert per unresolved check. Never copy logs, inputs or PR content."""
import hashlib
import json
import os
import re
import subprocess
import time

PREFIX = "<!-- econheatmap-incident:v1 "
BOT = "github-actions[bot]"


def key(value):
    return hashlib.sha256(value.encode()).hexdigest()[:20]


def checks(workflow, jobs):
    results = {}
    for job in jobs:
        if job["conclusion"] not in ("success", "failure", "timed_out"):
            continue
        name = job["name"].split(" / ")[-1]
        # A release check shared by several publishing workflows is the same incident.
        scope = "publication" if name in ("build", "deploy") or name.startswith("check-live (") else workflow
        group = key(scope + "/" + name)
        broken = job["conclusion"] != "success"
        failures = [s for s in job.get("steps", []) if s["conclusion"] in ("failure", "timed_out")]
        for step in job.get("steps", []):
            if step["conclusion"] not in ("success", "failure", "timed_out"):
                continue
            identity = group + "-" + key(step["name"])
            results[identity] = (step["conclusion"] != "success", name, step["name"])
        if not broken or not failures:
            results[group + "-job"] = (broken, name, "runner or timeout")
    return results


def reconcile(workflow, jobs, issues, run, repo, write):
    opened = {}
    for issue in issues:
        if issue.get("user", {}).get("login") != BOT or "pull_request" in issue:
            continue
        match = re.match(re.escape(PREFIX) + r"([0-9a-f]+-(?:[0-9a-f]+|job)) (\d+) -->", issue.get("body") or "")
        if match:
            opened[match[1]] = (issue["number"], int(match[2]))
    changes = []
    for identity, (failed, name, step) in checks(workflow, jobs).items():
        existing = opened.get(identity)
        if failed and not existing:
            # Only trusted workflow labels and a numeric run link. No error text.
            label = re.sub(r"[^a-zA-Z0-9 /()._-]", "", name)[:48]
            title = step if not step.startswith("Run ") else "automated check"
            title = re.sub(r"[^a-zA-Z0-9 /()._-]", "", title)[:78]
            text = f"{PREFIX}{identity} {run} -->\n[First failed run](https://github.com/{repo}/actions/runs/{run})"
            text += "\n\nRepeat failures are grouped here. This closes when the same check passes."
            write("issues", {"title": f"EconHeatmap · {label} · {title}", "body": text,
                             "assignees": [repo.split("/")[0]]})
            changes.append("opened")
        elif not failed and existing and run >= existing[1]:
            write("issues/" + str(existing[0]), {"state": "closed", "state_reason": "completed"})
            changes.append("resolved")
    return changes


def api(repo, path, body=None):
    cmd = ["gh", "api", "repos/" + repo + "/" + path]
    if body is None:
        cmd += ["--paginate", "--slurp"]
    else:
        cmd += ["--method", "POST" if path == "issues" else "PATCH", "--input", "-"]
    for attempt in range(3):
        result = subprocess.run(cmd, input=json.dumps(body) if body else None,
                                stdout=subprocess.PIPE, text=True, timeout=45)
        if not result.returncode:
            return json.loads(result.stdout)
        # Never replay a possibly committed write.
        if body is not None or attempt == 2:
            raise RuntimeError("Could not synchronize GitHub incident state")
        time.sleep(2 ** attempt)


def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    run = int(os.environ["CHECKED_RUN"])
    issues = [i for page in api(repo, "issues?state=open&creator=github-actions%5Bbot%5D&per_page=100") for i in page]
    if not issues and os.environ["CHECKED_RESULT"] == "success":
        return
    jobs = [j for page in api(repo, f"actions/runs/{run}/jobs?per_page=100") for j in page["jobs"]]
    actions = reconcile(os.environ["CHECKED_WORKFLOW"], jobs, issues, run, repo,
                        lambda path, body: api(repo, path, body))
    print(f"Opened {actions.count('opened')}. Resolved {actions.count('resolved')}. No duplicate alerts.")


if __name__ == "__main__":
    main()
