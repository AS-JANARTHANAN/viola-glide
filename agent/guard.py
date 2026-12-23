"""Two checks that never depend on a model: commands that are too dangerous to type, and keys that must not be written down.

dangerous(text): what a command line would do that nobody can take back ("" = nothing found). Glide types into a terminal only
after the user unlocked it, and even then never these: the user can type them. It reads how a line starts, so a sentence that
only mentions a command is fine. It lowers the risk, it is no wall: a shell has endless ways to hide a command.
clean(text): the same text with keys, tokens and passwords hidden, for the log and for what goes to a model.
"""
from __future__ import annotations

import re
import unicodedata

import redact

MOST = 6000  # characters looked at: more than anybody types at once

# Where a command can start: at the beginning, after ; & | ( { or a new line, or after words that start another one.
_BEFORE = r"(?:(?:sudo|doas|start|call|nohup|time|exec|env|cmd /[ck]|(?:powershell|pwsh|bash|sh|zsh|wsl)(?: -\w+(?: bypass| hidden)?)*|&|\.) +)"
_START = rf"(?:^|[;&|({{\n]) *{_BEFORE}{{0,4}}(?:[\w.~:%$-]*[\\/]){{0,12}}"
_FETCH = r"(?:iwr|irm|curl|wget|invoke-webrequest|invoke-restmethod)"
_SHELLS = r"(?:iex|invoke-expression|sh|bash|zsh|python3?|node|perl|cmd|powershell|pwsh)"
RULES = tuple((re.compile(rx, re.M), why) for rx, why in (
    (_START + r"(?:format(?: +/\S+)* +[a-z]:|diskpart\b|mkfs|clear-disk|initialize-disk|format-volume|remove-partition|cipher +/w|dd +.*\bof=/dev/)", "wipes a drive"),
    (_START + r"(?:vssadmin +delete|wbadmin +delete|reagentc +/disable|bcdedit +/(?:set|delete|import))", "removes Windows' backups or its start settings"),
    (_START + r"(?:reg +delete|remove-item(?:property)? .*\bhk(?:lm|cu|cr)\b)", "deletes from the Windows registry"),
    (_START + r"(?:(?:set|add|remove)-mppreference\b|set-netfirewallprofile\b.*\bfalse\b|netsh +advfirewall\b.*\boff\b|"
              r"set-executionpolicy +(?:-executionpolicy +)?(?:unrestricted|bypass)\b(?!.*process))", "changes a protection of Windows"),
    (rf"\b{_FETCH}\b[^\n|]*\| *(?:sudo +)?{_SHELLS}\b|\b(?:iex|invoke-expression)\b[^\n]*(?:\b{_FETCH}\b|https?:)", "runs a program straight from the internet"),
    (r"\b(?:powershell|pwsh)\b[^\n]* -e(?:nc?|ncodedcommand|c)? +[a-z0-9+/=]{16,}", "hides what it does"),
    (_START + r"(?:net +user +.*/(?:add|delete)|net +localgroup +administrators\b|(?:new|remove)-localuser\b|add-localgroupmember\b)", "changes who may use this PC"),
    (_START + r"git +(?:-\S+ +\S+ +){0,3}(?:reset +.*--hard|clean +.*-\w*f|push +(?:.* )?(?:--force(?!-)|-\w*f\b))", "throws away work in git for good"),
    (r"\bdrop +(?:database|schema|table)\b", "deletes a database"),
    (r"--dangerously-(?:skip-permissions|bypass-approvals\S*)|\b(?:codex|gemini)\b[^\n]* --yolo\b", "starts another agent without its questions"),
))
_DELETE = re.compile(_START + r"(rm|rmdir|rd|del|erase|ri|remove-item) +([^;&|\n]*)", re.M)
_DEEP = re.compile(r"(?:^| )(?:-\w*r\w*|--recursive|/s)(?= |$)")  # a folder with everything in it
_FLAG = re.compile(r"-|/\w$")
# Folders that a tool makes again: the only ones that may go with everything in them.
REMADE = {"node_modules", "dist", "build", "target", "out", ".next", ".cache", "__pycache__", ".pytest_cache", ".venv", "venv", "coverage"}


def _plain(text: str) -> str:
    """The line as a shell reads it: no invisible characters, no ^ or ` inside words, no quotes around them, small letters."""
    text = unicodedata.normalize("NFKC", text[:MOST])
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")
    text = re.sub(r"[\^`\\]\r?\n", " ", text).replace("\r", "\n")  # a line that goes on in the next one
    text = re.sub(r"[\^`\"']", "", text)
    text = re.sub(r"\.(?:exe|com|cmd)\b", "", text, flags=re.I)
    return re.sub(r"[ \t\u00a0]+", " ", text).lower()


def _wipes(line: str) -> bool:
    """Does it delete a folder with everything in it, other than one that is made again anyway?"""
    for m in _DELETE.finditer(line):
        if not _DEEP.search(m[2]):
            continue
        what = [w.strip(",)}") for w in m[2].split() if not _FLAG.match(w)]
        if not what or any(w.removeprefix("./").removeprefix(".\\").rstrip("\\/") not in REMADE for w in what):
            return True
    return False


def dangerous(text: str) -> str:
    """Why this command line must not be typed by Glide, "" when nothing was found."""
    line = _plain(text or "")
    if _wipes(line):
        return "deletes a folder with everything in it"
    return next((why for rx, why in RULES if rx.search(line)), "")


# --- Keys and passwords ---------------------------------------------------------------------------------------------

HIDDEN = redact.HIDDEN


def clean(text: str) -> str:
    """The text without keys, tokens and passwords (redact.py)."""
    return redact.clean(text)
