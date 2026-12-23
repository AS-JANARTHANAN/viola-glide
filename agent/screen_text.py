"""Text in any field, the way a careful person edits it (laptop side of a takeover).

Typing ADDS at his cursor; what is already there stays. Replacing or deleting happens only when it was asked for. Every
change is remembered (field, text before and after) so "undo" puts back exactly that, also where the app has no undo of
its own, and never over something he wrote since. The memory lives in this process only, at most LIMIT changes, and is
dropped when the takeover ends: it is never logged, stored or sent.

Keystrokes are used wherever possible, so the app's own undo (Ctrl+Z) keeps working too.
"""
from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass, field

LIMIT = 30
EDITABLE = {50004, 50030, 50003, 50016, 50025, 50026, 50033}  # edit, document, combo, spinner, custom, group, pane
START, END = 0, 1
CHARACTER = 0
HOWS = ("insert", "append", "replace", "replace_all", "delete")


def norm(s: str) -> str:
    """The same text, whatever the app calls a line end or a space."""
    s = (s or "").replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ").replace("\ufeff", "").replace("\u200b", "")
    return s[:-1] if s.endswith("\n") else s


def splice(a: str, b: str) -> tuple[int, str, str]:
    """(position, removed, added) that turns a into b."""
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    j = 0
    while j < min(len(a), len(b)) - i and a[len(a) - 1 - j] == b[len(b) - 1 - j]:
        j += 1
    return i, a[i:len(a) - j], b[i:len(b) - j]


def flat(text: str) -> str:
    """Quotes and dashes as typed: Word turns "that's" into its own curly version, which is no mistake."""
    return text.translate(_CURLY)


