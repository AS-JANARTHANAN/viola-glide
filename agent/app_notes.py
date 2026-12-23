"""How the quick hands do it in some big programs: a few lines each, checked in the program itself.

They are given to the model next to the screen while it works in that program, so one shortcut does what would be five
drags. A line belongs here only after it was tried; the program's own menus show the current shortcuts.
"""
from __future__ import annotations

import re
import unicodedata

# DaVinci Resolve 21.2 on Windows with its standard keyboard layout (tried 23 Dec 2026)
RESOLVE = (
    "shift+4 opens the Edit page, where all of this works",
    "Clips to the timeline: tap one in the Media Pool, for all of them then ctrl+a, then shift+f12 (append to the end; a timeline "
    "is made by itself). Never drag them one by one",
    "Exact time: key = then type the timecode without n (5 seconds in = 01000500, the timeline starts at 01:00:00:00), then key "
    "enter. Never drag the playhead. home = start, down / up = next / previous cut",
    "ctrl+b cuts at the playhead; shift+v selects the clip under it; shift+backspace deletes what is selected and closes the gap, "
    "backspace leaves the gap",
    "Take out a part: go to its start, ctrl+b, go to its end, ctrl+b, go into the middle, shift+v, shift+backspace: one reply",
    "Transitions: click a clip on the timeline, ctrl+a, ctrl+t puts one on every cut and fades on both ends. If it asks about clips "
    "that are too short: Trim Clips",
    "Title over the video: drag Text+ (Effects, Titles) to the empty strip right above the first video track, x at the playhead. "
    "Then click the new title clip and write in the big text field of the Inspector with replace_all",
    "A number in the Inspector (Zoom, Position, Opacity): set",
)

# Its Color page, the way a colorist works: every correction on a node of its own, small amounts (tried 23 Dec 2026)
RESOLVE_ALWAYS = (  # true on every page
    "Pages: key shift+4 = Edit, which is what people call the timeline; key shift+6 = Color, the color tab or color node",
    "Playing: key k stops, key l plays, key home goes to the start. Play from the beginning = k, home, l. Never space: it does the opposite when it already plays",
    'Clip number 1, 2, ... or "the first clip" is on the Color page: {"action":"clip","to":1}; from another page key shift+6 and then this, in one reply',
)
RESOLVE_COLOR = (
    "shift+6 opens the Color page; it works on the clip with the orange frame (click a thumbnail to change it). Leave the playhead where it is",
    "You do what a colorist would do for a plain wish: one new node for each correction, gentle, and never touch what wasn't asked. "
    "Send the whole chain in one reply, the boxes by name with set values (their panel opens by itself), and done as its last action when "
    "it ends with a set",
    "Whole picture (too dark, flat or grey log footage, warmer, more colour): on the first node set values in Color Wheels: "
    "Gamma Y +=0.04 for brighter, Gain Y +=0.1 for highlights; log footage: Contrast 1.45, Pivot 0.41, Saturation 68; warmer Temp 300, "
    "cooler Temp -300; Lift Y -0.02 for deeper blacks",
    'More light on the face, one reply: key alt+c (new node with a soft circle); {"action":"set","at":"face","values":{"Gamma Y":0.05,'
    '"Gain Y":1.25}} finds the face, puts the circle on it and lights it; done',
    'Light from a side, one reply: key alt+c; {"action":"set","at":"face right","values":{"Gain Y":1.25,"Temp":350}} (or "face left": the '
    "side of the picture it comes from; a lamp or the sun is warm); done",
    'A look described like a job for an editor (warm light on the left of the face, the right side dark, cinematic): YOU are the colorist. Look '
    'at the picture first: how is it lit, where does its light come from, day or night, what skin? Every number is your decision for this picture; the ones '
    'here only show the form and a usual size. The page is open, start at once; one reply, each correction on its own node. "light" is how bright the face, '
    'or that side of it, shall be in percent: Glide measures '
    'the skin and finds the Gain itself. {"action":"set","values":{"Contrast":1.45,"Pivot":0.41,"Saturation":68},"light":36} (the base; Contrast '
    'and Pivot only for log or flat footage), then the '
    'dark side: key alt+c, {"action":"set","at":"face right","values":{"Temp":-120},"light":18} (low key 10, soft 26; the lit side adds some later), last the lit side: key alt+c, '
    '{"action":"set","at":"face left","values":{"Temp":260},"light":46}. Not done yet: look at the '
    "picture and the measured numbers. Is it what was asked, is the skin natural, nothing burnt (brightest parts under 88%), does no bright spot or halo show beside the head, "
    "is black dark (2 to 6%)? If not, correct on the node that is wrong, then done: "
    "one sentence on what you made. Left and right are the picture's, unless he says his own",
    'One other thing in the picture (sky, shirt, product): the same with "at":[x,y], its middle in the picture you see, and values Size, Soft 1',
    "Only when asked to follow a moving face: with the circle's node selected tap ~Transport First, then key ctrl+t",
    'Vignette, glow, blur and other Resolve FX: {"action":"effect","name":"Vignette"} puts it on a node of its own and checks it; done. '
    "Only this action adds effects, never drag them. Its boxes (Vignette: Size, Softness; smaller Size is darker) with set values; a size "
    "said right after adding it means the effect's Size",
    "A bit more or less: the same node again with += or -=, no new node",
    'Another clip: {"action":"clip","to":3} (the number over its thumbnail, -1 = the last). Its whole look on others: '
    '{"action":"copy_grade","to":"a-roll"} (every clip with a person\'s face), "b-roll" (the others), "all" or [1,4]; from the open clip or '
    '"from":2; done. Only the selected node: tap name "Color > Append Node to Selected Clips"',
    "A new node, nothing else said: alt+s. ctrl+d turns the node off and on to compare, ctrl+z takes back",
)
_COLOUR = re.compile(r"colou?r|grad(?:e|ing)|\bnode|vignette|\blight|bright|\bdark|exposure|contrast|satura|warm|cool(?:er)?\b|cinematic|\blog\b|"
                     r"\bskin|\bface|shadow|highlight|\blook\b|velich|veli?cham|iruttu|mugam|mogam|moonji|வெளிச்ச|இருட்ட|முக|மூஞ்சி|கலர்|லைட்|டார்க்|"
                     r"நோட்|பிரைட்|ஃபேஸ்|பேஸ்|வார்ம்|சினிமாட்டிக்", re.I)

