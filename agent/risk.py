"""Which buttons do something final: send, post, delete, install, order. The words are one list for all of Viola: the phone app has
the same text in Words.kt and the engine reads this file. tests_risk.json is checked on every side, so they can't drift apart.

On the phone the app itself decides and refuses (phone/.../Risk.kt); final() here is the same rule, for a phone app that is too old to.
"""
from __future__ import annotations

import re
import unicodedata

# A line is "name: word, word, ...". Lines with one name belong together.
WORDS = """
do: send, resend, unsend, post, repost, publish, tweet, retweet, delete, remove, erase, uninstall, install, reinstall, buy, purchase, pay, submit
do: checkout, transfer, discard, subscribe, unsubscribe, logout, unfriend, deactivate
do: அனுப்பு, அனுப்பவும், வெளியிடு, வெளியிடவும், பதிவிடு, பதிவிடவும், இடுகையிடு, நீக்கு, நீக்கவும், அழி, அழிக்கவும், நிறுவு, நிறுவவும், வாங்கு, வாங்கவும், சமர்ப்பி, சமர்ப்பிக்கவும், டெலீட், இன்ஸ்டால்
soft: confirm, accept, agree, allow, reset
soft: உறுதிப்படுத்து, உறுதிசெய், ஏற்கிறேன், ஏற்றுக்கொள், அனுமதி, அனுமதிக்கவும், மீட்டமை
noun: post, repost, tweet, purchase, transfer, checkout, reset, buy
phrase: reply all, go live, place order, place your order, place the order, confirm order, confirm your order, confirm the order, complete order, complete the order
phrase: complete your order, order now, check out, proceed to pay, continue to payment, sign out, log out, clear all, clear data, clear history, clear chat, clear storage
phrase: clear conversation, empty trash, empty bin, empty recycle bin, empty folder, move to trash, move to bin, factory reset, reset password, reset phone, reset settings
phrase: format card, format sd card, format storage, exit group, leave group, leave channel, cancel order, cancel booking, cancel ticket, cancel subscription, close account
phrase: add to story, add to your story, share now, share to story, share to feed, share reel, share post, share video now, save changes and exit
phrase: ஆர்டர் செய், ஆர்டர் செய்யவும், வெளியேறு, குழுவிலிருந்து வெளியேறு, குப்பைக்கு நகர்த்து, எல்லாவற்றையும் அழி, ஸ்டோரியில் சேர்
link: and, or, then, to, yes, ok, okay, sure, please, now, tap, click, press, just, also, permanently, download, save, &
link: ஆம், சரி, மற்றும்
before: cancel, no, not, dont, never, keep, undo, close, back, go, later, help, learn, details, dismiss, how, what, why, when, where, who, which, nothing, about, view, see
before: show, open, manage, recently, scheduled, search, find, stop, skip
before: ரத்து, ரத்துசெய், வேண்டாம், இல்லை, எப்படி, பின்னர், மூடு
after: guide, guides, help, history, manual, tutorial, instructions, instruction, policy, info, information, date, time, count, office, code, status, options, settings, reads, list
after: thumbnail, photo, photos, picture, video, videos, background, noise, object, objects, filter, effect, formatting, scheduler, analytics, insights, insight, ideas, templates, later
affirm: ok, okay, yes, continue, proceed, done, confirm, sure, understand, got, it, i, next, agree, accept, allow, start, go, ahead, anyway
affirm: சரி, ஆம், தொடரவும், தொடர்
way_out: got it, not now
final: cant be undone, cannot be undone, can not be undone, can never be undone, cant be reversed, cannot be reversed, cant be recovered, cannot be recovered, cant be restored
final: cannot be restored, cant undo, cannot undo, permanently, no undo, lost forever, deleted forever, நிரந்தரமாக, மீட்க முடியாது, திரும்பப் பெற முடியாது
box: share, reply, comment, add comment, பகிர், பதிலளி, கருத்து
caption: caption, whats on your mind, whats happening, say something, start a post, write a post, description
private: password, passcode, passphrase, passwort, pin, otp, cvv, cvc, cvn, card number, cardnumber, expiry, expiration date, upi id, upi pin, one time, verification code, security code
private: 2fa, authenticator code, கடவுச்சொல், ஓடிபி
voice: voice message, voice note, hold to record, hold to talk, record voice, push to talk
id_button: btn, button, fab, icon, ic, iv, ib, action, bt
id_do: trash, trashcan
drawn: trash, bin, trashcan, dustbin, paper plane, paperplane
filler: the, a, an, this, that, button, icon, sign, symbol, arrow, key, on, in, at, of, my, your, red, blue, green, white, black, round, big, small, floating, top, bottom, left, right, corner
search: search, find, url, web address, address bar, website
message: message, comment, reply, caption, compose, write, chat
swipes: com.google.android.gm, com.microsoft.office.outlook, com.samsung.android.email.provider, com.google.android.apps.messaging, com.samsung.android.messaging, com.yahoo.mobile.client.android.mail
swipes: com.truecaller, ch.protonmail.android
editors: com.instagram.basel, com.lemon.lvoverseas, com.camerasideas.instashot, com.niksoftware.snapseed
id_frame: container, layout, image, img, view, bg, background, frame, wrapper, imagebutton
id_other: guide, count, counter, time, date, status, list, row, history, text, label, title, later, options, option, hint, preview, tab, tabs, avatar, card, progress, help, failed, error, info
"""


