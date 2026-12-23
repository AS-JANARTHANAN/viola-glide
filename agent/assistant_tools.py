"""Tools that need his laptop (files, projects, git, opening things), used by chat, calls and task workers.

They run on the laptop through laptop_daemon.py (devices.run_on_laptop) and say plainly when the laptop is
asleep, off or offline instead of failing silently. Project info is cached in Firestore (config/projects),
so "who owns the Acme repo?" is still answered, from the last scan, when the laptop is off.
Folders where he picked files before are remembered (config/places) and searched first next time.
"""

import re
import threading
from pathlib import Path

from store import firestore

import devices
from wa_tools import _me

# Set by a task worker (taskboard.Worker), so file-search pictures attach to that task.
CURRENT_TASK = threading.local()


LAPTOP_DOWN = "[LAPTOP_DOWN]"  # taskboard.Worker pauses the task until the laptop is back


def _offline(r: dict, what: str) -> str:
    down = r.get("offline") or r.get("interrupted")
    return (f"{LAPTOP_DOWN} Couldn't {what}: {r.get('error')}. Don't call it an error: ask him, in his language, "
            "'the user, laptop sleep-la irukku (or off / offline). Neenga open pannina apram pannavaa, illa vendaamaa?'. "
            "If he says do it later, call start_tasks with the request: it waits for the laptop and runs by itself."
            ) if down else f"Couldn't {what}: {r.get('error')}"


def _places() -> list[str]:
    return (_me().collection("config").document("places").get().to_dict() or {}).get("folders", [])


def _remember_place(path: str) -> None:
    folder = str(Path(path).parent)
    folders = [folder] + [f for f in _places() if f.lower() != folder.lower()]
    _me().collection("config").document("places").set({"folders": folders[:15]})


def find_files(what: str, kind: str = "", project: str = "", folder: str = "") -> str:
    """Find files or folders on his laptop, searching where it makes sense instead of the whole disk: inside the
    project he names (known projects: Claude Code, Antigravity, git), folders he picked from before, the usual
    folder for the file type (Downloads for PDFs/zips, Documents for Word/PPT), and only then wider.

    Args:
        what: Name or words in the file name, e.g. "pitch deck", "resume", "invoice march".
        kind: pdf, ppt, doc, excel, zip, image, video, apk, text, code, or "folder"; empty if any.
        project: Project name if he mentioned one (or the conversation is about one), e.g. "Acme".
        folder: A specific folder path if he gave one.
    """
    task_id = getattr(CURRENT_TASK, "id", "")
    r = devices.run_on_laptop("find_files", {"query": what, "kind": kind, "project": project, "folder": folder,
                                             "prefer": _places()[:5], "sheet": bool(task_id)}, timeout=60, task_id=task_id)
    if not r.get("ok"):
        return _offline(r, "search the laptop")
    found = r.get("candidates") or []
    _me().collection("config").document("last_files").set({"query": what, "candidates": found, "at": firestore.SERVER_TIMESTAMP})
    if task_id and r.get("sheet"):
        _me().collection("tasks").document(task_id).collection("proofs").add(
            {"kind": "image", "title": f"Files matching “{what}”", "image": r["sheet"], "at": firestore.SERVER_TIMESTAMP})
    where = " → ".join(r.get("searched", []))
    if not found:
        return f"No match for {what!r}. Searched: {where}."

    def size(b: int) -> str:
        return f"{b / 1048576:.1f} MB" if b >= 1048576 else f"{max(1, b // 1024)} KB" if b else "folder"

    lines = "\n".join(f"{c['n']}. {c['name']} | {c['folder']} | {size(c['size'])} | {c['modified_text']}"
                      + (f" | git {c['remote']}" if c.get("remote") else "") + f" | path: {c['path']}" for c in found)
    more = "" if len(found) == 1 else " Several match: let him choose (ask_sir with these as options, or ask on chat/call)."
    return f"Searched: {where}\n{lines}{more}"


