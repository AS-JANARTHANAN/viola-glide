"""Glide's hand inside Blender: a checked script goes in through Blender's own Python console, and what it did is read back.

Blender draws its whole window itself, so nothing in it can be read or pressed by name. Its console is made for this:
one line starts the script, and the script's answer (printed text, an error with its line, what the scene holds now) comes
back in a file. A script may only touch the scene: no files, no programs, no internet, no settings.
"""
import ast
import json
import re
import tempfile
import time
import uuid
from pathlib import Path

KIT = Path(__file__).with_name("blender_kit.py")
IMPORTS = {"bpy", "bmesh", "math", "random", "mathutils", "colorsys", "itertools"}
NAMES = {"eval", "exec", "compile", "open", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr", "input", "breakpoint", "help", "exit", "quit"}
# parts of Blender that reach files, programs, the internet, the settings, or run text as code
PARTS = {"handlers", "timers", "driver_namespace", "utils", "libraries", "texts", "driver_add", "expression", "wm", "script", "text", "preferences", "extensions", "path",
         "filepath", "filepath_raw", "directory", "save", "save_render", "load", "write", "render_filepath", "export_scene", "import_scene", "export_mesh", "import_mesh", "export_anim",
         "import_anim", "file", "sound", "url_open", "msgbus", "console", "as_string", "as_module", "external_operation", "unpack", "pack", "online_access", "register_class", "base_path", "clipboard", "render_output"}
# the groups of Blender's own commands a script may call
OPS = {"mesh", "object", "curve", "curves", "surface", "armature", "pose", "anim", "action", "graph", "nla", "transform", "screen", "node", "material", "particle", "uv", "view3d",
       "geometry", "lattice", "mball", "sculpt", "rigidbody", "fluid", "cloth", "constraint", "collection", "outliner"}
LONGEST = 600.0
STARTS = 8.0  # a script says it has begun within this time, else it is typed again
LISTENS = 60  # seconds after a script in which Blender takes the next one directly, without its console

# What is really started: the script once, also when its line was typed twice, and then the receiver for the next ones.
GO = '''import os, time, bpy
def viola_go(on=%(on)r, me=%(id)r, body=%(body)r, next_=%(next)r):
    if os.path.exists(on) and open(on).read() == me:
        return
    exec(compile(open(body, encoding="utf-8").read(), "viola_body", "exec"), {"__name__": "viola_body"})
    until, seen = [time.time() + %(listens)d], [""]
    def listen():
        try:
            new = open(next_, encoding="utf-8").read()
        except OSError:
            new = ""
        if new and new != seen[0]:
            seen[0] = new
            w = bpy.context.window_manager.windows[0]
            area = next((a for a in w.screen.areas if a.type == "VIEW_3D"), w.screen.areas[0])
            with bpy.context.temp_override(window=w, screen=w.screen, area=area, region=next((r for r in area.regions if r.type == "WINDOW"), None)):
                exec(compile(open(body, encoding="utf-8").read(), "viola_body", "exec"), {"__name__": "viola_body"})
            until[0] = time.time() + %(listens)d
        return .04 if time.time() < until[0] else None
    bpy.app.timers.register(listen, first_interval=.04)
viola_go()
'''
_open: dict = {}  # which Blender window listens: {window: (its file for the next script, until when)}

WRAP = '''open(%(on)r, "w").write(%(id)r)
import bpy, sys, io, json, traceback, contextlib, types
out, answer = io.StringIO(), {"id": %(id)r, "error": ""}
try:
    kit = sys.modules.get("viola_kit")
    if kit is None or getattr(kit, "STAMP", "") != %(stamp)r:
        kit = types.ModuleType("viola_kit"); kit.STAMP = %(stamp)r
        exec(compile(open(%(kit)r, encoding="utf-8").read(), "viola_kit", "exec"), kit.__dict__)
        sys.modules["viola_kit"] = kit
    if bpy.context.screen and bpy.context.screen.is_animation_playing:
        bpy.ops.screen.animation_cancel(restore_frame=False)
    if bpy.context.active_object and bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.ed.undo_push(message="Before Viola")
    before = {o.name for o in bpy.context.scene.objects}
    with contextlib.redirect_stdout(out):
        exec(compile(open(%(code)r, encoding="utf-8").read(), "script", "exec"), dict(kit.__dict__, __name__="script"))
    if new := [o.name for o in bpy.context.scene.objects if o.name not in before]:
        kit.show_new(new)
    s = bpy.context.scene  # the number of this script, kept in the scene itself: undo takes it back too, so it proves the undo
    s["viola_step"] = max(int(x.get("viola_step", 0)) for x in bpy.data.scenes) + 1
    bpy.ops.ed.undo_push(message="Viola")
except BaseException as e:
    line = [f.lineno for f in traceback.extract_tb(e.__traceback__) if f.filename == "script"]
    answer["error"] = f"{type(e).__name__}: {e}"[:300] + (f" (line {line[-1]})" if line else "")
s = bpy.context.scene
o = [f"{x.name} ({x.type.lower()} at {', '.join(str(round(c, 1)) for c in x.location)})" for x in s.objects if not x.name.startswith(("Flame", "Stone"))]
answer["scene"] = f"{len(s.objects)} objects: {'; '.join(o[:14])}. Frame {s.frame_current} of {s.frame_start}-{s.frame_end}, {s.render.engine}, camera {s.camera.name if s.camera else 'none'}"
answer["out"] = out.getvalue()[-900:]
open(%(answer)r, "w", encoding="utf-8").write(json.dumps(answer))
'''

# Undo from inside, a moment after the console's own step: Blender joins several console lines into one step, so one ctrl+z
# takes back too little or too much. It goes on until the script's number is gone from the scene, and says whether it is.
STEP = '''open(%(on)r, "w").write(%(id)r)
import bpy, json
def viola_step():
    number = lambda: max(int(x.get("viola_step", 0)) for x in bpy.data.scenes)
    was, error = number(), ""
    try:
        w = bpy.context.window_manager.windows[0]
        for i in range(8):
            with bpy.context.temp_override(window=w, screen=w.screen, area=next(a for a in w.screen.areas if a.type in ("VIEW_3D", "CONSOLE"))):
                bpy.ops.ed.%(what)s()
            if number() != was:
                break
    except Exception as e:
        error = str(e)[:200]
    if number() == was:
        error = "Blender has nothing of Viola's to %(what)s. " + error
    s = bpy.context.scene
    s.frame_set(s.frame_current)  # Blender leaves a skeleton at rest after an undo
    open(%(answer)r, "w", encoding="utf-8").write(json.dumps({"id": %(id)r, "error": error, "scene": f"{len(s.objects)} objects: {', '.join(o.name for o in list(s.objects)[:14])}"}))
if bpy.context.screen and bpy.context.screen.is_animation_playing:
    bpy.ops.screen.animation_cancel(restore_frame=False)
bpy.app.timers.register(viola_step, first_interval=0.15)
'''


def check(code: str) -> str:
    """Why this script may not run, "" when it only works on the scene."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return f"the script has a mistake in line {e.lineno}: {e.msg}"
    groups = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr in OPS}
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            parts = {a.name for a in n.names if a.name in PARTS or a.name == "ops" or a.name.startswith("_")} if isinstance(n, ast.ImportFrom) else set()
            if bad := [x for x in names if x.split(".")[0] not in IMPORTS or set(x.split(".")[1:]) & PARTS] + sorted(parts):
                return f"import {bad[0]} isn't allowed: only {', '.join(sorted(IMPORTS))}"
        elif isinstance(n, ast.Name) and (n.id in NAMES or n.id.startswith("_") and n.id != "_"):
            return f"{n.id} isn't allowed in a scene script"
        elif isinstance(n, ast.Attribute) and (n.attr in PARTS or n.attr.startswith("_")):
            return f".{n.attr} isn't allowed: a script may only change the scene. For pictures and films call picture() or render_film()"
        elif isinstance(n, ast.Attribute) and n.attr == "ops" and id(n) not in groups:
            return "only commands for the scene are allowed, like bpy.ops.mesh or bpy.ops.object; for pictures and films call picture() or render_film()"
        elif isinstance(n, ast.keyword) and n.arg in PARTS:
            return f"{n.arg}= isn't allowed: a script may only change the scene"
        elif isinstance(n, ast.Match):
            return "match isn't allowed: use if"
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and "__" in n.value:
            return "names with __ aren't allowed"
    return ""


_STEP_NAMES = {"begin_creature": "Shaping the body", "add": "Adding", "reshape": "Changing its shape", "take_away": "Taking away", "castle": "Building the castle", "sky": "Changing the light",
               "camera": "Moving the camera", "camera_move": "Planning the camera", "motion": "Adding movement", "finish_creature": "Scales and skeleton", "rain": "Adding rain", "look_through": "Showing it"}


def spoken(code: str) -> tuple[str, str]:
    """A last line say("...") or say = "..." belongs beside the script, not in it: (the script without it, the sentence)."""
    try:
        body = ast.parse(code).body
    except SyntaxError:
        return code, ""
    last = body[-1] if len(body) > 1 else None
    if isinstance(last, ast.Assign) and isinstance(last.targets[0], ast.Name) and last.targets[0].id == "say":
        said = last.value
    elif isinstance(last, ast.Expr) and isinstance(last.value, ast.Call) and isinstance(last.value.func, ast.Name) and last.value.func.id == "say" and last.value.args:
        said = last.value.args[0]
    else:
        return code, ""
    if not (isinstance(said, ast.Constant) and isinstance(said.value, str)):
        return code, ""
    return "\n".join(ast.unparse(n) for n in body[:-1]), said.value


_WHOLE = {"dragon": "legs head horns wings spikes scales", "wyvern": "legs head horns wings spikes scales", "drake": "legs head horns spikes scales", "serpent": "head horns spikes scales"}
_PARTLY = re.compile(r"\b(?:only|just|first|start with|begin with|without|no|except|mattum|illaama?l?)\b|மட்டும்|இல்லாம", re.I)


def _missing(calls: list[ast.Call]) -> tuple[list[str], list[str]]:
    """The parts of a whole creature that the model forgot: those that belong before its own ones, and those after."""
    words = lambda c: [str(a.value) for a in c.args if isinstance(a, ast.Constant)]
    kind = next((w for c in calls if c.func.id == "begin_creature" for w in words(c)), "dragon")
    there = {w for c in calls if c.func.id in ("add", "take_away") for w in words(c)}
    gone = [p for p in _WHOLE.get(kind, "").split() if p not in there]
    return [p for p in gone if p in ("legs", "head")], [p for p in gone if p not in ("legs", "head")]


def steps(code: str, goal: str = "") -> list[tuple[str, str]]:
    """A script that builds a creature part by part, cut into its steps: (script, name). [] when it isn't one.
    A whole creature gets the parts the model forgot, unless the goal asks for only some."""
    try:
        body = ast.parse(code).body
    except SyntaxError:
        return []
    called = lambda n: n.value.func.id if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name) else ""
    body = [n for n in body if not isinstance(n, (ast.Import, ast.ImportFrom)) and called(n) not in ("say", "start_empty")]  # begin_creature does that itself
    calls = [n.value for n in body if called(n) in _STEP_NAMES]
    if len(calls) != len(body) or len(calls) < 2 or not any(c.func.id in ("begin_creature", "add") for c in calls):
        return []
    if calls[0].func.id == "begin_creature" and not _PARTLY.search(goal):
        early, late = _missing(calls)
        adds = lambda parts: [ast.parse(f"add({p!r})").body[0].value for p in parts]
        last = max((i for i, c in enumerate(calls) if c.func.id == "add"), default=0) + 1
        calls = [calls[0], *adds(early), *calls[1:last], *adds(late), *calls[last:]]
    out = []
    for c in calls:
        what = ", ".join(str(a.value) for a in c.args if isinstance(a, ast.Constant)) if c.func.id in ("add", "take_away") else ""
        out.append((ast.unparse(c), f"{_STEP_NAMES[c.func.id]} {what}".strip()[:32]))
    return out


_WIPE = re.compile(r"\b(?:delete|remove|clear|erase|empty|start over|from scratch|replace|get rid|new (?:file|scene)|azhi\w*|thook\w*|eduthu\w*|neekk?u\w*)\b|அழி|நீக்|எடுத்து|தூக்கு", re.I)


def wipes(code: str, goal: str) -> str:
    """Why this script may not delete, "" when it deletes nothing or the user asked for it. What is in the file is the user's work."""
    if _WIPE.search(goal):
        return ""
    try:
        nodes = list(ast.walk(ast.parse(code)))
    except SyntaxError:
        return ""
    for n in nodes:
        if isinstance(n, ast.Attribute) and (n.attr in ("delete", "batch_remove", "read_homefile") or n.attr == "remove" and isinstance(n.value, ast.Attribute)
                                             and n.value.attr in ("objects", "collections", "scenes", "meshes", "curves", "armatures")):
            return "it deletes objects and the user didn't ask for that. Leave them; start_empty() takes away only Blender's untouched start cube"
    return ""


def _plain(path: Path) -> str:
    """The path as it can be typed on any keyboard: short names when it has other letters than a-z."""
    text = str(path)
    if not text.isascii():
        import ctypes

        buf = ctypes.create_unicode_buffer(600)
        if ctypes.windll.kernel32.GetShortPathNameW(text, buf, 600):
            text = buf.value
    return text.replace("\\", "/")


def prepare(code: str, folder: Path | None = None) -> tuple[str, Path, str]:
    """Writes the script (or "undo" / "redo") for Blender: (the line for its console, the file its answer comes in, its id)."""
    folder = Path(folder or tempfile.gettempdir())
    cid, start, body, script, answer = uuid.uuid4().hex[:8], folder / "viola_go.py", folder / "viola_body.py", folder / "viola_scene.py", folder / "viola_answer.json"
    answer.unlink(missing_ok=True)
    for old in folder.glob("viola_next_*.txt"):
        old.unlink(missing_ok=True)
    start.write_text(GO % {"id": cid, "on": str(folder / "viola_on.txt"), "body": str(body), "next": str(folder / f"viola_next_{cid}.txt"), "listens": LISTENS}, encoding="utf-8")
    if code in ("undo", "redo"):
        body.write_text(STEP % {"id": cid, "what": code, "answer": str(answer), "on": str(folder / "viola_on.txt")}, encoding="utf-8")
        return f'exec(open("{_plain(start)}").read())', answer, cid
    script.write_text(code, encoding="utf-8")
    stamp = str(int(KIT.stat().st_mtime))
    body.write_text(WRAP % {"id": cid, "stamp": stamp, "kit": str(KIT), "code": str(script), "answer": str(answer), "on": str(folder / "viola_on.txt")}, encoding="utf-8")
    return f'exec(open("{_plain(start)}").read())', answer, cid


def _is(path: Path, cid: str) -> bool:
    """Has this very script started?"""
    try:
        return path.read_text(encoding="utf-8") == cid
    except OSError:
        return False


def answer_of(path: Path, cid: str) -> dict | None:
    """What came back, None while Blender is still working."""
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
        return got if got.get("id") == cid else None
    except (OSError, ValueError):
        return None


def told(got: dict) -> str:
    """The answer as one line for the next decision."""
    said = " ".join((got.get("out") or "").split())
    return (f"it printed: {said}. " if said else "") + f"The scene now: {got.get('scene', '')}"


def listens(window) -> bool:
    """Does this Blender take the next script directly, also when another window is in front?"""
    return time.time() < _open.get(window, (None, 0))[1]


def _hand_over(window, path: Path, cid: str) -> bool:
    """Gives the prepared script to a Blender that still listens; False when it has to be typed."""
    file, until = _open.get(window, (None, 0))
    if time.time() > until:
        return False
    file.write_text(cid, encoding="utf-8")
    end = time.time() + 2.0
    while time.time() < end:
        if _is(path.with_name("viola_on.txt"), cid):
            file.unlink(missing_ok=True)
            return True
        time.sleep(0.02)
    file.unlink(missing_ok=True)
    time.sleep(0.05)
    _open.pop(window, None)
    return _is(path.with_name("viola_on.txt"), cid)


def run(code: str, type_line, stopped=lambda: False, most: float = LONGEST, window=0) -> tuple[str | None, str]:
    """Runs a script, or "undo" / "redo" of one: (error or None, what is true now). type_line(line) puts one line into Blender's console and starts it."""
    if code not in ("undo", "redo") and (why := check(code)):
        return f"Refused: {why}", ""
    line, path, cid = prepare(code)
    direct = _hand_over(window, path, cid)
    if not direct and (err := type_line(line)):
        return err, ""
    end, started, tries = time.time() + most, direct, 1
    slow = time.time() + STARTS
    while time.time() < end:
        started = started or _is(path.with_name("viola_on.txt"), cid)
        if not started and time.time() > slow:  # the line went somewhere else, or was glued to an old one
            if tries == 2:
                return "Blender's console didn't take the script. Is a menu or a question open in Blender?", ""
            if err := type_line(line):
                return err, ""
            tries, slow = 2, time.time() + STARTS
        if got := answer_of(path, cid):
            _open[window] = (_open[window][0] if direct else path.with_name(f"viola_next_{cid}.txt"), time.time() + LISTENS - 5)
            return (f"{'' if code in ('undo', 'redo') else 'the script stopped: '}{got['error']}" if got.get("error") else None), told(got)
        if stopped():
            return "Stopped by the user; Blender may still be finishing the last script.", ""
        time.sleep(0.05)
    return "Blender didn't answer in time.", ""