# Tried with Blender 5.2: everything goes through one script action
BLENDER = (
    'Everything in Blender is done with {"action":"script","text":"python"}: it runs inside Blender and tells you what the scene holds now. Never press keys or click there. '
    'One script does the whole wish, all its calls together; bpy, math, random, mathutils are there. Always add "say":"what to tell the user when it worked, one short English sentence": the task is then '
    "finished by itself. Leave say out only when you must read what it prints first. Never send the same script twice",
    "Ready functions, call them by name, no import: dragon_scene(seconds=8, vertical=True, mood='storm') builds the WHOLE detailed dragon on a castle tower with camera and motions at once (takes half a "
    "minute); use it for a quick wish for a dragon when none is there",
    "a dragon, drake (no wings) or serpent STEP BY STEP or of the user's own design: ONE script with ALL the steps, each call on its own line, nothing else in it; Viola shows them one after the other: "
    "begin_creature('dragon', neck=1.3, colour=(r,g,b))\\nadd('legs')\\nadd('head')\\nadd('horns', horns=1.3)\\nadd('wings')\\nadd('spikes')\\nadd('scales')\\ncastle()\\ncamera('hero'). "
    "Last line finish_creature() (8 seconds) only when the user wants it finished or moving; finish_creature(.6) (25 seconds) before a film is saved. A dragon has all these parts; leave one out only when the user doesn't want it. You are the designer: choose sizes and colours that suit the wish",
    "to change the creature: reshape(neck = its length, tail = its length, neck_thick, tail_thick, chest, legs, head, horns, spikes, wings, scales: 1 is normal, 1.3 is 30 % more, very long is 1.8; colour, belly, wing_colour, horn_colour, eyes = (r,g,b) 0 to 1); "
    "only the values that change; take_away('horns') removes a part",
    "a dragon file made by somebody else: camera, camera_move, motion (breathe look roar snap flap spread), sky, play, picture, render_film work on it too and leave its own animation alone; about() prints its cameras, "
    "moments and motions; go_to('name of a moment' or frame); use_camera(2); camera('original') puts its camera back; own_renderer() before its final film; its fire is its own",
    "camera(view) with 'hero' 'face' 'eye' 'low' 'wide' 'front' 'side' 'back' 'high' 'claws'; to change the present camera: camera(None, closer=.2, higher=1, right=1, lens=50) "
    "(minus = farther, lower, left); a journey: camera_move([(1,'eye'),(80,'face'),(192,'hero')])",
    "motion(name, start, end, strength, speed) with breathe look roar flap spread tail prowl fire snap rocks; they add up; stop_motion(name); slower = speed .5, gentler = strength .5 (say the same name again to change it), for the whole film leave start and end out; motions() lists what moves",
    "asked for ideas or suggestions: script ideas() without say, then done with the 3 best as a short numbered list for the user to choose from; build none of them yet",
    "sky('storm'|'dawn'|'night'|'fire'); film(seconds, vertical, fps, quality 'draft'|'good'|'best'); show_bones(True) shows the skeleton, show_bones(False) hides it; play() starts or stops playing",
    "picture('name') saves a picture and render_film('name') starts the mp4 in Videos/Viola (it goes on by itself for minutes: say that it has started); only when the user asks to save, render or export",
    "one plain shape is plain bpy: bpy.ops.mesh.primitive_uv_sphere_add(location=(3,0,0)); film moment: bpy.context.scene.frame_set(120)",
    "any other thing is built from many parts at its real size in metres with these: block(name, (x,y,z), material, at=middle, bevel=.02); lathe(name, [(radius,height),...], material, at) for everything round "
    "(cup: bottom, foot, stem, bowl, rim, then down inside again); wood() metal(colour, rough) for gold by default, glass() paint(colour, rough) stone_material(); last studio(warm=True or False, size=width, "
    "at=middle): floor, light, camera. Give every material call its own name=. Example: start_empty(); w = wood(); block('Top',(1.6,.9,.06),w,(0,0,.75)); lathe('Cup',[(0,0),(.05,0),(.045,.012),(.012,.03),"
    "(.012,.07),(.04,.1),(.05,.17),(.046,.17),(.036,.105),(0,.085)],metal(),(0,0,.78)); studio(True,1.6,(0,0,.6))",
    "never delete anything unless the user asks for it; start_empty() only removes Blender's own start cube",
)

