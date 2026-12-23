"""The microphone in the bar, offline: a made-up sound, a made-up live line and a made-up bar.

    python test_hear.py
"""
from __future__ import annotations

import time
from unittest import mock

from hear_fakes import (apps, Bar, Bare, begins, brains, check, FakeModel, finish, goes_on, hear, in_turn, Line, no_mic, one, said as phrase, screen_agent,
                        screen_plan, Session, sound, stalls, take, twice, voice_model)

got, _, _, _ = take(sound((8.0, 0)))
check("a blocked microphone is named, not guessed", got == [("", hear.BLOCKED)], got)
got, _, _, _ = take(sound((8.0, 40)), words="Thank you.")
check("a quiet room sends nothing", got == [("", hear.NO_WORDS)], got)
got, _, _, _ = take(sound((0.5, 40), (0.1, 9000), (8.0, 40)), words="Thank you.")
check("one click of the mouse is not speech", got == [("", hear.NO_WORDS)], got)
got, _, _, _ = take(sound((0.4, 40), (1.0, 6000), (1.0, 40), (1.0, 6000), (1.2, 40)), words="scroll down")
check("without a live line each phrase is written down when it ends", got[:2] == [("scroll down", "")] * 2, got)


got, _, _, _ = take(no_mic)
check("no microphone: it says so", got == [("", hear.NO_MIC)], got)

with mock.patch.object(hear, "over", lambda text, quiet, still: quiet >= 0.3 and text.endswith(".")):
    line = Line(["Open", "Open the calculator", "Open the calculator and", "Open the calculator and multiply 12 by 12."], 5)
    got, early, bar, _ = take(sound((0.3, 40), (1.0, 6000), (1.0, 40)), line, go=False)
check("the app opens while the sentence goes on", early == ["open the calculator"], early)
check("the whole sentence is sent once", got == [("Open the calculator and multiply 12 by 12.", "")], got)
check("the words show while they are said", bar.shown[:2] == ["Open", "Open the calculator"], bar.shown)

got, bar = [], Bar()
t = hear.Take(bar, lambda *a: got.append(a), source=sound((3.0, 6000)), live=Line(["delete it"], 3))
time.sleep(0.04)
t.cancel()
time.sleep(0.2)
check("Esc forgets what was said", not got and bar.states[-1] == "ready", got)

for text, quiet, still, want in (("Chrome open பண்ணி", 0.9, 0.9, False), ("open chrome and", 1.0, 1.0, False), ("Go to downloads.", 0.35, 0.1, True),
                                 ("go to downloads", 0.35, 0.35, False), ("go to downloads", 0.8, 0.4, True), ("open chrome and", 1.7, 1.7, True)):
    check(f"finished? {text!r} after {quiet} s", hear.over(text, quiet, still) == want)
for text, want in (("Chrome open பண்ணி Downloads", "chrome open pannu"), ("Chrome ஓபன் பண்ணi Downloads-க்கு போ.", "chrome open pannu"), ("Open the Calculator and multiply", "open the calculator"),
                   ("youtube open panni", "youtube open pannu"), ("Open the Calculator", ""), ("don't open chrome and", ""), ("delete all files and", ""),
                   ("close chrome and", ""), ("send it and", "")):
    check(f"starts early? {text!r}", screen_plan.first_part(text) == want, screen_plan.first_part(text))
check("a Tamil command needs no model", screen_plan.instant("Chrome ஓபன் பண்ணு") == [{"action": "open_app", "app": "chrome"}])

# --- A spoken yes never approves anything ---
job = screen_agent.Job(rank=(0, 1), goal="mail", device="laptop")
job.waiting_kind, said, answered = "action", [], []
with mock.patch.object(screen_agent, "_asking", lambda: job), mock.patch.object(screen_agent, "_caption", lambda text, who="her": said.append(text)), \
        mock.patch.object(screen_agent, "_bar_answer", answered.append), mock.patch.dict(screen_agent._now, laptop=job):
    screen_agent._typed({"text": "yes", "spoken": True})
    check("a spoken yes is not an approval", not answered and said, said)
    screen_agent._typed({"text": "yes"})
    check("a typed yes is", answered and answered[0]["yes"])