def read_file(path: str, what_he_wants: str = "") -> str:
    """Read the text of a file on his laptop (PDF, Word, PowerPoint, text, code) to answer what he wants from it.

    Args:
        path: Full path from find_files.
        what_he_wants: What he wants to know from it, e.g. "the deadline", "summary".
    """
    r = devices.run_on_laptop("read_file", {"path": path}, timeout=60, task_id=getattr(CURRENT_TASK, "id", ""))
    if not r.get("ok"):
        return _offline(r, "read it")
    _remember_place(path)
    try:
        import file_service
        file_service.remember_read(r["name"],r["text"],getattr(CURRENT_TASK,"id",""))
    except Exception:
        pass  # optional indexing must not prevent an explicit read
    return (f"{r['name']} ({r['info']}){' [first part only]' if r.get('truncated') else ''}. "
            f"He wants: {what_he_wants or 'not said yet; ask him'}.\n---\n{r['text']}")


def open_file_on_laptop(path: str) -> str:
    """Open a file or folder on his laptop (in its normal app), only when he asks.

    Args:
        path: Full path from find_files.
    """
    r = devices.run_on_laptop("open_path", {"path": path}, timeout=30)
    if r.get("ok"):
        _remember_place(path)
        return f"Opened {Path(path).name} on his laptop."
    return _offline(r, "open it")


def _named() -> dict:
    return (_me().collection("config").document("named_places").get().to_dict() or {}).get("places", {})


def remember_laptop_place(name: str) -> str:
    """'Note this folder as X' / 'save this page as X': remember the folder or web page he has open on his laptop
    right now under a short name, so later 'open X' opens it.

    Args:
        name: The name he gave it, e.g. "resume folder", "acme docs".
    """
    name = name.strip()
    if not name:
        return "What name should I save it under?"
    r = devices.run_on_laptop("current_location", {}, timeout=20)
    if not r.get("ok"):
        return _offline(r, "see what's open")
    path, url = r.get("path") or "", r.get("url") or ""
    if not (path or url):
        return f"Nothing to save: {r.get('error') or 'no folder or web page is open in front'}. Ask him to open it first."
    places = _named()
    places[name.lower()] = {"name": name, "path": path, "url": url, "title": r.get("title", ""),
                            "at": firestore.SERVER_TIMESTAMP}
    _me().collection("config").document("named_places").set({"places": places})
    return f"Saved '{name}' -> {path or url}."


def open_laptop_place(name: str) -> str:
    """Open a folder or page he saved earlier with remember_laptop_place ('open my resume folder').

    Args:
        name: The saved name, as he says it.
    """
    places = _named()
    n = name.strip().lower()
    hit = places.get(n) or next((v for k, v in places.items() if n in k or k in n), None)
    if not hit:
        known = ", ".join(v["name"] for v in places.values()) or "none yet"
        return f"No saved place called '{name}'. Saved: {known}."
    if hit.get("path"):
        r = devices.run_on_laptop("open_path", {"path": hit["path"]}, timeout=30)
    else:
        r = devices.run_on_laptop("open_url", {"url": hit["url"]}, timeout=30)
    return f"Opened '{hit['name']}' on his laptop." if r.get("ok") else _offline(r, "open it")


def open_on_laptop(url: str) -> str:
    """Open a link (meeting, mail, website) in the browser on his laptop.

    Args:
        url: The full link, starting with https://.
    """
    if not url.startswith(("https://", "http://")):
        return "Only web links can be opened."
    r = devices.run_on_laptop("open_url", {"url": url}, timeout=30)
    return f"Opened {url} on his laptop." if r.get("ok") else _offline(r, "open it") + " Offer to open it on his phone (open_on_phone)."


def browser_history(site: str = "", query: str = "", days: int = 7, account: str = "") -> str:
    """What he opened in Chrome / Edge on his laptop: ChatGPT / Gemini / Claude chats (with their titles), Google
    searches, YouTube videos, or any page. Use for "naan ChatGPT-la enna kettaen?", "last week Google-la enna
    search panninaen?", "that Gemini chat about Firebase".

    Args:
        site: chatgpt, gemini, claude, google (his search words), youtube, or "" for any page.
        query: words to look for in titles / searches, "" for everything recent.
        days: how far back (1-90).
        account: only the browser profile of this account (a name like "Acme" or an email), "" for all.
    """
    r = devices.run_on_laptop("browser_history", {"site": site, "query": query, "days": days, "account": account,
                                                  "limit": 25}, timeout=60, task_id=getattr(CURRENT_TASK, "id", ""))
    if not r.get("ok"):
        return _offline(r, "check the browser history")
    items = r.get("items") or []
    if not items:
        return f"Nothing{' about ' + repr(query) if query else ''} in his {site or 'browser'} history for the last {days} days."
    return "\n".join(f"{i['at']} [{i['account']}] {i['title']} {i['url'] if site != 'google' else ''}".rstrip() for i in items)