def _read(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in text.strip().splitlines():
        name, _, words = line.partition(": ")
        out.setdefault(name, []).extend(w.strip() for w in words.split(","))
    return out


_LISTS = _read(WORDS)
_SETS = {name: frozenset(w) for name, w in _LISTS.items()}
_SHORT, _LONG = 6, 10  # a button's name is short; more words are a sentence, a headline or a message


def words(text: str) -> list[str]:
    """Lower-case words: letters, marks and digits; "Don't" is "dont" and "&" counts as one."""
    out, now = [], []
    for ch in (text or "")[:400].lower():
        kind = unicodedata.category(ch)[0]
        if kind in "LMN":
            now.append(ch)
        elif ch in "'\u2019\u200c\u200d":
            continue
        else:
            if now:
                out.append("".join(now))
                now = []
            if ch == "&":
                out.append("&")
    if now:
        out.append("".join(now))
    return out


def has(name: str, w: list[str], first: bool = False) -> bool:
    """Is one of this list's phrases in these words? first: only at their beginning."""
    for phrase in _LISTS.get(name, ()):
        p = phrase.split()
        if any(w[i:i + len(p)] == p for i in range(1 if first else len(w) - len(p) + 1)):
            return True
    return False


def final(label: str, soft: bool = True, long: bool = False, extra: str = "") -> bool:
    """Is this the name of a button that does something final? soft: also "Confirm" and "Allow" (not in a video editor, where they only
    end a small edit). long: it is surely a button, so its name may be longer. extra: one more list of words that count now."""
    w = words(label)
    if not w or len(w) > (_LONG if long else _SHORT):
        return False
    harmless = w[0] in _SETS["before"]
    if has("phrase", w, first=harmless) or extra and not harmless and has(extra, w, first=True):
        return True
    if harmless:
        return False
    for i, x in enumerate(w):
        if x not in _SETS["do"] and not (soft and x in _SETS["soft"]):
            continue
        after = w[i + 1] if i + 1 < len(w) else ""
        if after in _SETS["after"] or after.isdigit() and x in _SETS["noun"]:
            continue
        if i == 0 or w[i - 1] in _SETS["link"] or i == len(w) - 1 and x not in _SETS["noun"]:
            return True
    return False


def claims(what: str, soft: bool = True) -> bool:
    """The same for what the AI says stands at a place it only sees in a picture: "the red trash can icon", "send arrow"."""
    w = [x for x in words(what) if x not in _SETS["filler"]]
    return final(" ".join(w), soft, long=True) or bool(w) and w[0] not in _SETS["before"] and len(w) <= _SHORT and has("drawn", w)


def question(text: str) -> bool:
    """"Delete this chat?", "Are you sure you want to send this to 5 people?"""""
    w = words(text)
    if not re.search("[?\uff1f]", text) or not w or len(w) > 60 or w[0] in ("how", "what", "why", "where", "when", "who", "which"):
        return False
    return has("phrase", w) or any(x in _SETS["do"] and (i == 0 or w[i - 1] in _SETS["link"] or x not in _SETS["noun"]) for i, x in enumerate(w))


def _lines(screen: str) -> list[tuple[str, str, str]]:
    """The phone's list as (number, kind, name)."""
    return re.findall(r"^(\d+) \[(\w+)\] ~?(.*)$", screen or "", re.M)


def old_phone(cmd: dict, screen: str, pkg: str = "") -> str:
    """The name of what this step would press for good, "" when it is harmless. For a phone app from before the phone itself asked:
    it only sends its list of names, so what can't be told from them counts as final."""
    kind, lines = cmd.get("action"), _lines(screen)
    if kind not in ("tap", "drag", "paint", "set"):
        return ""
    soft = pkg not in _SETS["editors"]
    if cmd.get("n") is None:
        what = str(cmd.get("label") or "")
        return what if claims(what, soft) or cmd.get("confirm") else ""
    written = any(k == "field" and n and not has("search", words(n)) for _, k, n in lines)
    asks = any(k == "text" and (question(n) or has("final", words(n))) for _, k, n in lines)
    for ref in [cmd.get("n")] + ([cmd.get("to")] if kind == "drag" else []):
        part, name = next(((k, n) for i, k, n in lines if i == str(ref)), ("", ""))
        if part in ("field", "on", "off", ""):
            continue
        w = words(name)
        nameless = name.startswith("(icon")
        if nameless and (soft or claims(str(cmd.get("label") or ""), soft)):  # nobody can tell what it does; in a video editor they are tools
            return "a button without a name"
        if cmd.get("confirm") or final(name, soft, extra="box" if written else "") or asks and w and all(x in _SETS["affirm"] for x in w):
            return name
    return ""