NOTES = {"resolve.exe": RESOLVE, "blender.exe": BLENDER}

# From the makers' own lists of default keys (read 23 Dec 2026), not tried by Glide: the screen decides when it looks different
_PREMIERE = (
    "play or stop: space; undo ctrl+z; import ctrl+i; export ctrl+m; new sequence ctrl+n",
    "shift+3 goes to the Timeline (do this before editing keys), shift+1 Project, shift+4 Program Monitor, shift+5 Effect Controls, shift+7 Effects (search there, "
    "double-click puts it on the selected clip)",
    "cut at the playhead ctrl+k, on all tracks ctrl+shift+k; ripple delete alt+backspace; extend the selected cut to the playhead e; speed ctrl+r; on/off shift+e",
    "video transition ctrl+d, audio transition ctrl+shift+d, default ones on the selection shift+d; text ctrl+t",
    "snap s; mark in i, out o; marker m; next caption ctrl+alt+down; = and - zoom the timeline; insert , overwrite .",
    "nudge the clip alt+left/right (shift: five frames); slip ctrl+alt+left/right; slide alt+, and alt+.",
)
MANUAL = {
    "adobe premiere pro.exe": _PREMIERE, "adobe premiere.exe": _PREMIERE,
    "afterfx.exe": (
        "new composition ctrl+n, its settings ctrl+k; import ctrl+i; add the footage to the composition ctrl+/; undo ctrl+z; preview space",
        "new solid ctrl+y, adjustment layer ctrl+alt+y, null ctrl+alt+shift+y; text tool ctrl+t; shapes and masks q; pen g; selection tool v",
        "on the selected layer: p position, s scale, r rotation, t opacity, a anchor point, u what has keyframes, e effects, m mask path",
        "split ctrl+shift+d; duplicate ctrl+d; precompose ctrl+shift+c; trim its start alt+[ or end alt+]; move its start [ or end ] to the playhead",
        "easy ease f9; Effects & Presets ctrl+5 (search there, double-click puts it on the layer); Effect Controls f3; one frame ctrl+left/right; start home, end end",
        "add to the render queue ctrl+shift+/; work area start b, end n",
    ),
}
_ON_COLOR = re.compile(r"\[check, on\] ~Color Panel")


