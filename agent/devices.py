"""Which of the user's devices are up, and running work on the laptop.

Devices belong to his account, not the other way round: every device that signs in registers itself under
status/<space>/devices/<device id> with its kind ("laptop" / "phone"), name and model, and writes heartbeats:
- laptops: laptop_daemon.py (heartbeat every minute, sleep/shutdown notices, network quality).
- phones: the Viola app's WhatsAppListener.kt (network, battery, screen, every minute).
A new phone or laptop just appears; "his phone" means the phone he used most recently. Devices he removed in
the app (removed: true) are ignored.

A device that stopped writing is "unreachable"; what it said last (going to sleep, shutting down) tells why.
Work for the laptop goes through status/<topic>/jobs, which laptop_daemon.py picks up; run_on_laptop()
checks the laptop is up first, and notices if it goes away mid-job.
"""

import time
from datetime import datetime, timedelta, timezone

from store import firestore

from wa_tools import _me

HEARTBEAT_SECONDS = 60
STALE_AFTER = timedelta(seconds=HEARTBEAT_SECONDS * 2.5)
JOB_SILENT_AFTER = 30  # a running job reports progress every 5 s
KINDS = ("laptop", "phone")


def _all() -> dict[str, dict]:
    """Every registered device, by id. Docs from before ids were per device are named after their kind."""
    out = {}
    for d in _me().collection("devices").get():
        doc = d.to_dict() or {}
        if doc.get("removed"):
            continue
        doc.setdefault("kind", d.id if d.id in KINDS else "phone")
        out[d.id] = doc
    return out


def primary_phone() -> str:
    """The phone he chose as primary in the app (Settings → Devices), if any."""
    return (_me().collection("config").document("devices").get().to_dict() or {}).get("primary_phone", "")


def _pick(kind: str, docs: dict[str, dict] | None = None) -> tuple[str, dict]:
    """The device Viola means by "his laptop" / "his phone": for phones the one he chose as primary, else the one
    he used most recently."""
    docs = _all() if docs is None else docs
    if kind == "phone":
        pid = primary_phone()
        if pid in docs:
            return pid, docs[pid]
    mine = [(i, d) for i, d in docs.items() if d.get("kind") == kind]
    if not mine:
        return "", {}
    epoch = datetime(2000, 1, 1, tzinfo=timezone.utc)
    # Phones: the one he last had in his hand (screen on), not just the last to report in; an old phone left
    # on a charger still sends heartbeats.
    return max(mine, key=lambda x: (x[1].get("last_active") or epoch, x[1].get("last_seen") or epoch))


def _label(kind: str, d: dict) -> str:
    name = d.get("name") or d.get("model") or d.get("host") or ""
    return f"his {kind}" + (f" ({name})" if name else "")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ago(dt: datetime | None) -> str:
    if not dt:
        return "never"
    s = int((_now() - dt).total_seconds())
    if s < 90:
        return f"{s} s ago"
    if s < 5400:
        return f"{s // 60} min ago"
    if s < 172800:
        return f"{s // 3600} h {s % 3600 // 60} min ago"
    return f"{s // 86400} days ago"


def _local(dt: datetime | None) -> str:
    import tools

    return dt.astimezone(tools.IST).strftime("%I:%M %p, %d %b") if dt else "?"


def snapshot(name: str, doc: dict | None = None) -> dict:
    """The device's doc plus what we can conclude from it: reachable, and a state that accounts for silence.
    name: a kind ("laptop" / "phone": the most recent one) or a device id."""
    if doc is None:
        if name in KINDS:
            _, doc = _pick(name)
        else:
            doc = _me().collection("devices").document(name).get().to_dict() or {}
    d = dict(doc)
    seen = d.get("last_seen")
    d.setdefault("kind", name if name in KINDS else "phone")
    name = d["kind"]
    d["reachable"] = bool(seen) and _now() - seen < STALE_AFTER and d.get("state") not in ("sleeping", "off")
    if not seen:
        d["effective"] = "unknown (never reported)"
    elif d["reachable"]:
        d["effective"] = d.get("state", "on")
    elif d.get("state") == "sleeping":
        d["effective"] = f"sleeping since {_local(d.get('state_at') or seen)}"
    elif d.get("state") == "off":
        d["effective"] = f"shut down since {_local(d.get('state_at') or seen)}"
    elif name == "phone" and d.get("state") == "idle" and (d.get("network") or {}).get("quality") != "offline":
        # Android's battery saving (Doze) pauses the heartbeat with the screen off; calls and pushes still get through.
        d["effective"] = (f"screen off and quiet since {_local(seen)} (battery saving; calls and notifications "
                          "should still reach it)")
    else:
        # Stopped writing without saying why: no internet, battery died, app killed, or a sleep it couldn't announce.
        d["effective"] = f"unreachable (no signal since {_local(seen)}; offline, asleep or switched off)"
    return d