def browser_accounts() -> str:
    """The browser profiles on his laptop: each is an account he's signed in to (his own, clients')."""
    r = devices.run_on_laptop("browser_profiles", {}, timeout=30)
    if not r.get("ok"):
        return _offline(r, "list the browser profiles")
    return "; ".join(f"{p['name']} ({p['email'] or 'not signed in'}, {p['browser']})" for p in r.get("profiles") or [])


def open_in_account(url: str, account: str) -> str:
    """Open a link on his laptop in the browser profile of a given account ("switch account"): e.g. Gmail or
    Google Ads as Acme, ChatGPT in his college account. Never types passwords: if the site asks him to sign in,
    tell him that's a step for him.

    Args:
        url: The full link, starting with https://.
        account: The profile name or email, e.g. "Acme", "user college".
    """
    r = devices.run_on_laptop("open_in_profile", {"url": url, "account": account}, timeout=30)
    if r.get("ok"):
        return f"Opened {url} in the {r.get('profile')} profile ({r.get('email') or 'no email'}, {r.get('browser')})."
    return r.get("error") if "AMBIGUOUS" in str(r.get("error")) or "No browser profile" in str(r.get("error")) else _offline(r, "open it")


def _registry() -> list[dict]:
    return (_me().collection("config").document("projects").get().to_dict() or {}).get("projects", [])


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def list_projects(name: str = "") -> str:
    """His project folders (from Claude Code, Antigravity and git), with where they are and their GitHub repo.

    Args:
        name: Part of a project name to filter, e.g. "acme"; empty for all.
    """
    n = _norm(name)
    ps = [p for p in _registry() if not n or n in _norm(p["name"]) or n in _norm(p["path"])]
    if not ps:
        return f"No known project matching {name!r}." if name else "No projects known yet (the laptop hasn't scanned)."
    return "\n".join(f"- {p['name']}: {p['path']}" + (f" (repo {p['remote']})" if p.get("remote") else " (not a git repo)")
                     for p in ps[:25])


def _owner(url: str) -> str:
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?$", url or "")
    return f"owner {m.group(1)}, repo {m.group(2)}" if m else url


def git_repo_info(project: str) -> str:
    """Which git repository a project folder is connected to, who owns it, its branch, last commit and
    uncommitted changes.

    Args:
        project: The project or folder name he said, e.g. "Acme", "viola".
    """
    r = devices.run_on_laptop("git_info", {"project": project}, timeout=45, task_id=getattr(CURRENT_TASK, "id", ""))
    if r.get("ok"):
        if not r.get("git"):
            return f"{r['project']} ({r['path']}) is not a git repository." + (
                f" Similar folders: {', '.join(r['others'])}" if r.get("others") else "")
        remotes = "; ".join(f"{name}: {url} ({_owner(url)})" for name, url in r.get("remotes", {}).items()) or "no remote (local only)"
        return (f"{r['project']} at {r['path']}: {remotes}. Branch {r.get('branch')}, last commit {r.get('last_commit')}, "
                f"{r.get('uncommitted_files', 0)} uncommitted file(s)."
                + (f" Other matching folders: {', '.join(r['others'])}" if r.get("others") else ""))
    # Laptop away: answer from the last scan.
    n = _norm(project)
    hits = [p for p in _registry() if n and (n == _norm(p["name"]) or n in _norm(p["name"]))]
    if hits:
        return ("The laptop isn't reachable right now, so from the last scan: "
                + "; ".join(f"{p['name']} ({p['path']}): " + (f"{p['remote']} ({_owner(p['remote'])})" if p.get("remote") else "no git remote")
                            for p in hits[:4]) + ".")
    return _offline(r, "check the project")
