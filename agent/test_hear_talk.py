"""Talk, films and the speech model on this PC, offline: what is a command and what is not.

    python test_hear_talk.py
"""
from __future__ import annotations

from unittest import mock

from hear_fakes import (apps, brains, check, finish, hear, local, one, over_film, own, said, shut, sound, two, voice_model)

for heard, does in (("Add a vignette.", 1), ("ஸ்டாப் பண்ணு", 1), ("நிறுத்து.", 1), ("We went to the river that day.", 0), ("Electronics are cheap here.", 0), ("", 0)):
    got = over_film(heard)
    check(f"said over a film, with a key: {heard or '(nothing)'}", got == ([heard] if does else []), got)
check("the free limit over a film doesn't stop the listening", over_film(brains.Refused("429")) == [])
check("but a clear command still counts", local(one, (42, said("command", "scroll down", 0.95)), playing=True)[0] == ["scroll down"])
check("a late answer about one phrase is not taken for the next", local(two, (42, said("command", "open Blender", 0.9)), (58, said("free", "a blender", 0.7)), (82, said("command", "scroll down", 0.9)))[0]
      == ["open Blender 5.2", "scroll down"])
check("it listens on after a long time without a word", local(sound((25.0, 40), (1.0, 6000), (1.0, 40)), (518, said("command", "scroll down", 0.95)))[0] == ["scroll down"])

check("everyday words need more than a doubtful match", local(one, (42, said("command", "redo that", 0.5)))[0] == [])
check("closing everything else waits for another name", local(sound((1.0, 40), (1.0, 6000), (0.8, 40), (0.6, 6000), (3.5, 40)), shut)[0] == [])
check("and is done when none follows", local(one, shut)[0] == ["close everything except Google Chrome"], local(one, shut)[0])

for text in ("Add a cross dissolve between the two clips", "Please open Chrome and go to downloads", "Can you make it brighter?", "undo that", "stop", "Now cut the clip at 5 seconds",
             "Close everything except Chrome and Claude", "Create a dragon with big wings in Blender"):
    check(f"a command: {text}", hear.meant(text))
for text in ("Thank you", "Okay", "Yeah", "I think we should have lunch around one today", "Did you see the match yesterday, it was really good", "Noniku office ku veran, amakita solo",
             "The door is over there", "He told me to open it later on"):
    check(f"only talk: {text}", not hear.meant(text))
check("a pause before another name to keep", not hear.over("Close everything except Chrome", 1.0, 0, True) and hear.over("Close everything except Chrome", 1.5, 0, True))
check("a clear command is taken sooner than a sentence", hear.over("undo that", 0.5, 0, True) and not hear.over("Make the sky blue", 0.5, 0, True) and hear.over("Make the sky blue", 1.0, 0, True))
for heard, right in (("OpenDabincy Resolve", "Open DaVinci Resolve"), ("Open Dave and Sci Resolve", "Open DaVinci Resolve"), ("Open Google Chrome", "Open Google Chrome"),
                     ("Add a cross dissolve between the two clips", "Add a cross dissolve between the two clips"), ("Close everything except Chrome. And Claude", "Close everything except Chrome and Claude")):
    check(f"names: {heard}", voice_model.right_names(heard, apps) == right, voice_model.right_names(heard, apps))


done, early, _ = own(one, "Open", "Open Chrome and", "Open Chrome and go to downloads.")
check("a sentence comes whole, its first part already while it is said", done == ["Open Chrome and go to downloads"] and early, (done, early))
done, _, bar = own(one, "We went there yesterday evening")
check("talk in the room is shown, not done", not done and bar.shown[-1].startswith("?We went"), (done, bar.shown))
check("a noise is nothing", own(one, "Thank you")[0] == [])
check("nor is a long noise", own(sound((1.0, 40), (9.0, 6000), (2.0, 40)), "")[0] == [])
with mock.patch.object(voice_model, "there", lambda: True), mock.patch.object(voice_model, "Writer", lambda: mock.Mock(dead=True)) as _:
    tries = [voice_model.writer() is not None for _n in range(6)]
check("a model that won't run is given up", tries == [True, True, True, False, False, False], tries)

finish()
