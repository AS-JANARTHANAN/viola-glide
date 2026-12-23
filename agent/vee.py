"""Vee: Viola's little working mascot (original pixel character), drawn the same way on the laptop bar, the phone
panel and in the app. vee_cells(state, t) gives the cells to paint for time t (seconds) in a 14 x 14 grid.

States: "working" (bobs, arms typing, sparkles), "thinking" (looks up, thought dots), "waiting" (needs him: amber
antenna, looks at him), "done" (a hop and a check), "idle" (breathes, blinks).
"""

import math

BODY = [  # a round, floating body (no legs): 12 x 9, placed at x 1..12, y 3..11
    "....bbbb....",
    "..bbbbbbbb..",
    ".bbbbbbbbbb.",
    ".bbbbbbbbbb.",
    "bbbbbbbbbbbb",
    "bbbbbbbbbbbb",
    ".bbbbbbbbbb.",
    "..bbbbbbbb..",
    "....dddd....",
]
COLORS = {"b": "#8B5CF6", "d": "#6D28D9", "w": "#FFFFFF", "p": "#1E1530", "m": "#2E1065", "arm": "#A78BFA",
          "tip": "#F0ABFC", "amber": "#FFC857", "spark": "#F5D0FE", "dot": "#C4B5FD", "check": "#4ADE80",
          "cloud": "#EDE9FE", "dot_on": "#7C3AED", "shadow": "#2A2240"}

CLOUD = [(10.5, 0), (11.5, 0), (12.5, 0), (9.5, 1), (10.5, 1), (11.5, 1), (12.5, 1), (13, 1), (9.5, 2), (10.5, 2),
         (11.5, 2), (12.5, 2), (13, 2), (10.5, 3), (11.5, 3), (12.5, 3)]


def vee_cells(state: str, t: float) -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    bob = 0.0
    if state == "working":
        bob = -0.5 * (1 + math.sin(t * 9)) / 2
    elif state == "done":
        k = (t % 1.4) / 0.6
        bob = -3.2 * k * (2 - k) if k < 2 else 0.0  # a hop
    elif state in ("idle", "thinking", "waiting"):
        bob = -0.3 * (1 + math.sin(t * 2.4)) / 2

    def put(x, y, c):
        out.append((x, y + bob, c))

    for r, row in enumerate(BODY):
        for c, ch in enumerate(row):
            if ch != ".":
                put(c + 1, r + 3, COLORS[ch])
    # a soft shadow on the ground: narrower while Vee is up in the air
    half = 3 if bob > -0.8 else 2
    for fx in range(7 - half, 7 + half):
        out.append((fx, 13, COLORS["shadow"]))
    # antenna
    put(6.5, 2, COLORS["d"])  # antenna with a glowing tip
    tip = COLORS["amber"] if state == "waiting" and int(t * 3) % 2 == 0 else COLORS["tip"]
    put(6.5, 1, tip)
    # eyes: blink every ~3.2 s
    blink = (t % 3.2) < 0.12
    px, py = {"working": (0, 1), "thinking": (1, 0), "waiting": (0, 0), "done": (0, 0)}.get(state, (0, 0))
    if state == "idle":
        px = 1 if int(t / 1.6) % 2 else 0  # glances side to side
    for ex in (3, 8):
        if blink:
            put(ex, 7, COLORS["p"]); put(ex + 1, 7, COLORS["p"])
        else:
            for dx in (0, 1):
                for dy in (0, 1):
                    put(ex + dx, 6 + dy, COLORS["w"])
            put(ex + px, 6 + py, COLORS["p"])
    # mouth
    if state == "done":
        for x in (5, 6, 7, 8):
            put(x, 9, COLORS["m"])
        put(4, 8, COLORS["m"]); put(9, 8, COLORS["m"])
    else:
        put(6, 9, COLORS["m"]); put(7, 9, COLORS["m"])
    # arms
    if state == "working":
        up = int(t * 7) % 2
        put(0, 8 + up, COLORS["arm"]); put(13, 9 - up, COLORS["arm"])
        s = int(t * 2.5) % 4  # a sparkle hopping round its head
        sx, sy = [(1, 2), (12, 1), (13, 4), (0, 3)][s]
        put(sx, sy, COLORS["spark"])
    elif state == "waiting":
        put(13, 6 + int(t * 2) % 2, COLORS["arm"])  # waving at him
        put(0, 9, COLORS["arm"])
    elif state == "thinking":
        put(3, 10, COLORS["arm"]); put(4, 10, COLORS["arm"])  # hand on chin
        put(13, 9, COLORS["arm"])
    else:
        put(0, 9, COLORS["arm"]); put(13, 9, COLORS["arm"])
    # thought cloud with dots filling in one by one / done check (these don't bob)
    if state == "thinking":
        for x, y in CLOUD:
            out.append((x, y, COLORS["cloud"]))
        out.append((8.3, 3.4, COLORS["cloud"]))  # the little puff leading to it
        lit = int(t * 3) % 4
        for i, x in enumerate((10.1, 11.4, 12.7)):
            out.append((x, 1.5, COLORS["dot_on"] if i < lit else COLORS["dot"]))
    if state == "done":
        for x, y in ((10, 2), (11, 3), (12, 2), (13, 1)):
            out.append((x, y, COLORS["check"]))
    return out