# --- The whole sentence while its early part is still being done ---
early, queued, said = screen_agent.Job(rank=(0, 1), goal="open chrome", device="laptop", acts=[{"action": "open_app", "app": "chrome"}]), [], []
with mock.patch.dict(screen_agent._now, laptop=early), mock.patch.object(screen_agent, "_caption", lambda text, who="her", done=True: said.append((who, text))), \
        mock.patch.object(screen_agent._live_q, "put", queued.append), mock.patch.object(screen_agent, "live_laptop", lambda: True), mock.patch.object(screen_agent, "_board", lambda: None):
    screen_agent._typed({"text": "open chrome and go to downloads", "early": True})
    check("nothing starts early next to a running task", not queued)
    screen_agent._typed({"text": "Open Chrome and go to downloads", "spoken": True})
    check("the rest of the sentence waits its turn", [j.goal for j in queued] == ["Open Chrome and go to downloads"], queued)
    screen_agent._typed({"text": "Open Chrome.", "spoken": True})
    check("when the early part was all of it, nothing is done twice or said", len(queued) == 1 and not [t for who, t in said if who == "her"], said)


s = Session()
check("while a question is open a spoken yes does nothing, and it listens on", s._heard("yes", "", True) is True and not s.indicator.heard.called and s.indicator.caption.called)
s._typed = mock.Mock()
s._heard("no", "", True)
check("a spoken no does count", s._typed.call_args.args == ("no",))
s.asking = None
check("otherwise they go and it listens on", s._heard("open chrome", "", True) is True and s.indicator.heard.call_args.args == ("open chrome", True, True))


done, told, _ = goes_on(sound((25.0, 0), (1.0, 40), (1.0, 6000), (1.0, 40)), (538, phrase("command", "scroll down", 0.95)))
check("a microphone that is silent for long is told once, and it listens on", done == ["scroll down"] and told == [hear.BLOCKED], (done, told))
done, told, _ = goes_on(in_turn(stalls, one), (42, phrase("command", "scroll down", 0.95)))
check("headphones pulled out: it opens the next microphone", done == ["scroll down"] and not told, (done, told))
done, told, _ = goes_on(in_turn(no_mic, no_mic, no_mic, no_mic, one), (42, phrase("command", "scroll down", 0.95)))
check("no microphone at first: told once, and it listens when there is one", done == ["scroll down"] and told == [hear.NO_MIC], (done, told))
done, told, _ = goes_on(twice, keys=True, heard=[brains.Refused("groq: 429"), "scroll down"])
check("the key's limit costs one phrase, not the listening", done == ["scroll down"] and told == [hear.USED_UP], (done, told))
done, told, _ = goes_on(twice, keys=True, heard=[OSError("no network"), "scroll down"])
check("nor does a lost connection", done == ["scroll down"] and len(told) == 1, (done, told))
model, lines = FakeModel("Scroll down"), []
done, told, _ = goes_on(one, keys=True, heard=[brains.Refused("groq: 429")] * 3, live=lambda f: lines.append(1) or (voice_model.Line(f, model, apps) if len(lines) > 1 else None))
check("the model on this PC takes over that very phrase", done == ["Scroll down"] and not told, (done, told))


check("it listens after Start Glide, and after a typed task too", begins("", "1") and begins("open chrome", "1"))
check("not when Settings say no", not begins("", "0") and not begins("open chrome", "0"))
with mock.patch.object(hear, "Take") as made, mock.patch.object(hear, "can", lambda: True), mock.patch.object(voice_model, "writer", side_effect=OSError("broken")):
    b = Bare()
    b._mic("start")
    check("a model that can't start doesn't stop the listening", made.call_count == 1)
    b._mic("start")
    check("only one of them listens", made.return_value.cancel.called and made.call_count == 2)
    b.ended = True
    b._mic("start")
    check("nothing listens once Glide is off", made.call_count == 2)
bar = Bar()
old = hear.Take(bar, lambda *a: True, source=sound((9.0, 40)), stay=True)
time.sleep(0.05)
old.cancel(replaced=True)
time.sleep(0.2)
check("one that was put away doesn't write over the next one's Listening", bar.states[-1] == "on", bar.states[-3:])

finish()