# Said while editing, over and over: one key each, so no model is asked. k always stops and l plays from a standstill; space
# would do the opposite of what was said whenever the video is already playing.
_STOP = [{"action": "key", "keys": "k"}]
_PLAY = [*_STOP, {"action": "key", "keys": "l"}]
_FROM_START = [*_STOP, {"action": "key", "keys": "home"}, {"action": "key", "keys": "l"}]
_PAGE = r"(?:please )?(?:go |switch |take me )?(?:back )?(?:in)?(?:to )?(?:the )?"
_DO = r"(?: ?(?:pannu|panu|pannunga|pannuda|podu|பண்ணு|பண்ணுங்க|பண்ணுடா|போடு))"  # "do", as it is said and as it is written down
_GO = r"(?: ?(?:page|tab|பேஜ்|பேஜு|டேப்))?(?: ?(?:ku|kku|kitta|க்கு|உக்கு|னுக்கு|ஜுக்கு|ருக்கு))? ?(?:po|poo|ponga|poda|vaa|போ|போங்க|போடா|வா)"
_START = r"(?:first|start|starting|mudhal|modhal|muthal|aarambathu|arambathu|முதல்|ஆரம்பத்து|ஃபர்ஸ்ட்|ஸ்டார்ட்டிங்)(?: ?(?:la|le|lla|ல|ல்ல|லே))?(?: ?(?:irundhu|irunthu|la irundhu|இருந்து))"
_PLAYED = r"(?:play|continue|resume|ப்ளே|பிளே|பிளேய்|கன்டினியூ)"
SAID = {"resolve.exe": (
    (r"(?:please )?(?:stop|pause|stop it|pause it|(?:stop|pause) (?:the )?(?:video|playback|playing))", _STOP),
    (rf"(?:video(?:va|vai)? )?(?:(?:stop|pause|ஸ்டாப்|பாஸ்|பாஸ்){_DO}|ஸ்டாப்|niruthu|niruththu|nippaatu|நிறுத்து|நிறுத்துங்க|நிப்பாட்டு)", _STOP),
    (r"(?:please )?(?:play|keep playing|continue playing|resume|play it|play (?:the )?(?:video|timeline))", _PLAY),
    (rf"(?:video(?:va|vai)? |thirumba |marubadiyum |திரும்ப |மறுபடியும் )?(?:{_PLAYED}{_DO}|ப்ளே|பிளே)", _PLAY),
    (r"(?:please )?play (?:it |the video |the timeline )?(?:from|at) (?:the )?(?:beginning|start)", _FROM_START),
    (rf"{_START} {_PLAYED}{_DO}", _FROM_START),
    (_PAGE + r"(?:timeline|edit (?:page|tab))", [{"action": "key", "keys": "shift+4"}]),
    (rf"(?:thirumba |திரும்ப )?(?:timeline|edit|டைம்லைன்|டைம்லைனு|டைம்லை|எடிட்){_GO}", [{"action": "key", "keys": "shift+4"}]),
    (_PAGE + r"colou?r (?:page|tab|no[dt]e)", [{"action": "key", "keys": "shift+6"}]),
    (rf"(?:thirumba |திரும்ப )?(?:colou?r(?: grading)?|கலர்|கலரு|கல){_GO}", [{"action": "key", "keys": "shift+6"}]),
)}