def describe(name: str, d: dict | None = None) -> str:
    d = d if d and "effective" in d else snapshot(name, d)
    if not d.get("last_seen") and not d.get("model") and not d.get("name"):
        return f"No {d['kind']} signed in to Viola yet."
    parts = [f"{_label(d['kind'], d)}{' [primary]' if d.get('primary') else ''}: {d['effective']}"]
    if d["reachable"]:
        net = d.get("network") or {}
        if net:
            q = net.get("quality", "")
            parts.append(f"internet {q}" + (f" ({net['type']})" if net.get("type") else "")
                         + (f", {net['latency_ms']} ms" if net.get("latency_ms") else ""))
        if d.get("idle_minutes") is not None and d.get("state") == "idle":
            parts.append(f"no input for {d['idle_minutes']} min")
        if d.get("battery") is not None:
            parts.append(f"battery {d['battery']}%{' charging' if d.get('charging') else ''}")
        if d.get("running_jobs"):
            parts.append(f"running: {', '.join(d['running_jobs'])}")
    parts.append(f"last heard {_ago(d.get('last_seen'))}")
    if d.get("last_event"):
        parts.append(f"last event: {d['last_event']}")
    return "; ".join(parts) + "."


def device_status(device: str = "") -> str:
    """Whether his laptop and phone are on, sleeping, shut down or offline, how good their internet is,
    battery, and what's running on them. Check this before doing anything that needs a device.

    Args:
        device: "laptop" or "phone"; empty for both.
    """
    docs = _all()
    kinds = [device.lower()] if device.lower() in KINDS else list(KINDS)
    lines = [describe(k, {**(_pick(k, docs)[1] or {"kind": k}), "primary": k == "phone" and _pick(k, docs)[0] == primary_phone()})
             for k in kinds]
    others = [d for i, d in docs.items() if i not in {_pick(k, docs)[0] for k in kinds} and d.get("kind") in kinds]
    if others:
        lines.append("Other devices on his account: " + ", ".join(_label(d["kind"], d) for d in others) + ".")
    return "\n".join(lines)


def is_up(name: str) -> tuple[bool, str]:
    d = snapshot(name)
    return d["reachable"], describe(name, d)


# --- Jobs on the laptop -------------------------------------------------------------------------

def _jobs():
    return _me().collection("jobs")


def run_on_laptop(action: str, args: dict | None = None, timeout: int = 90, task_id: str = "",
                  cancelled=lambda: False) -> dict:
    """Run one action on the laptop and wait for its result.
    Returns {"ok": True, ...result} or {"ok": False, "error": why} (laptop down, went away mid-job, timed out)."""
    laptop_id, doc = _pick("laptop")
    d = snapshot("laptop", doc or {"kind": "laptop"})
    if not d["reachable"]:
        return {"ok": False, "error": f"The laptop can't do this right now: {describe('laptop', d)}", "offline": True}
    # Addressed to that laptop, so an old laptop still signed in doesn't pick it up too.
    ref = _jobs().add({"action": action, "args": args or {}, "state": "queued", "task_id": task_id, "device": laptop_id,
                       "created": firestore.SERVER_TIMESTAMP})[1]
    start = time.time()
    while time.time() - start < timeout:
        time.sleep(1)
        if cancelled():
            ref.update({"state": "cancel"})
            return {"ok": False, "error": "Cancelled.", "cancelled": True}
        j = ref.get().to_dict() or {}
        if j.get("state") == "done":
            return {"ok": True, **(j.get("result") or {})}
        if j.get("state") == "failed":
            return {"ok": False, "error": j.get("error") or "failed on the laptop"}
        beat = j.get("progress_at")
        if j.get("state") == "running" and beat and (_now() - beat).total_seconds() > JOB_SILENT_AFTER:
            ref.update({"state": "interrupted"})
            _, now_state = is_up("laptop")
            return {"ok": False, "interrupted": True,
                    "error": f"The laptop stopped responding in the middle of this ({now_state}). Nothing was lost; it can be retried when the laptop is back."}
        if j.get("state") == "queued" and time.time() - start > 20:
            up, now_state = is_up("laptop")
            if not up:
                ref.update({"state": "interrupted"})
                return {"ok": False, "offline": True, "error": f"The laptop went away before starting this: {now_state}"}
    ref.update({"state": "interrupted"})
    return {"ok": False, "error": f"The laptop took longer than {timeout} s; stopped waiting."}
