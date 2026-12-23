"""Pre-arm Eastern release windows independently of the just-in-time cron runs."""
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
import time
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
HORIZON = timedelta(hours=24)
CLOCK = "release-clock.yml"
PRICES = "update.yml"
LABOR = "update-labor.yml"
ACTIVITY = "update-spending.yml"
MARKETS = "update-financial-fiscal.yml"
CURVES = "update-chart-price-curves.yml"
PUBLIC = "update-genie-public.yml"
RECOVERY = "recover-dashboard-updates.yml"
# Primary windows and independent catch-up opportunities. Source calendars
# still decide which data are due. All existing cron entries remain active.
SLOTS = {
    "08:15": (LABOR,),
    "08:30": (PRICES, LABOR, ACTIVITY),
    "08:36": (MARKETS,),
    "08:45": (PRICES, LABOR, ACTIVITY),
    "08:52": (CURVES,),
    "09:15": (ACTIVITY, RECOVERY),
    "10:00": (PRICES, LABOR, ACTIVITY),
    "10:12": (PUBLIC,),
    "10:30": (RECOVERY,),
    "11:30": (ACTIVITY,),
    "12:45": (ACTIVITY,),
    "13:17": (PRICES, "update-pce-detail.yml"),
    "14:00": (ACTIVITY, PUBLIC),
    "16:47": (MARKETS,),
    "17:17": (PUBLIC,),
    "18:33": (CURVES,),
    "20:33": (CURVES,),
    "21:47": (MARKETS, RECOVERY),
}
COMPANIONS = {"ismi-webapp": "update-ismi.yml",
              "supply-demand-webapp": "update-supply-demand.yml"}


def slots(repo):
    if repo in COMPANIONS:
        return {clock: (COMPANIONS[repo],) for clock in ("08:30", "08:45", "10:00")}
    if repo != "data-dashboard":
        raise ValueError("Unrecognized repository")
    return SLOTS


def targets(repo, now):
    for day in (now.astimezone(EASTERN).date(), now.astimezone(EASTERN).date() + timedelta(days=1)):
        if day.weekday() >= 5:
            continue
        for slot in slots(repo):
            target = datetime.fromisoformat(f"{day}T{slot}").replace(tzinfo=EASTERN)
            delta = target.astimezone(timezone.utc) - now
            if -timedelta(minutes=8) <= delta <= HORIZON:
                yield target.strftime("%Y-%m-%d %H:%M")


def parse_target(repo, label):
    target = datetime.strptime(label, "%Y-%m-%d %H:%M").replace(tzinfo=EASTERN)
    if (target.strftime("%Y-%m-%d %H:%M") != label or target.weekday() >= 5
            or label[-5:] not in slots(repo)):
        raise ValueError("Invalid release slot")
    return target.astimezone(timezone.utc)


def delays(target, now):
    # Environment timers consume no runner while waiting. Reserve two minutes
    # for job startup and measure the remaining seconds again at the final step.
    remaining = (target - now).total_seconds()
    if remaining > HORIZON.total_seconds():
        raise ValueError("Release too far ahead")
    minutes = max(0, int(remaining // 60) - 2)
    result = {}
    for name, unit in (("blocks", 240), ("hours", 60), ("quarters", 15), ("minutes", 5)):
        count, minutes = divmod(minutes, unit)
        result[name] = f"release-wait-{unit*count}m" if count else ""
    return result


def runs(workflow):
    path = f"repos/{{owner}}/{{repo}}/actions/workflows/{workflow}/runs?branch=main&per_page=60"
    result = subprocess.check_output(["gh", "api", path], timeout=20)
    return json.loads(result)["workflow_runs"]


def covered(history, target):
    # A job launched before the release or a failed attempt cannot cover it.
    return any(datetime.fromisoformat(run["created_at"]) >= target
               and (run["status"] in ("queued", "in_progress", "waiting", "pending", "requested")
                    or run["conclusion"] == "success") for run in history)


def dispatch(workflow, **inputs):
    flags = [arg for key, value in inputs.items() for arg in ("-f", f"{key}={value}")]
    subprocess.run(["gh", "workflow", "run", workflow, "--ref", "main", *flags],
                   check=True, timeout=25)
    print("Dispatched", workflow, inputs, flush=True)


def arm(repo, now):
    upcoming = list(targets(repo, now))
    if not upcoming:
        return
    armed = {run["display_title"] for run in runs(CLOCK)
             if run["status"] != "completed" or run["conclusion"] == "success"}
    failed = []
    for label in upcoming:
        if f"Release {label} ET" not in armed:
            try:
                dispatch(CLOCK, slot=label)
            except (OSError, subprocess.SubprocessError):
                failed.append(label)
    if failed:
        raise RuntimeError(f"Could not arm {failed}")


def fire(repo, label):
    target = parse_target(repo, label)
    seconds = target.timestamp() - time.time()
    if seconds > 450:
        raise RuntimeError("Release timer did not wait. Check environment settings.")
    if seconds > 0:
        time.sleep(seconds)
    if time.time() < target.timestamp():
        raise RuntimeError("Early wake-up")
    if time.time() > target.timestamp() + 3600:
        raise RuntimeError("Release timer started over an hour late")
    failed = []
    for workflow in slots(repo)[label[-5:]]:
        try:
            if covered(runs(workflow), target):
                print("Already started after release:", workflow)
                continue
        except (OSError, ValueError, subprocess.SubprocessError):
            print("Unable to verify coverage. Requesting a refresh.")
        try:
            if repo in COMPANIONS:
                dispatch(workflow, mode="update", follow_calendar="true")
            else:
                dispatch(workflow)
        except (OSError, subprocess.SubprocessError):
            failed.append(workflow)
    if failed:
        raise RuntimeError(f"Could not start {failed}")


if __name__ == "__main__":
    owner, repo = os.environ["GITHUB_REPOSITORY"].split("/")
    if owner != "adamshap" or os.environ["GITHUB_REF"] != "refs/heads/main":
        raise SystemExit("Release clock is restricted to main")
    now = datetime.now(timezone.utc)
    label = os.environ.get("SLOT", "")
    if not label:
        arm(repo, now)
    elif os.environ.get("FIRE") == "true":
        fire(repo, label)
    else:
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            for name, timer in delays(parse_target(repo, label), now).items():
                print(f"{name}={timer}", file=out)