# The same on the Color page only: there these mean one thing too. A number said in the command goes where N stands.
_A = r"(?:(?:please|can you|could you|now|ok|okay) )*"
_NEW = r"(?:oru |ஒரு )?(?:pudhu |puthu |new |புது |புதிய |நியூ )?"
_MAKE = rf"(?:{_DO}| ?(?:create|add|கிரியேட்|ஆட்|ஆடு){_DO}?)"
SAID_COLOR = {"resolve.exe": (
    (_A + r"(?:create|add|make|insert) (?:a |an |another |one more )?(?:new |empty )?node", [{"action": "key", "keys": "alt+s"}]),
    (rf"{_NEW}(?:node|நோட்|நோடு){_MAKE}", [{"action": "key", "keys": "alt+s"}]),
    (_A + r"(?:add|put|apply|create) (?:a |the )?vignette(?: effect)?", [{"action": "effect", "name": "Vignette"}]),
    (rf"{_NEW}(?:vignette|விக்னெட்|விக்னெட்டு|வின்யெட்)(?: effect)?{_MAKE}", [{"action": "effect", "name": "Vignette"}]),
    (_A + r"(?:go (?:back )?to|open|select) (?:the )?clip (?:number )?(\d{1,2})", [{"action": "clip", "to": "N"}]),
    (rf"(?:clip|கிளிப்|க்ளிப்) ?(\d{{1,2}}){_GO}", [{"action": "clip", "to": "N"}]),
    (_A + r"(?:apply|copy|put) (?:this|the) (?:same )?(?:colou?r|look|grade|vignette)(?: grade)?(?: and (?:this |the )?(?:vignette|colou?r|look|grade))? (?:to|on|onto) "
     r"(?:all (?:of )?)?(?:the |my )?a roll(?: clips?)?", [{"action": "copy_grade", "to": "a-roll"}]),
    (_A + r"(?:apply|copy|put) (?:this|the) (?:same )?(?:colou?r|look|grade|vignette)(?: grade)?(?: and (?:this |the )?(?:vignette|colou?r|look|grade))? (?:to|on|onto) "
     r"(?:all (?:of )?(?:the |my )?(?:other )?clips|every clip|all clips)", [{"action": "copy_grade", "to": "all"}]),
)}


# Blender: the camera and playing, said over and over while directing
_CAM = r"(?:please |now |ok |okay )*(?:move |bring |put |take |make |set )?(?:the )?(?:camera|cam|கேமரா|கேமராவ|கேமராவை)(?: angle)?(?:va|vai| ah| a)? ?"
_BIT = r"(?: ?(?:a (?:little|bit)(?: bit)?|a little more|little|bit|konjam|innum konjam|கொஞ்சம்|இன்னும் கொஞ்சம்))? ?"
_THERE = r"(?: ?(?:please|podu|pannu|vai|vei|po|kondu po|kondu vaa|vaa|poda|போ|வை|பண்ணு|கொண்டு வா|கொண்டு போ|வா))?"
_MOVES = ((r"closer|nearer|in|kitta|kita|pakkathula|கிட்ட|பக்கத்துல", "closer=.2", "closer"), (r"farther|further(?: away)?|away|back|out|thalli|dhoorama|thooram|தள்ளி|தூரமா", "closer=-.25", "farther away"),
          (r"lower|down|keela|kizha|கீழ|கீழே", "higher=-1.6", "lower"), (r"higher|up|mela|மேல|மேலே", "higher=1.6", "higher"),
          (r"(?:to the )?left|idathu pakkam|இடது பக்கம்", "right=-2", "more to the left"), (r"(?:to the )?right|valathu pakkam|வலது பக்கம்", "right=2", "more to the right"))