_CURLY = {0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-", 0xA0: " "}


def spaced(before: str, text: str) -> str:
    """A space between his last word and the new one, when neither has it: "Dear team," + "hello"."""
    if before and text and text[0].isalnum() and (before[-1].isalnum() or before[-1] in ",.;:!?)"):
        return " " + text
    return text


@dataclass
class Change:
    """One thing that can be undone. Text: field + before/after. Anything else: how to go back and forth again."""
    what: str
    hwnd: int = 0
    control: object = field(repr=False, default=None)
    before: str = field(repr=False, default="")
    after: str = field(repr=False, default="")
    back: object = field(repr=False, default=None)
    forth: object = field(repr=False, default=None)


class Field:
    """One editable element: what it holds, where his cursor is, and selecting a part of it."""

    def __init__(self, control) -> None:
        self.c = control
        self.tp = self._get("GetTextPattern")
        self.vp = self._get("GetValuePattern")

    def _get(self, name):
        try:
            return getattr(self.c, name)() or None
        except Exception:  # noqa: BLE001
            return None

    @property
    def ok(self) -> bool:
        try:
            if self.vp is not None and self.vp.IsReadOnly:
                return False
            return self.vp is not None or self.tp is not None
        except Exception:  # noqa: BLE001
            return self.tp is not None

    def raw(self) -> str:
        if self.tp is not None:
            try:
                return self.tp.DocumentRange.GetText(-1) or ""
            except Exception:  # noqa: BLE001
                pass
        try:
            return self.vp.Value or ""
        except Exception:  # noqa: BLE001
            return ""

    def text(self) -> str:
        """What is in it. Chrome reports a hint like "Write a message" as text of an empty box: the value knows better."""
        raw = norm(self.raw())
        if self.vp is not None:
            try:
                v = norm(self.vp.Value or "")
                if not v.strip() or (self.tp is not None and "\n" not in raw and len(v) >= len(raw)):
                    return v
            except Exception:  # noqa: BLE001
                pass
        return raw

    def selection(self) -> tuple[int, int] | None:
        """(start, end) of his cursor or selection, counted in characters; None when the app doesn't tell."""
        if self.tp is None:
            return None
        try:
            sel = self.tp.GetSelection()
            if not sel:
                return None
            doc, out = self.tp.DocumentRange, []
            for edge in (START, END):
                part = doc.Clone()
                part.MoveEndpointByRange(END, sel[0], edge, waitTime=0)
                out.append(len((part.GetText(-1) or "").replace("\r\n", "\n").replace("\r", "\n")))
            return out[0], out[1]
        except Exception:  # noqa: BLE001
            return None

    def select(self, text: str, at: int, whole: str) -> bool:
        """Select this occurrence of text (the one at position `at` of `whole`)."""
        if self.tp is None or not text:
            return False
        try:
            nth, i = 0, whole.find(text)
            while 0 <= i < at:
                nth, i = nth + 1, whole.find(text, i + 1)
            rest = self.tp.DocumentRange.Clone()
            for k in range(nth + 1):
                hit = rest.FindText(text, False, False)
                if hit is None:
                    return self._select_at(text, at)
                if k == nth:
                    hit.Select(waitTime=0.03)
                    got = self.tp.GetSelection()
                    return bool(got) and norm(got[0].GetText(-1)) == norm(text) or self._select_at(text, at)
                rest.MoveEndpointByRange(START, hit, END, waitTime=0)
        except Exception:  # noqa: BLE001
            pass
        return False


    def _select_at(self, text: str, at: int) -> bool:
        """The same by counting characters: searching finds no line breaks in some apps (Word)."""
        try:
            doc = self.tp.DocumentRange
            hit = doc.Clone()
            hit.MoveEndpointByRange(END, doc, START, waitTime=0)
            hit.MoveEndpointByUnit(END, CHARACTER, at + len(text), waitTime=0)
            hit.MoveEndpointByUnit(START, CHARACTER, at, waitTime=0)
            if norm(hit.GetText(-1)) != norm(text):
                return False
            hit.Select(waitTime=0.03)
            got = self.tp.GetSelection()
            return bool(got) and norm(got[0].GetText(-1)) == norm(text)
        except Exception:  # noqa: BLE001
            return False


class Editor:
    """Edits on behalf of a Reader (laptop_screen.py), which brings the window, the safety checks and the keystrokes."""

    def __init__(self, reader, keys, send) -> None:
        self.r = reader
        self.keys = keys  # keys("{Ctrl}{End}")
        self.send = send  # send(text) -> bool: every character typed
        self.done: list[Change] = []
        self.undone: list[Change] = []

    def forget(self) -> None:
        self.done.clear()
        self.undone.clear()

    def remember(self, change: Change) -> None:
        self.done.append(change)
        self.undone.clear()
        del self.done[:-LIMIT]

    # --- where ---

    def has_keyboard(self, control) -> bool:
        try:
            # Not control.HasKeyboardFocus: a page's field says yes while the keys really go to the address bar.
            now = self.r.auto.GetFocusedControl()
            for _ in range(4):  # a rich editor: the focus sits on a part of it
                if now is None:
                    return False
                if self.r.auto.ControlsAreSame(now, control):
                    return True
                if now.ControlType == 50032 and self.r.qt_window():
                    return bool(control.HasKeyboardFocus)  # Qt names the window here, and only the field itself knows
                now = now.GetParentControl()
        except Exception:  # noqa: BLE001
            pass
        return False

    def cursor_field(self):
        """The field his cursor is in right now, or None."""
        try:
            c = self.r.auto.GetFocusedControl()
            if c is None or c.ControlType not in EDITABLE or getattr(c, "IsPassword", False):
                return None
            f = Field(c)
            return c if f.ok and (c.ControlType == 50004 or f.tp is not None) else None
        except Exception:  # noqa: BLE001
            return None

    def focus(self, control) -> tuple[bool, bool]:
        """(it has the keyboard now, it had it already). His cursor stays where it was if he was in it."""
        self.r.front()
        if self.has_keyboard(control):
            return True, True
        try:
            control.SetFocus()
        except Exception:  # noqa: BLE001
            pass
        for _ in range(6):
            if self.has_keyboard(control):
                return True, False
            time.sleep(0.03)
        b = control.BoundingRectangle
        if self.r._click(b.xcenter(), b.ycenter()):
            return False, False
        time.sleep(0.08)
        return self.has_keyboard(control), False

    # --- editing ---

    def edit(self, control, how: str, text: str, old: str = "") -> str | None:
        """None when the field now holds what was meant, else why not. Nothing he had is lost on the way."""
        f = Field(control)
        if not f.ok:
            return "Refused: that isn't a place to type in. Tap the field first, or pick another number."
        if how not in HOWS:
            return f"Refused: how is one of {', '.join(HOWS)}."
        before = f.text()
        if how in ("replace", "delete") and old:
            spot = self._find(before, old)
            if isinstance(spot, str):
                return spot
            at, old = spot
            want = before[:at] + (text if how == "replace" else "") + before[at + len(old):]
            return self._change(f, before, want, how)
        if how == "replace":
            sel = f.selection()
            if sel and sel[1] > sel[0]:
                return self._change(f, before, before[:sel[0]] + text + before[sel[1]:], how)
            return 'Refused: say which words to replace ("old"), or use replace_all.'
        if how == "delete":
            return 'Refused: say which words to delete ("old"), or use replace_all with empty text.'
        if how == "replace_all":
            return self._change(f, before, text, how)
        return self._add(f, before, text, how)

    @staticmethod
    def _find(before: str, old: str) -> tuple[int, str] | str:
        """Where the words are: exactly, else whatever the case. The last one when there are several."""
        at = before.rfind(old)
        if at < 0:
            at = before.lower().rfind(old.lower())
        if at < 0:
            return f'Refused: "{old[:40]}" isn\'t in that field, so nothing was changed.'
        return at, before[at:at + len(old)]

    def _add(self, f: Field, before: str, text: str, how: str) -> str | None:
        if self.r.mode == "background":  # no keyboard there: the whole value, with everything he had
            return self._set(f, before, before + spaced(before, text), how)
        here, was_in = self.focus(f.c)
        if not here:
            return "Refused: couldn't put the cursor into that field."
        sel = f.selection()
        # Coming into the field: where he left his cursor, else (never been in it, or all of it got selected) the end.
        fresh = not was_in and (sel is None or sel[0] == 0)
        if how == "append" or fresh:
            self.keys("{Ctrl}{End}")
            at = len(before)
        elif sel is None:
            at = None
        else:
            if sel[1] > sel[0]:  # he has something selected: keep it, go on behind it
                self.keys("{Right}")
            at = min(sel[1], len(before))
        text = spaced(before[:at] if at is not None else "", text)
        if not self.send(text):
            self._note(f, before, how)
            return "Stopped typing: the window in front changed or he stopped her."
        return self._check(f, before, None if at is None else before[:at] + text + before[at:], text, how)

    def _change(self, f: Field, before: str, want: str, how: str) -> str | None:
        """Turn before into want by touching only the part that differs."""
        if before == want:
            return None
        at, gone, new = splice(before, want)
        if self.r.mode == "background":
            return self._set(f, before, want, how)
        here, _was = self.focus(f.c)
        if not here:
            return "Refused: couldn't put the cursor into that field."
        if gone:
            if gone == before:
                self.keys("{Ctrl}a")
                sel = f.selection()
                picked = sel is None or sel[1] - sel[0] >= len(before.rstrip())
            else:
                picked = f.select(gone, at, before)
            if not picked:
                return self._set(f, before, want, how)
            if new:
                ok = self.send(new)
            else:
                self.keys("{Delete}")
                ok = True
        else:  # only something to add, at an exact place
            if how == "replace_all":  # it says it is empty; when that isn't true, the old text goes all the same
                self.keys("{Ctrl}a")
            elif at >= len(before):
                self.keys("{Ctrl}{End}")
            elif at == 0:
                self.keys("{Ctrl}{Home}")
            else:
                tail = before[max(0, at - 24):at]
                if not f.select(tail, at - len(tail), before):
                    return self._set(f, before, want, how)
                self.keys("{Right}")
            ok = self.send(new)
        if not ok:
            self._note(f, before, how)
            return "Stopped typing: the window in front changed or he stopped her."
        return self._check(f, before, want, new, how)

    def _set(self, f: Field, before: str, want: str, how: str) -> str | None:
        """The whole value at once, for fields that can't be edited in place."""
        try:
            f.vp.SetValue(want, waitTime=0)
        except Exception:  # noqa: BLE001
            return "Refused: this field can't be changed in place; nothing was touched."
        return self._check(f, before, want, want, how)

    def _note(self, f: Field, before: str, how: str) -> str:
        after = f.text()
        if after != before:
            self.remember(Change(how, self.r.target, f.c, before, after))
        return after

    def _check(self, f: Field, before: str, want: str | None, text: str, how: str) -> str | None:
        """Really there? The app may need a moment; the change is remembered whatever the result is."""
        after = before
        for _ in range(12):
            after = f.text()
            if after == want or (want is None and after != before):
                break
            time.sleep(0.04)
        if want is not None and self._mixed_up(before, after, text) and self.r.slower():
            at, gone, new = splice(after, want)  # only the part that came out wrong, with slower keys
            if gone and f.select(gone, at, after):
                self.send(new) if new else self.keys("{Delete}")
                for _ in range(12):
                    if f.text() == want:
                        break
                    time.sleep(0.04)
        after = self._note(f, before, how)
        if after == want or (want is None and text.strip() in after):
            return None
        if after == before:
            return "CHANGED NOTHING: the field still holds what it held before."
        if text.strip() and flat(text.strip()) in flat(after) and all(w in after for w in self._kept(before, want)):
            return None  # the app dressed it up (auto-correct, a list, a trailing line), nothing is missing
        return "The field doesn't hold what was meant now. Say undo to put it back."

    @staticmethod
    def _mixed_up(before: str, after: str, text: str) -> bool:
        """Her own words arrived wrong (not: the app corrected a capital or added something)."""
        if after == before or not text:
            return False
        _at, _gone, came = splice(before, after)
        same = sum((Counter(came.lower()) & Counter(text.lower())).values())
        return len(came) <= len(text) and same < 0.9 * len(text.strip())

    @staticmethod
    def _kept(before: str, want: str | None) -> list[str]:
        return [w for w in re.findall(r"\w{3,}", before) if want is None or w in want]

    def around(self, act) -> str | None:
        """Run something else that may change the field with the cursor (backspace, Ctrl+X...): undoable too."""
        c = self.cursor_field()
        f = Field(c) if c is not None else None
        before = f.text() if f else ""
        err = act()
        if f is not None and not err:
            time.sleep(0.06)
            try:
                self._note(f, before, "key")
            except Exception:  # noqa: BLE001
                pass
        return err

    # --- undo, redo ---

    def step(self, back: bool) -> str:
        """Undo (or redo) her last change. The answer starts with "Refused" when nothing was done."""
        src, dst = (self.done, self.undone) if back else (self.undone, self.done)
        word = "undo" if back else "redo"
        if not src:
            return f"Refused: there is nothing of mine to {word}."
        ch = src[-1]
        if ch.control is None:
            err = (ch.back if back else ch.forth)()
            if err:
                return f"Refused: {err}"
            dst.append(src.pop())
            return f"{word}: {ch.what}"
        was, goal = (ch.after, ch.before) if back else (ch.before, ch.after)
        f = Field(ch.control)
        try:
            now = f.text()
            _ = ch.control.ControlType
        except Exception:  # noqa: BLE001
            return "Refused: that field isn't on the screen any more."
        if now != was:  # he (or the app) changed it since: take back only her part, if it is still there as it was
            at, gone, new = splice(was, goal)
            if not gone or now.count(gone) != 1:
                return (f"Refused: the text was changed since, so I left it alone." if gone else
                        "Refused: the text was changed since, and I can't tell where the old words belong.")
            i = now.find(gone)
            goal = now[:i] + new + now[i + len(gone):]
        keep_done, keep_undone = list(self.done), list(self.undone)
        err = self._change(f, now, goal, word)
        self.done, self.undone = keep_done, keep_undone
        if err:
            return f"Refused: {err}"
        src = self.done if back else self.undone
        dst = self.undone if back else self.done
        ch = src.pop()
        dst.append(Change(ch.what, ch.hwnd, ch.control, goal if back else now, now if back else goal))
        return f"{word}: {ch.what}"
