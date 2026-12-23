"""Windows' own ears, offline: which commands count, and when.

    python test_hear_pc.py
"""
from __future__ import annotations


from hear_fakes import (check, finish, local, one, said)

done, _, _, pc = local(one, (42, said("command", "open Blender", 0.9)))
check("a clear command is done, with the program's full name", done == ["open Blender 5.2"] and pc.told == 1, (done, pc.told))
check("one said with an accent too", local(one, (42, said("command?", "open Blender", 0.41)))[0] == ["open Blender 5.2"])
check("a doubtful command is not", local(one, (42, said("command?", "open Blender", 0.26)))[0] == [])
check("nor is one that a film half says", local(one, (42, said("command", "open Blender", 0.6)), playing=True)[0] == [])
check("one short word has to be very clear", local(one, (42, said("command", "stop", 0.7)))[0] == [])
done, early, _, _ = local(one, (30, said("command", "open Chrome and ...", 0.8, False)), (46, said("free", "open crow and go to downloads", 0.7)))
check("the app opens during the sentence, and its name is right in the whole", early == ["open google chrome"] and done == ["open Google Chrome and go to downloads"], (early, done))
done, _, bar, _ = local(one, (46, said("free", "cars and it can't", 0.2)))
check("unclear speech is shown, never done", not done and bar.shown[-1] == "?cars and it can't", (done, bar.shown))
check("with a key the key writes free speech down", local(one, (46, said("free", "nonsense", 0.9)), keys=True)[0] == ["from the key"])
check("while a film plays its voices do nothing", local(one, (46, said("free", "we should go to the river", 0.9)), playing=True)[0] == [])

finish()