_script = lambda code, say: [{"action": "script", "text": code, "say": say}]
SAID["blender.exe"] = (
    *((rf"{_CAM}{_BIT}(?:{words}){_BIT}{_THERE}", _script(f"camera(None, {what}); look_through()", f"The camera is {now}.")) for words, what, now in _MOVES),
    (r"(?:please )?(?:play|stop|pause|play it|stop it|play (?:the )?(?:film|animation|video)|play pannu|niruthu|நிறுத்து|ப்ளே பண்ணு)", [{"action": "key", "keys": "space"}]),
    (r"(?:please )?(?:show|show me) (?:the )?(?:bones|skeleton|rig)", _script("show_bones(True)", "That is its skeleton.")),
    (r"(?:please )?hide (?:the )?(?:bones|skeleton|rig)", _script("show_bones(False)", "The skeleton is hidden.")),
)


_SIZE = re.compile(r"(?:make|set|change|put) (?:the |its |a )?size (?:to |as |at )?(\d?\.\d+|1)|size(?:ah| ah|a| a)? (\d?\.\d+|1) ?(?:aakku|akku|ah? (?:maathu|mathu|vai)|maathu|vai|ஆக்கு)")


def quick(app: str, goal: str, screen: str = "") -> list[dict] | None:
    """The actions for a short command that means one thing in this program ("keep playing"), or None."""
    # not \W: that would tear the vowel signs off Tamil letters
    said = " ".join("".join(" " if unicodedata.category(c)[0] in "PSC" else c for c in goal.lower()).split())
    app = (app or "").lower().strip()
    for words, acts in (*SAID.get(app, ()), *(SAID_COLOR.get(app, ()) if _ON_COLOR.search(screen or "") else ())):
        if m := re.fullmatch(words, said):
            return [{k: int(m[1]) if v == "N" else v for k, v in a.items()} for a in acts]
    if app == "resolve.exe" and "[number] Size = " in (screen or "") and "Anamorphism" in screen and (m := _SIZE.fullmatch(goal.strip().rstrip(".!").lower())):
        return [{"action": "set", "name": "Size", "value": m[1] or m[2]}]  # the vignette just added: its panel is open
    return None


def at_once(app: str, goal: str) -> list[dict] | None:
    """The keys of a short command that mean the same wherever one is in this program (play, stop, another page)."""
    acts = quick(app, goal)
    return acts if acts and all(a["action"] == "key" for a in acts) else None


def by_eye(app: str, goal: str) -> bool:
    """Light and colour are judged on the picture: a list of names doesn't show where the face is."""
    return (app or "").lower().strip() == "resolve.exe" and bool(_COLOUR.search(goal))


def brief(app: str, goal: str) -> bool:
    """A look described like a job for an editor ("warm light on the left, the right side dark"), not one small wish?"""
    return by_eye(app, goal) and len(goal.split()) >= 9 and len(_COLOUR.findall(goal)) >= 3


# A creature of the user's own design, or built before their eyes: never the ready-made scene.
_OWN = re.compile(r"step[ -]?by[ -]?step|\bsteps?\b|one by one|from scratch|part by part|onnu onna|ovvoru|ஒவ்வொ|படிப்படி|\b(?:green|blue|red|black|white|gold\w*|purple|yellow|orange|silver|pink|brown|"
                  r"pachai|neela|sivappu|karuppu|vellai)\b|பச்சை|நீல|சிவப்பு|கருப்பு|வெள்ளை|தங்க|\b(?:long|short|big|small|tiny|huge|thick|thin|no|without)\w* (?:\w+ )?(?:neck|tail|horns?|wings?|head|legs|spikes|scales)\b|\b(?:drake|serpent|sea)\b", re.I)
_CREATURE = re.compile(r"dragon|drake|wyvern|serpent|creature|டிராகன்|ட்ராகன்", re.I)


def own_design(goal: str) -> bool:
    """Is a creature wished for that has to be built as described, not the ready-made one?"""
    return bool(_CREATURE.search(goal) and _OWN.search(goal))


def blender_no(goal: str, act: dict) -> str:
    """Why this action is wrong in Blender, "" when it is fine."""
    if act.get("action") == "key" and re.search(r"f\d", str(act.get("keys") or ""), re.I):
        return "that key opens another editor over the scene; a script goes in by itself, just send it"
    if act.get("action") == "unlock":
        return "Blender is open to you: send the script now"
    if act.get("action") == "script" and "dragon_scene" in str(act.get("text") or "") and own_design(goal):
        return "dragon_scene is always the same dark dragon; this wish needs begin_creature, add, castle, camera, one call on each line"
    return ""


def astray(app: str, goal: str, act: dict) -> bool:
    """Would this key leave the very clip whose light or colour is being changed?"""
    return by_eye(app, goal) and act.get("action") == "key" and str(act.get("keys")).lower() in ("home", "end", "up", "down") and \
        not re.search(r"\b(?:start|beginning|first|last|next|previous|end)\b|clip \d", goal, re.I)


def manual(app: str) -> list[str]:
    """What the maker's manual says about the keys of a program, [] when there is nothing here about it."""
    return list(MANUAL.get((app or "").lower().strip(), ()))


def _blender(goal: str) -> tuple[str, ...]:
    """The notes for Blender; without the ready-made dragon scene when the user describes one."""
    return tuple("Ready functions, call them by name, no import" if "dragon_scene(seconds" in x else x for x in BLENDER) if own_design(goal) else BLENDER


def ahead(goal: str) -> list[str]:
    """The notes for Blender when the wish names it but it isn't in front yet: the plan must not start with keys."""
    return ['Blender isn\'t in front: first {"action":"open_app","app":"blender"}, and in the same answer the script', *_blender(goal)] if re.search(r"\bblender\b|பிளெண்டர்|ப்ளெண்டர்", goal, re.I) else []


_CUTS = ("The playhead stands still in the middle and the timeline slides under it: drag the timeline left to go later, right to go earlier. The clips are only drawn: look, "
         "then tap a clip by position; its tools (Split, Speed, Volume, Animation, Delete) then show in the row at the bottom, more of them further right. Split cuts at the "
         "playhead. A clip's ends are trimmed by dragging its handles, by position")
_SNAPSEED = ("Tools at the bottom opens the list of tools. A tool stays open until you tap Apply (keeps it) or Cancel: change everything that belongs to it, tap Apply, "
             "then open the next tool. The whole picture: Tune image (brightness, contrast, saturation, warmth), White balance (temperature, tint), Colour (each hue by itself). "
             "Crop: tap Crop, then an upright shape such as 3:4 or 4:5 for a portrait (Portrait is another tool, it doesn't crop), look, drag the frame's corners or the picture "
             "until the person is in the middle with a little room above the head, tap Apply. "
             "One place, such as a face: Selective, look, tap that place on the picture, then set the slider; Adjust above the slider changes what it sets. One side or an area: "
             "Brush, choose what it does (Temperature, Exposure, Saturation, Dodge & Burn) and its strength (Temperature: +10 warm, -10 cool, 0 erases), look, then paint over the "
             "area; paint again for more. Warm on one side and cool on the other: paint one side, change the value, paint the other side. The left and right are those of the picture as you see it. "
             "\"Hues less\" or colours less means less saturation. Never Export or save unless it is asked for. A wish with several parts is done only when each part was applied")
PHONE = {**dict.fromkeys(("com.lemon.lvoverseas", "com.instagram.basel", "com.camerasideas.instashot"), _CUTS),  # CapCut, Edits, InShot
         "com.niksoftware.snapseed": _SNAPSEED}


def on_phone(pkg: str | None) -> str:
    """What is good to know in this phone app, as a line for the model, or ""."""
    return f"\nIn this app (from memory; what you see decides): {PHONE[pkg]}" if pkg in PHONE else ""


def of(app: str, goal: str = "", screen: str = "") -> list[str]:
    """The notes for a program ("resolve.exe"), [] when there are none; those for its Color page when the goal or the page asks."""
    app = (app or "").lower().strip()
    notes = NOTES.get(app, ())
    if app == "resolve.exe" and (_COLOUR.search(goal) or _ON_COLOR.search(screen)):
        notes = (*RESOLVE_COLOR, *(() if _COLOUR.search(goal) else notes))
    if app == "resolve.exe":
        notes = (*RESOLVE_ALWAYS, *notes)
    if app == "blender.exe":
        notes = _blender(goal)
    return list(notes)
