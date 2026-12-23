"""Viola's Blender kit: a detailed dragon, a castle, a storm sky, camera and motions, each made with one call."""
import bpy, contextlib, io, math, random
from mathutils import Vector as V, Quaternion, Matrix, noise
from mathutils.kdtree import KDTree

X, Y, Z = V((1, 0, 0)), V((0, 1, 0)), V((0, 0, 1))


# ---------- tools ----------
def curve(pts, n):
    """A smooth line of n points through pts."""
    p = [V(x) for x in pts]
    p = [p[0] * 2 - p[1]] + p + [p[-1] * 2 - p[-2]]
    out = []
    for i in range(n):
        t = i / (n - 1) * (len(p) - 3)
        k = min(int(t), len(p) - 4)
        t -= k
        a, b, c, d = p[k:k + 4]
        out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return out


def smooth(x, a, b):
    x = min(max((x - a) / (b - a), 0.0), 1.0)
    return x * x * (3 - 2 * x)


class Mesh:
    """Collects parts into one object; every part can belong to a bone."""
    def __init__(self, name):
        self.name, self.v, self.f, self.w = name, [], [], []

    def tube(self, pts, radii, n=40, seg=20, bone=None, up0=Z):
        """radii: one number or (side, up) at each point. Returns the frames (point, along, side, up, size)."""
        line = curve(pts, n)
        if bone in ("head", "jaw") or up0 is UPW:  # everything on the head grows with it
            radii = [tuple(x * BIG for x in r) if isinstance(r, tuple) else r * BIG for r in radii]
        size = curve([(r[0], r[1], 0) if isinstance(r, tuple) else (r, r, 0) for r in radii], n)
        base, frames, up = len(self.v), [], V(up0)
        for i, c in enumerate(line):
            t = (line[min(i + 1, n - 1)] - line[max(i - 1, 0)]).normalized()
            side = t.cross(up)
            if side.length < 1e-4:
                side = t.cross(X if abs(t.x) < .9 else Y)
            side.normalize()
            up = side.cross(t).normalized()
            frames.append((c, t, side.copy(), up.copy(), size[i]))
            for j in range(seg):
                a = 2 * math.pi * j / seg
                self.v.append(c + side * math.cos(a) * max(size[i].x, .003) + up * math.sin(a) * max(size[i].y, .003))
                self.w.append({bone: 1.0} if bone else {})
        for i in range(n - 1):
            for j in range(seg):
                a, b = base + i * seg + j, base + i * seg + (j + 1) % seg
                self.f.append((a, b, b + seg, a + seg))
        self.f.append(tuple(reversed(range(base, base + seg))))
        self.f.append(tuple(range(base + (n - 1) * seg, base + n * seg)))
        return frames

    def horn(self, pts, radii, n, seg, bone, up0, rings=9):
        """A horn with growth rings, deeper at its root."""
        first = len(self.v)
        frames = self.tube(pts, radii, n, seg, bone, up0)
        for i, (c, *_rest) in enumerate(frames):
            u = i / n
            k = 1 + .13 * (1 - u) * abs(math.sin(math.pi * rings * u ** .8)) ** .6
            for q in range(first + i * seg, first + (i + 1) * seg):
                self.v[q] = c + (self.v[q] - c) * k

    def thorn(self, root, tip, r, bone, bend=V((0, 0, 0)), n=8, seg=7, flat=1.0, up0=Z):
        root, tip = V(root), V(tip)
        self.tube([root, (root + tip) / 2 + bend, tip], [(r * flat, r), (r * .62 * flat, r * .62), .003], n, seg, bone, up0)

    def ball(self, c, r, bone, seg=24):
        c, k = V(c), BIG if bone in ("head", "jaw") else 1
        self.tube([c + X * k * r * math.cos(math.pi * i / 16) for i in range(17)], [max(r * math.sin(math.pi * i / 16), .001) for i in range(17)], 97, seg, bone)

    def done(self, mat, where=None, smooth_shade=True):
        me = bpy.data.meshes.new(self.name)
        me.from_pydata([tuple(p) for p in self.v], [], self.f)
        me.update()
        me.materials.append(mat)
        me.polygons.foreach_set("use_smooth", [smooth_shade] * len(me.polygons))
        ob = bpy.data.objects.new(self.name, me)
        (where or bpy.context.scene.collection).objects.link(ob)
        groups = {}
        for i, w in enumerate(self.w):
            for bone, x in w.items():
                if x > .001:
                    groups.setdefault(bone, []).append((i, x))
        for bone, items in groups.items():
            g = ob.vertex_groups.new(name=bone)
            for i, x in items:
                g.add([i], x, "REPLACE")
        return ob


MIST = [None]  # the colour of far things, set by sky()


class Nodes:
    """A material in few lines: n = Nodes("Stone", ...); n.link(a, "Fac", b, "Height")."""
    def __init__(self, name, colour=(.5, .5, .5), rough=.5, metal=0.0):
        self.m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
        self.m.use_nodes = True
        t = self.m.node_tree
        t.nodes.clear()
        self.t, self.b, self.out = t, t.nodes.new("ShaderNodeBsdfPrincipled"), t.nodes.new("ShaderNodeOutputMaterial")
        self.b.inputs["Base Color"].default_value = (*colour, 1)
        self.b.inputs["Roughness"].default_value = rough
        self.b.inputs["Metallic"].default_value = metal
        t.links.new(self.b.outputs[0], self.out.inputs[0])

    def add(self, kind, **v):
        n = self.t.nodes.new("ShaderNode" + kind)
        for k, x in v.items():
            k = k.replace("_", " ")
            if k in n.inputs:
                n.inputs[k].default_value = x
            else:
                setattr(n, k.replace(" ", "_"), x)
        return n

    def link(self, a, out, b, into):
        self.t.links.new(a.outputs[out], b.inputs[into])
        return b

    def ramp(self, *stops):
        n = self.t.nodes.new("ShaderNodeValToRGB")
        e = n.color_ramp.elements
        while len(e) < len(stops):
            e.new(.5)
        for x, (at, c) in zip(e, stops):
            x.position, x.color = at, (*c, 1)
        return n

    def mix(self, blend="MIX", fac=1.0):
        n = self.t.nodes.new("ShaderNodeMix")
        n.data_type, n.blend_type = "RGBA", blend
        n.inputs[0].default_value = fac
        return n

    def fog(self, near=22, far=230, colour=(.3, .29, .28), most=.86):
        """Air between the camera and far things."""
        cam, rng = self.add("CameraData"), self.add("MapRange")
        rng.inputs[1].default_value, rng.inputs[2].default_value, rng.inputs[4].default_value = near, far, most
        em, mx = self.add("Emission"), self.add("MixShader")
        em.name, em.inputs[0].default_value = "Mist", (*(MIST[0] or colour), 1)
        self.link(cam, "View Distance", rng, 0)
        self.link(rng, 0, mx, 0)
        self.t.links.new(self.b.outputs[0], mx.inputs[1])
        self.t.links.new(em.outputs[0], mx.inputs[2])
        self.t.links.new(mx.outputs[0], self.out.inputs[0])
        return self


def group(name):
    c = bpy.data.collections.get(name)
    if c:
        for o in list(c.objects):
            bpy.data.objects.remove(o, do_unlink=True)
    else:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
    return c


# ---------- the dragon ----------
SPINE = [(-1.3, -3.55, -5.0), (-2.4, -2.95, -4.2), (-3.35, -2.15, -3.1), (-3.75, -1.3, -1.8), (-3.6, -.6, -.45), (-2.95, -.15, .6), (-2.1, 0, 1.25),
         (-1.15, 0, 1.68), (-.1, 0, 2.05), (.95, 0, 2.38), (1.65, 0, 2.85), (2.25, 0, 3.42), (2.9, 0, 3.86), (3.55, 0, 3.96), (4.15, 0, 3.6)]
THICK = [.02, .07, .12, .17, .23, .3, (.46, .48), (.66, .72), (.72, .8), (.86, 1.0), (.72, .88), (.56, .7), (.46, .57), (.39, .47), (.36, .38)]
BONES = ["tail6", "tail5", "tail4", "tail3", "tail2", "tail1", "root", "spine1", "spine2", "neck1", "neck2", "neck3", "neck4", "neck5"]
HEAD, DOWN, BIG = V((4.15, 0, 3.6)), math.radians(-44), 1.25  # where the head begins, how far it looks down, its size
FWD, UPW = V((math.cos(DOWN), 0, math.sin(DOWN))), V((-math.sin(DOWN), 0, math.cos(DOWN)))
OPEN = math.radians(13)
TIPS = [(-3.3, 5.3, 7.0), (-5.3, 5.4, 4.8), (-5.6, 4.4, 2.4), (-4.3, 2.9, .7)]


BASE = {"SPINE": SPINE, "THICK": THICK, "HEAD": HEAD, "TIPS": TIPS}
PARTS = ("body", "legs", "head", "horns", "spikes", "wings", "scales")
LOOK = {"parts": list(PARTS), "kind": "dragon", "neck": 1.0, "neck_thick": 1.0, "chest": 1.0, "tail": 1.0, "tail_thick": 1.0, "legs": 1.0, "head": 1.0, "horns": 1.0, "spikes": 1.0,
        "wings": 1.0, "scales": 1.0, "colour": None, "belly": None, "wing_colour": None, "horn_colour": None, "eyes": None}


def _look():
    """The creature's design in this scene: sizes (1 = normal), colours, and which parts it has so far."""
    import json
    return {**LOOK, **json.loads(bpy.context.scene.get("design", "{}"))}


def _shape(d):
    """Works the design into the numbers that mesh, bones, camera and fire are all made from."""
    global SPINE, THICK, HEAD, TIPS, BIG
    line, size = [V(q) for q in BASE["SPINE"]], [q if isinstance(q, tuple) else (q, q) for q in BASE["THICK"]]
    for i in range(5, -1, -1):  # the tail, from its root outwards
        line[i] = line[6] + (V(BASE["SPINE"][i]) - V(BASE["SPINE"][6])) * d["tail"]
    for i in range(10, 15):
        line[i] = line[9] + (V(BASE["SPINE"][i]) - V(BASE["SPINE"][9])) * d["neck"]
    for i, q in enumerate(size):
        k = d["tail_thick"] if i < 6 else d["chest"] if i < 10 else d["neck_thick"] if i < 14 else (d["neck_thick"] + d["head"]) / 2
        size[i] = (q[0] * k, q[1] * k)
    SPINE, THICK, HEAD, BIG = [tuple(q) for q in line], size, line[-1], 1.25 * d["head"]
    wrist = V((.55, 2.75, 5.05))
    TIPS = [tuple(wrist + (V(q) - wrist) * d["wings"]) for q in BASE["TIPS"]]


def hp(x, y, z):
    """A point of the head: along the snout, to the side, up."""
    return HEAD + (FWD * x + Y * y + UPW * z) * BIG


def jp(x, y, z):
    """A point of the lower jaw."""
    return hp(.12 + x * math.cos(OPEN) + z * math.sin(OPEN), y, -.17 - x * math.sin(OPEN) + z * math.cos(OPEN))


def limbs(s):
    """Shoulders, elbows... of one side."""
    return {"arm": [V((1.25, .55 * s, 2.05)), V((.75, 1.12 * s, 1.28)), V((1.75, 1.18 * s, .72)), V((2.32, 1.12 * s, .16))],
            "leg": [V((-1.25, .55 * s, 1.5)), V((-.2, 1.2 * s, 1.42)), V((-1.35, 1.25 * s, .62)), V((-.85, 1.3 * s, .14))],
            "wing": [V((.6, .5 * s, 2.72)), V((-.35, 1.7 * s, 3.55)), V((.55, 2.75 * s, 5.05))]}


def skin_material():
    n = Nodes("Dragon skin", rough=.6)
    co = n.add("TexCoord")
    big, fine, cells = n.add("TexNoise", Scale=1.6, Detail=9.0, Roughness=.65), n.add("TexNoise", Scale=38.0, Detail=6.0), n.add("TexVoronoi", Scale=34.0)
    cells.feature = "DISTANCE_TO_EDGE"
    for x in (big, fine, cells):
        n.link(co, "Object", x, "Vector")
    dark = n.ramp((.3, (.026, .026, .029)), (.47, (.068, .058, .051)), (.6, (.125, .088, .06)), (.78, (.2, .165, .13)))
    n.link(big, 0, dark, 0)
    paint, belly = n.add("VertexColor", layer_name="Paint"), n.mix()
    split = n.add("SeparateColor")
    n.link(paint, "Color", split, 0)
    n.link(split, 0, belly, 0)
    n.t.links.new(dark.outputs[0], belly.inputs[6])
    belly.inputs[7].default_value = (.2, .115, .058, 1)
    dirt = n.mix("MULTIPLY", .75)
    spots = n.ramp((.32, (.28, .28, .3)), (.62, (1, 1, 1)))
    n.link(fine, 0, spots, 0)
    n.t.links.new(belly.outputs[2], dirt.inputs[6])
    n.t.links.new(spots.outputs[0], dirt.inputs[7])
    each, plate = n.mix("MULTIPLY"), n.ramp((0, (.42, .43, .46)), (.42, (1, 1, 1)), (1, (2.1, 1.95, 1.75)))  # every plate has a shade of its own
    n.link(split, 1, plate, 0)
    n.t.links.new(dirt.outputs[2], each.inputs[6])
    n.t.links.new(plate.outputs[0], each.inputs[7])
    n.t.links.new(each.outputs[2], n.b.inputs["Base Color"])
    n.b.inputs["Coat Weight"].default_value, n.b.inputs["Coat Roughness"].default_value = .12, .32
    b1, b2 = n.add("Bump", Strength=.45, Distance=.012), n.add("Bump", Strength=.5, Distance=.01)
    crack = n.ramp((0, (0, 0, 0)), (.12, (1, 1, 1)))
    n.link(cells, 0, crack, 0)
    n.link(crack, 0, b1, "Height")
    n.link(fine, 0, b2, "Height")
    n.link(b1, 0, b2, "Normal")
    n.link(b2, 0, n.b, "Normal")
    return n.m


def horn_material():
    n = Nodes("Horn", rough=.5)
    co, w = n.add("TexCoord"), n.add("TexNoise", Scale=22.0, Detail=8.0, Roughness=.7)
    n.link(co, "Object", w, "Vector")
    c, b = n.ramp((.3, (.06, .052, .045)), (.55, (.19, .17, .145)), (.8, (.38, .35, .3))), n.add("Bump", Strength=.7, Distance=.012)
    n.link(w, 0, c, 0)
    n.link(c, 0, n.b, "Base Color")
    n.link(w, 0, b, "Height")
    grain, rings = n.add("TexNoise", Scale=5.0, Detail=5.0, Distortion=1.0), n.add("Bump", Strength=.55, Distance=.05)
    n.link(co, "Object", grain, "Vector")
    n.link(grain, 0, rings, "Height")
    n.link(b, 0, rings, "Normal")
    n.link(rings, 0, n.b, "Normal")
    return n.m


def wing_material():
    n = Nodes("Wing skin", rough=.62)
    co, a, v = n.add("TexCoord"), n.add("TexNoise", Scale=1.7, Detail=10.0, Roughness=.7), n.add("TexNoise", Scale=1.5, Detail=4.0, Distortion=1.2)
    v.noise_type = "RIDGED_MULTIFRACTAL"
    fine = n.add("TexNoise", Scale=16.0, Detail=8.0)
    for x in (a, v, fine):
        n.link(co, "Object", x, "Vector")
    c, vein, mx = n.ramp((.32, (.016, .006, .006)), (.55, (.085, .022, .017)), (.75, (.2, .07, .048))), n.ramp((.45, (1, 1, 1)), (.95, (.35, .3, .3))), n.mix("MULTIPLY", .8)
    n.link(a, 0, c, 0)
    n.link(v, 0, vein, 0)
    n.t.links.new(c.outputs[0], mx.inputs[6])
    n.t.links.new(vein.outputs[0], mx.inputs[7])
    n.t.links.new(mx.outputs[2], n.b.inputs["Base Color"])
    b1, b2 = n.add("Bump", Strength=.6, Distance=.03), n.add("Bump", Strength=.5, Distance=.02)
    n.link(vein, 0, b1, "Height")
    n.link(fine, 0, b2, "Height")
    n.link(b1, 0, b2, "Normal")
    n.link(b2, 0, n.b, "Normal")
    thin, add = n.add("BsdfTranslucent"), n.add("MixShader")
    add.inputs[0].default_value = .3
    n.t.links.new(mx.outputs[2], thin.inputs[0])
    n.t.links.new(n.b.outputs[0], add.inputs[1])
    n.t.links.new(thin.outputs[0], add.inputs[2])
    n.t.links.new(add.outputs[0], n.out.inputs[0])
    return n.m


def eye_material():
    """An amber iris with a slit, looking along the object's own colour layer."""
    n = Nodes("Eye", rough=.04)
    p = n.add("VertexColor", layer_name="Iris")
    c = n.ramp((0, (.0, .0, .0)), (.2, (.0, .0, .0)), (.245, (1.0, .5, .05)), (.6, (.85, .2, .01)), (.8, (.06, .015, .0)), (1, (.02, .01, .01)))
    n.link(p, "Color", c, 0)
    n.link(c, 0, n.b, "Base Color")
    n.link(c, 0, n.b, "Emission Color")
    n.b.inputs["Emission Strength"].default_value = .55
    return n.m


def _skeleton(col, has):
    """Bones along the same lines the mesh was made from."""
    data = bpy.data.armatures.new("Dragon rig")
    rig = bpy.data.objects.new("Dragon rig", data)
    col.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")

    def bone(name, a, z, parent=None):
        e = data.edit_bones.new(name)
        e.head, e.tail = V(a), V(z)
        e.parent = data.edit_bones[parent] if parent else None

    bone("root", SPINE[6], SPINE[7])
    for k in range(5, -1, -1):
        bone(BONES[k], SPINE[k + 1], SPINE[k], "root" if k == 5 else BONES[k + 1])
    for k in range(7, 14):
        bone(BONES[k], SPINE[k], SPINE[k + 1], BONES[k - 1])
    bone("head", hp(0, 0, 0), hp(1.6, 0, 0), "neck5")
    bone("jaw", jp(0, 0, 0), jp(1.4, 0, 0), "head")
    for s, side in ((1, "L"), (-1, "R")):
        L = limbs(s)
        for names, pts, parent, part in ((("upperarm", "forearm", "hand"), L["arm"], "spine2", "legs"), (("thigh", "shin", "foot"), L["leg"], "root", "legs"), (("wing1", "wing2"), L["wing"], "spine2", "wings")):
            for k, n in enumerate(names if has(part) else ()):
                bone(n + side, pts[k], pts[k + 1], parent if k == 0 else names[k - 1] + side)
        for k, (x, y, z) in enumerate(TIPS if has("wings") else ()):
            bone(f"finger{k + 1}{side}", L["wing"][2], (x, y * s, z), "wing2" + side)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.show_in_front = True
    rig.hide_render = True
    return rig


def dragon(detail=1.0, draft=False):
    """The creature as designed (see add and reshape), crouching on a tower top at z = 0. detail .5 is quick, 1 is for the film;
    draft: at once and without a skeleton."""
    random.seed(7)
    des = _look()
    _shape(des)
    has = lambda part: part in des["parts"]
    col = group("Dragon")
    skin, horn, tooth = Mesh("Dragon"), Mesh("Horns"), Mesh("Teeth")
    N = 281
    fr = skin.tube(SPINE, THICK, N, 48)
    bone_at = lambda i: BONES[min(int(i / (N - 1) * 14), 13)]
    if has("head"):
        skin.tube([hp(-.3, 0, 0), hp(.05, 0, .06), hp(.4, 0, .09), hp(.8, 0, .06), hp(1.2, 0, .02), hp(1.52, 0, .0), hp(1.72, 0, -.05)],
                  [(.27, .3), (.35, .33), (.33, .28), (.235, .215), (.195, .17), (.185, .155), (.1, .09)], 80, 36, up0=UPW)
        skin.tube([jp(-.15, 0, .03), jp(.2, 0, 0), jp(.65, 0, -.015), jp(1.1, 0, 0), jp(1.46, 0, .02)], [(.24, .17), (.27, .13), (.185, .09), (.145, .075), (.08, .055)], 60, 28, up0=UPW)
        skin.tube([jp(-.1, 0, .1), jp(.15, 0, .12), jp(.36, 0, .1)], [(.27, .16), (.25, .13), (.19, .05)], 24, 24, up0=UPW)  # corners of the mouth
    for s in (1, -1):
        side = "L" if s > 0 else "R"
        if has("head"):
            skin.tube([hp(-.05, .2 * s, .28), hp(.3, .285 * s, .33), hp(.62, .265 * s, .25), hp(.9, .14 * s, .16), hp(1.2, .09 * s, .13)], [.08, .125, .1, .06, .035], 40, 16, up0=UPW)
            skin.tube([hp(.3, .3 * s, .04), hp(.58, .275 * s, .025), hp(.85, .2 * s, .03)], [.075, .07, .035], 24, 14, up0=UPW)       # under the eye
            skin.tube([hp(-.1, .28 * s, -.05), hp(.22, .335 * s, -.09), hp(.55, .25 * s, -.08), hp(1.0, .18 * s, -.07), hp(1.5, .15 * s, -.08)], [.12, .135, .08, .05, .04], 44, 16, up0=UPW)
            skin.tube([hp(1.36, .1 * s, .12), hp(1.5, .125 * s, .135), hp(1.62, .1 * s, .06)], [.04, .07, .04], 18, 14, up0=UPW)        # nostril
        L = limbs(s)
        if has("legs"):
            a = L["arm"]
            skin.tube([a[0] + V((-.1, -.25 * s, .25)), a[0] + Y * .1 * s, (a[0] + a[1]) / 2 + V((-.02, .06 * s, 0)), a[1], (a[1] + a[2]) / 2 + Z * .05, a[2], a[3]],
                      [(x[0] * des["legs"], x[1] * des["legs"]) if isinstance(x, tuple) else x * des["legs"] for x in [(.5, .58), (.46, .54), (.35, .4), (.25, .26), (.24, .25), .165, (.2, .15)]], 110, 30, up0=X)
            g = L["leg"]
            skin.tube([g[0] + V((-.1, -.25 * s, .1)), g[0] + Y * .08 * s, (g[0] + g[1]) / 2 + V((0, .05 * s, .06)), g[1], (g[1] + g[2]) / 2 + V((-.02, 0, .08)), g[2], g[3]],
                      [(x[0] * des["legs"], x[1] * des["legs"]) if isinstance(x, tuple) else x * des["legs"] for x in [(.5, .6), (.52, .62), (.45, .53), (.29, .31), (.24, .26), .15, (.19, .14)]], 110, 30, up0=X)
            for root, names, back in ((a[3], "hand", (.62, .5)), (g[3], "foot", (.5, .3))):
                for q, ang in enumerate((-38, -12, 14, 40, 168)):
                    d = V((math.cos(math.radians(ang)), math.sin(math.radians(ang)) * s, 0))
                    far, drop = (.62 if ang != 168 else .3), (.34 if names == "hand" and ang != 168 else .06)
                    k1, k2 = root + d * far * .5 + Z * .13, root + d * far * .95 - Z * (drop * .2)
                    end = root + d * far * 1.12 - Z * drop
                    skin.tube([root, k1, k2, end], [.15, .13, .11, .075], 40, 16)
                    horn.tube([end + Z * .03, end + d * .13 - Z * .06, end + d * .15 - Z * .3], [.082, .062, .004], 22, 12, names + side)
                    horn.thorn(k1 + Z * .07, k1 + Z * .15 - d * .08, .035, names + side)
        if has("wings"):
            w = L["wing"]
            skin.tube([w[0] - Y * .3 * s - Z * .2, w[0], (w[0] + w[1]) / 2 + Z * .05, w[1], (w[1] + w[2]) / 2, w[2]], [.42, .36, .26, .19, .165, .13], 100, 24)
        if has("horns"):
            # horns of the head
            k = des["horns"]
            horn.horn([hp(-.02, .17 * s, .25), hp(-.02 - .18 * k, .27 * s, .25 + .37 * k), hp(-.02 - .58 * k, .36 * s, .25 + .68 * k), hp(-.02 - 1.03 * k, .36 * s, .25 + .75 * k), hp(-.02 - 1.38 * k, .28 * s, .25 + .97 * k)], [.15, .125, .085, .045, .004], 110, 20, "head", UPW)
            horn.horn([hp(-.1, .28 * s, .12), hp(-.1 - .35 * k, .46 * s, .3), hp(-.1 - .75 * k, .55 * s, .36), hp(-.1 - 1.05 * k, .52 * s, .12 + .44 * k)], [.1, .078, .043, .004], 70, 16, "head", UPW, 6)
            for x, y, z, l, r in ((-.12, .31, .0, .5, .062), (.02, .34, -.08, .42, .052), (-.1, .27, -.17, .4, .05), (.16, .35, -.13, .28, .04), (.06, .26, -.24, .28, .04)):
                horn.thorn(hp(x, y * s, z), hp(x - l, (y + l * .38) * s, z - l * .12), r, "head", UPW * -.05, 12, 10)
            for x, y, z, l in ((.12, .26, .4, .27), (.3, .29, .43, .25), (.46, .28, .4, .2), (.62, .25, .33, .15), (.78, .19, .25, .11), (.95, .14, .19, .085), (1.12, .1, .165, .07)):
                horn.thorn(hp(x, y * s, z), hp(x - l * .75, (y + l * .2) * s, z + l * .9), .02 + l * .11, "head")
        if has("head"):
            for x, l in ((.12, .26), (.32, .22), (.52, .18), (.72, .14), (.92, .11), (1.12, .1)):
                horn.thorn(jp(x, .13 * s, -.05), jp(x - l * .8, .17 * s, -.06 - l * .7), .035, "jaw")
            for k in range(11):  # teeth of different lengths
                x = .62 + k * .098 + random.uniform(-.02, .02)
                y = .212 - .045 * smooth(x, .6, 1.1) - .06 * smooth(x, 1.45, 1.72)
                l = (.17 if k in (7, 8) else .1 if k % 3 == 0 else .06) * random.uniform(.7, 1.3)
                tooth.thorn(hp(x, y * s, -.1), hp(x - .02, y * 1.05 * s, -.13 - l), .034, "head", n=7)
                xj = x - .13
                y = .165 - .035 * smooth(xj, .5, 1.0) - .06 * smooth(xj, 1.2, 1.5)
                tooth.thorn(jp(xj, y * s, .03), jp(xj - .01, y * 1.05 * s, .08 + l * .8), .03, "jaw", n=7)
    if has("head"):
        horn.thorn(jp(1.42, 0, -.03), jp(1.36, 0, -.26), .06, "jaw", FWD * -.03)
        horn.thorn(jp(1.2, 0, -.05), jp(1.1, 0, -.2), .045, "jaw")

    # --- skeleton
    rig = None if draft else _skeleton(col, has)

    # --- one closed skin with muscles and folds
    body = skin.done(skin_material(), col)
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = body
    body.select_set(True)
    m = body.modifiers.new("One skin", "REMESH"); m.mode = "VOXEL"; m.voxel_size = .05 if draft else .02 / detail ** .5; m.use_smooth_shade = True
    m = body.modifiers.new("Soft joints", "SMOOTH"); m.factor = .5; m.iterations = 5
    for m in list(body.modifiers):
        bpy.ops.object.modifier_apply(modifier=m.name)
    if rig:
        rig.select_set(True)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")

    # --- where am I on the body: how large the scales are there, which way they lie, where the belly is
    axis = [(f[0], f[1], f[3], .06 + .12 * smooth(i, 20, 150) - .085 * smooth(i, 215, 280), i) for i, f in enumerate(fr)][::2]
    for k in range(25 if has("head") else 0):
        axis.append((hp(k * .07, 0, .02), FWD, UPW, .088 - .045 * k / 25, -1))
    for s in (1, -1):
        L = limbs(s)
        for pts, size in ((L["arm"], .125), (L["leg"], .13)) * has("legs") + ((L["wing"], .09),) * has("wings"):
            c = curve(pts, 30)
            for i in range(5, 30):
                axis.append((c[i], (c[max(i - 1, 0)] - c[min(i + 1, 29)]).normalized(), Z, size * (1.1 - i / 45), -2))
    tree = KDTree(len(axis))
    for i, a in enumerate(axis):
        tree.insert(a[0], i)
    tree.balance()
    me = body.data
    paint = me.color_attributes.new("Paint", "FLOAT_COLOR", "POINT")
    co, no, info = [v.co.copy() for v in me.vertices], [v.normal.copy() for v in me.vertices], []
    for i, (p, n) in enumerate(zip(co, no)):
        a = axis[tree.find(p)[1]]
        under = 0.0
        if a[4] > 60:
            under = smooth(-n.dot(a[2]), .3, .75)
            fold = math.sin((p - V((0, 0, 0))).dot(a[1]) * 27 + 1.5 * noise.noise(p * 2)) * .026 * under          # belly rings
            p = p + n * fold
        wrinkle = noise.fractal(p * 7, 1.0, 2.1, 4) * .012 + noise.fractal(p * 2.4, 1.0, 2.0, 3) * .02
        me.vertices[i].co = p + n * wrinkle * (.45 if a[4] == -1 else 1)
        paint.data[i].color = (under, .42, 0, 1)
        info.append((a, under))
    me.update()

    # --- thousands of overlapping scales, laid from nose to tail, moving with the skin under them
    names = [g.name for g in body.vertex_groups]
    order = list(range(len(co)))
    random.shuffle(order)
    grid, plates, shades = {}, Mesh("Scales"), []
    CELL = .06
    for i in order if has("scales") else ():
        a, under = info[i]
        size = a[3] * des["scales"] / (.12 if draft else detail) ** .3 * (1 + .55 * noise.noise(co[i] * 1.7))
        if under > .35 or size < .02 or min((co[i] - hp(.6, .238 * s, .15)).length for s in (1, -1)) < .125 * BIG:
            continue  # smooth belly, and nothing over the eyes
        p, gap, r = co[i], size * .72, 2 if size * .72 > CELL else 1
        key = tuple(int(math.floor(x / CELL)) for x in p)
        if any((q - p).length_squared < gap * gap for dx in range(-r, r + 1) for dy in range(-r, r + 1) for dz in range(-r, r + 1)
               for q in grid.get((key[0] + dx, key[1] + dy, key[2] + dz), ())):
            continue
        grid.setdefault(key, []).append(p)
        n, flow = no[i], -a[1] if a[4] >= -1 else a[1] * -1
        flow = flow - n * flow.dot(n)
        if flow.length < .15:
            continue
        flow = (flow.normalized() + V((random.uniform(-.13, .13), random.uniform(-.13, .13), random.uniform(-.13, .13)))).normalized()
        b = n.cross(flow)
        lift, L = size * random.uniform(.75, 1.25) * (1 - under) * (.7 if a[4] == -1 else 1), size * (1.15 if a[4] == -1 else 1)
        w = {names[g.group]: g.weight for g in me.vertices[i].groups}
        base = len(plates.v)
        c = me.vertices[i].co
        for x, y, z in ((-.62, 0, -.06), (-.38, .4, -.04), (-.38, -.4, -.04), (.12, .5, -.01), (.12, -.5, -.01), (.55, .27, .1), (.55, -.27, .1), (.98, 0, .2),
                        (-.3, 0, .17), (.15, 0, .27), (.6, 0, .27), (.95, 0, .1), (.5, 0, -.04)):
            plates.v.append(c + flow * x * L + b * y * L + n * z * lift)
            plates.w.append(w)
        shade = random.betavariate(2, 3)
        shades += [shade] * 13
        for f in ((0, 1, 8), (0, 8, 2), (1, 3, 9, 8), (2, 8, 9, 4), (3, 5, 10, 9), (4, 9, 10, 6), (5, 7, 10), (6, 10, 7), (7, 5, 11), (7, 11, 6), (5, 12, 11), (6, 11, 12), (5, 3, 12), (4, 6, 12)):
            plates.f.append(tuple(base + q for q in f))

    # --- spikes down the back, larger ones over neck and shoulders, small ones beside them
    for i in range(12, N - 4, 4) if has("spikes") else ():
        p, t, side_v, up, size = fr[i]
        big = .1 + .24 * smooth(i, 20, 150) + .16 * smooth(i, 195, 255)
        big *= random.uniform(.8, 1.15) * des["spikes"]
        root = p + up * size.y * .95
        horn.thorn(root - up * .03, root + up * big * .85 - t * big * .95, .03 + big * .16, bone_at(i), up * big * .16, 9, 8, .55)
        if i > 70:
            for s in (1, -1):
                for turn, k in ((.42, .5), (.8, .3)):
                    out = up * math.cos(turn) * size.y + side_v * s * math.sin(turn) * size.x
                    q = p + out * .97 + t * .05
                    horn.thorn(q, q + out.normalized() * big * .55 * k - t * big * k * .8, .016 + big * .11 * k, bone_at(i), n=6, seg=6)

    # --- wings: finger bones with torn skin between them
    fingers, web = Mesh("Wing bones"), Mesh("Wing skin")
    for s, side in ((1, "L"), (-1, "R")) if has("wings") else ():
        w = limbs(s)["wing"]
        ribs, rn = [], []
        for k, (x, y, z) in enumerate(TIPS):
            tip = V((x, y * s, z))
            mid = w[2].lerp(tip, .45) + V((-.1, .1 * s, .5 - k * .06))
            ribs.append(curve([w[2], mid, tip], 41)); rn.append(f"finger{k + 1}{side}")
            fingers.tube([w[2], w[2].lerp(mid, .5) + Z * .1, mid, mid.lerp(tip, .5) + Z * .08, tip], [.12, .085, .085, .055, .012], 70, 12, rn[-1])
            horn.thorn(tip, tip + (tip - mid).normalized() * .3 - Z * .12, .024, rn[-1])
        horn.tube([w[2], w[2] + V((.32, 0, .22)), w[2] + V((.6, 0, .05))], [.085, .06, .004], 26, 12, "wing2" + side)
        arm = curve([w[2], w[1], w[0]], 49)
        ribs.append(curve([w[0], V((-.6, .52 * s, 2.2)), V((-1.9, .4 * s, 1.55))], 41)); rn.append("spine1")
        for k in range(4):
            A, B, U, W = ribs[k], ribs[k + 1], 48, 90
            base, torn = len(web.v), set()
            for i in range(U + 1):
                u = i / U
                for j in range(W + 1):
                    v = j / W * (1 - .24 * math.sin(math.pi * u) ** .75)
                    q = min(v * 40, 39.999)
                    a, c = A[int(q)].lerp(A[int(q) + 1], q % 1), B[int(q)].lerp(B[int(q) + 1], q % 1)
                    p = a.lerp(c, u) + V((.0, -.12 * s, -.26)) * math.sin(math.pi * u) * math.sin(math.pi * min(v * 1.05, 1))
                    p += V((0, 0, 1)) * noise.noise(p * 2.6) * .05 * math.sin(math.pi * u)
                    if k == 3:
                        p += (arm[i] - w[2].lerp(w[0], u)) * (1 - v)
                    web.v.append(p)
                    near = {rn[k]: 1 - u, rn[k + 1]: u}
                    if k == 3:
                        inner = (1 - v) * math.sin(math.pi * u)
                        near = {n: x * (1 - inner) for n, x in near.items()}
                        near[("wing2" if u < .5 else "wing1") + side] = inner
                    web.w.append(near)
                    if j / W > .6 and noise.noise(p * 2.9 + V((9, 3, k))) + .35 * noise.noise(p * 11) > .66 - .42 * smooth(j / W, .68, 1.0) and .06 < u < .94:
                        torn.add((i, j))
            for i in range(U):
                for j in range(W):
                    if (i, j) in torn and (i + 1, j) in torn or (i, j + 1) in torn and (i, j) in torn:
                        continue
                    a = base + i * (W + 1) + j
                    web.f.append((a, a + 1, a + W + 2, a + W + 1))

    # --- eyes and tongue
    eyes, tongue = Mesh("Eyes"), Mesh("Tongue")
    looks = []
    for s in (1, -1) if has("head") else ():
        c = hp(.6, .238 * s, .15)
        look = (Y * s * .93 + FWD * .3 + UPW * .08).normalized()
        first = len(eyes.v)
        eyes.ball(c, .082, "head", 128)
        up = (UPW - look * UPW.dot(look)).normalized()
        across = look.cross(up)
        for p in eyes.v[first:]:
            d = (p - c).normalized()
            x, z, front = d.dot(across), d.dot(up), d.dot(look)
            iris = math.sqrt(x * x + z * z)
            slit = abs(x) / max(.16 * (1 - (z / .62) ** 2), .001) if abs(z) < .62 else 9
            looks.append(1.0 if front < 0 or iris > .72 else min(.03 + .2 * slit, .28 + .5 * iris / .72))
    if has("head"):
        tongue.tube([jp(.1, 0, .07), jp(.6, 0, .1), jp(1.0, 0, .08), jp(1.25, 0, .1)], [(.13, .035), (.11, .035), (.075, .025), (.012, .008)], 40, 14, "jaw")
    hm, sm, wm = horn_material(), body.data.materials[0], wing_material()
    _colours(des)
    parts = [plates.done(sm, col), horn.done(hm, col), tooth.done(Nodes("Teeth", (.5, .4, .26), .35).m, col), fingers.done(sm, col), web.done(wm, col),
             eyes.done(eye_material(), col), tongue.done(Nodes("Tongue", (.22, .035, .03), .3).m, col)]
    layer = parts[0].data.color_attributes.new("Paint", "FLOAT_COLOR", "POINT")
    for i, x in enumerate(shades):
        layer.data[i].color = (0, x, 0, 1)
    layer = parts[5].data.color_attributes.new("Iris", "FLOAT_COLOR", "POINT")
    for i, x in enumerate(looks):
        layer.data[i].color = (x, x, x, 1)
    solid = parts[4].modifiers.new("Thick", "SOLIDIFY"); solid.thickness = .014
    for o in parts:
        if rig:
            o.parent = rig
            o.modifiers.new("Rig", "ARMATURE").object = rig
        elif not o.data.vertices:
            bpy.data.objects.remove(o, do_unlink=True)
    if rig:
        rig["detail"] = detail
    return rig


def _colours(d):
    """The chosen colours: the pattern stays, its tones turn."""
    for name, what in (("Dragon skin", "colour"), ("Wing skin", "wing_colour"), ("Horn", "horn_colour"), ("Eye", "eyes")):
        m, c = bpy.data.materials.get(name), d[what]
        if not m or not c:
            continue
        soft = [x * .8 + max(c) * .2 for x in c]  # living skin is never quite one pure colour
        for n in m.node_tree.nodes:
            if n.type == "VALTORGB" and n.color_ramp.elements[-1].color[0] <= 1.0 and max(max(e.color[:3]) - min(e.color[:3]) for e in n.color_ramp.elements) > .003:
                for e in n.color_ramp.elements:
                    bright = max(e.color[:3])
                    if name != "Eye" or bright > .2:
                        e.color = (*[x * bright / max(max(c), .01) * (1.15 if name != "Eye" else 1) for x in soft], 1)
    if d["belly"] and (m := bpy.data.materials.get("Dragon skin")):
        for n in m.node_tree.nodes:
            if n.type == "MIX" and n.blend_type == "MIX":
                n.inputs[7].default_value = (*d["belly"], 1)


KINDS = {"dragon": PARTS, "wyvern": PARTS, "drake": tuple(x for x in PARTS if x != "wings"), "serpent": tuple(x for x in PARTS if x not in ("wings", "legs"))}


def _save_look(d):
    import json
    bpy.context.scene["design"] = json.dumps(d)


def _redraw(d):
    """Builds the creature again as it is designed now: at once as a draft, or finished when it was finished."""
    _save_look(d)
    if rig := bpy.data.objects.get("Dragon rig"):
        moves = rig.get("motions", "")
        dragon(rig.get("detail", .6))
        if moves:
            rig = bpy.data.objects["Dragon rig"]; rig["motions"] = moves; _bake(rig)
    else:
        dragon(draft=True)
    c = _cam()
    if "at" not in c:
        camera("side"); look_through()
    _show()


def _check_look(changes):
    changes = {{"neck_length": "neck", "tail_length": "tail"}.get(k, k): v for k, v in changes.items()}
    if bad := [k for k in changes if k not in LOOK or k in ("parts", "kind")]:
        raise ValueError(f"no size or colour called {bad[0]!r}; there are: {', '.join(k for k in LOOK if k not in ('parts', 'kind'))}")
    return {k: (max(.4, min(float(v), 2.2)) if isinstance(LOOK[k], float) else v) for k, v in changes.items()}


def begin_creature(kind="dragon", **look):
    """Step 1: only body, neck and tail. kind: dragon, drake (no wings), serpent (no legs, no wings). look: see reshape."""
    if kind not in KINDS:
        raise ValueError(f"no kind {kind!r}; there are: {', '.join(KINDS)}")
    start_empty()
    if bpy.data.objects.get("Dragon rig") or _strangers(bpy.context.scene):
        _own_scene(kind.capitalize())
    if bpy.context.scene.world is None or not bpy.data.collections.get("Light"):
        sky("storm")
    film(8, True)
    _redraw({**LOOK, "parts": ["body"], "kind": kind, **_check_look(look)})


def _needs(d):
    """What a creature of this kind can't be without, except what the user had taken away."""
    return [x for x in ("legs", "head") if x in KINDS[d["kind"]] and x not in d.get("gone", ())]


def add(*parts, **look):
    """The next step: "legs", "head", "horns", "spikes", "wings", "scales" - several at once are fine - with sizes and colours."""
    if bad := [x for x in parts if x not in PARTS]:
        raise ValueError(f"no part {bad[0]!r}; there are: {', '.join(PARTS)}")
    d = _look()
    if "design" not in bpy.context.scene:
        raise ValueError("begin_creature() first")
    if {"spikes", "scales"} & set(parts):  # these come last: a body on its own isn't what anybody means
        parts = (*parts, *_needs(d))
    d["parts"] = [x for x in PARTS if x in d["parts"] or x in parts]
    _redraw({**d, **_check_look(look)})


def take_away(*parts):
    """Removes parts of the creature again."""
    d = _look()
    d["parts"], d["gone"] = [x for x in d["parts"] if x not in parts or x == "body"], [*d.get("gone", ()), *parts]
    _redraw(d)


def reshape(**look):
    """Changes the creature: neck and tail (length), neck_thick, tail_thick, chest, legs, head, horns, spikes, wings, scales (1 = normal, 1.3 = 30 % more);
    colour, belly, wing_colour, horn_colour, eyes = (r, g, b) from 0 to 1."""
    _redraw({**_look(), **_check_look(look)})


def finish_creature(detail=.3):
    """The last step: fine skin, thousands of scales, and a skeleton, so it can move; it starts to breathe. detail .6 is for a film."""
    if "design" not in bpy.context.scene:
        raise ValueError("begin_creature() first")
    d = _look()
    d["parts"] = [x for x in PARTS if x in d["parts"] or x in _needs(d) or x == "scales" and x not in d.get("gone", ())]
    _save_look(d)
    dragon(detail)
    motion("breathe"); motion("tail")


# ---------- the place ----------
def stone_material(name="Stone", blocks=False, fog=True, moss=.5):
    n = Nodes(name, rough=.9)
    co, a, f = n.add("TexCoord"), n.add("TexNoise", Scale=1.1, Detail=9.0, Roughness=.7), n.add("TexNoise", Scale=14.0, Detail=9.0, Roughness=.7)
    for x in (a, f):
        n.link(co, "Object", x, "Vector")
    c, green, mx = n.ramp((.3, (.05, .051, .053)), (.55, (.15, .148, .145)), (.78, (.29, .28, .265))), n.ramp((.5, (0, 0, 0)), (.62, (1, 1, 1))), n.mix()
    n.link(f if not blocks else a, 0, c, 0)
    n.link(a, 0, green, 0)
    geo, sep, up, both = n.add("NewGeometry"), n.add("SeparateXYZ"), n.add("MapRange"), n.add("Math", operation="MULTIPLY")
    n.link(geo, "Normal", sep, 0)
    n.link(sep, 2, up, 0)
    up.inputs[1].default_value, up.inputs[2].default_value, up.inputs[3].default_value, up.inputs[4].default_value = -.1, .8, .12, moss * 1.7
    n.link(green, 0, both, 0)
    n.link(up, 0, both, 1)
    n.link(both, 0, mx, 0)
    n.t.links.new(c.outputs[0], mx.inputs[6])
    mx.inputs[7].default_value = (.045, .058, .012, 1)
    n.t.links.new(mx.outputs[2], n.b.inputs["Base Color"])
    b = n.add("Bump", Strength=.8, Distance=.05)
    n.link(f, 0, b, "Height")
    if blocks:
        br = n.add("TexBrick", Scale=1.0)
        uv = n.add("UVMap")
        n.link(uv, 0, br, "Vector")
        for k, v in (("Color1", (.9, .9, .9, 1)), ("Color2", (.55, .55, .55, 1)), ("Mortar", (.42, .42, .42, 1)), ("Mortar Size", .022), ("Brick Width", .72), ("Row Height", .33)):
            br.inputs[k].default_value = v
        dirt = n.mix("MULTIPLY", .85)
        n.t.links.new(mx.outputs[2], dirt.inputs[6])
        n.t.links.new(br.outputs[0], dirt.inputs[7])
        n.t.links.new(dirt.outputs[2], n.b.inputs["Base Color"])
    n.link(b, 0, n.b, "Normal")
    if fog:
        n.fog()
    return n.m


def box(m, c, size, turn=0.0, tilt=0.0, rough=.0):
    """One stone: centre, size (x, y, z), turned round Z."""
    base, rot = len(m.v), Matrix.Rotation(turn, 3, "Z") @ Matrix.Rotation(tilt, 3, "Y")
    for x in (-.5, .5):
        for y in (-.5, .5):
            for z in (-.5, .5):
                j = V((random.uniform(-rough, rough), random.uniform(-rough, rough), random.uniform(-rough, rough)))
                m.v.append(V(c) + rot @ (V((x * size[0], y * size[1], z * size[2])) + j))
                m.w.append({})
    for f in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
        m.f.append(tuple(base + i for i in f))


def tower_mesh(m, c, r, top, bottom, uv=None, seg=40, crown=True):
    """A plain round tower with battlements, for the distance."""
    c, base = V(c), len(m.v)
    for z in (bottom, top):
        for k in range(seg):
            a = 2 * math.pi * k / seg
            m.v.append(c + V((math.cos(a) * r, math.sin(a) * r, z))); m.w.append({})
    for k in range(seg):
        m.f.append((base + k, base + (k + 1) % seg, base + seg + (k + 1) % seg, base + seg + k))
    m.f.append(tuple(base + seg + k for k in range(seg)))
    if crown:
        n = max(int(2 * math.pi * r / (r * .42 + .5)), 8)
        for k in range(n):
            a = 2 * math.pi * k / n
            s = 2 * math.pi * r / n * .58
            box(m, c + V((math.cos(a) * r * 1.03, math.sin(a) * r * 1.03, top + s * .45)), (s * .7, s, s * 1.25), a)


def wall_mesh(m, a, b, top, bottom, thick=1.6):
    a, b = V((*a, 0)), V((*b, 0))
    d, ang = b - a, math.atan2(b.y - a.y, b.x - a.x)
    box(m, (a + b) / 2 + Z * (top + bottom) / 2, (d.length, thick, top - bottom), ang)
    n = int(d.length / 1.5)
    for k in range(n):
        for s in (1, -1):
            box(m, a.lerp(b, (k + .5) / n) + Z * (top + .4) + V((-math.sin(ang), math.cos(ang), 0)) * s * thick * .42, (.85, .35, .8), ang)


def block_uv(ob):
    """Even stones on walls and round towers."""
    me = ob.data
    uv = me.uv_layers.new(name="UVMap")
    for f in me.polygons:
        n = f.normal
        for li in f.loop_indices:
            p = me.vertices[me.loops[li].vertex_index].co
            uv.data[li].uv = (p.x, p.y) if abs(n.z) > .7 else ((-n.y * p.x + n.x * p.y), p.z)


def castle():
    """The broken tower the dragon sits on, a castle with torches, a bridge with two guards, mountains and fog."""
    random.seed(3)
    col = group("Castle")
    near, m = stone_material("Tower stone", moss=.75), Mesh("Tower")
    R, H, rows = 2.75, .4, 26
    hands = [math.atan2(1.1, 2.4), -math.atan2(1.1, 2.4)]
    for row in range(rows):
        z, n, start = -.2 - row * H, 34, random.random() * .2 + (row % 2) * math.pi / 34
        r = R + (.16 if row in (1, 2) else 0) + row * .012
        for k in range(n):
            a = start + 2 * math.pi * k / n
            near_hand = min(abs((a - h + math.pi) % (2 * math.pi) - math.pi) for h in hands + [0])
            if row < 4 and near_hand < .3 and random.random() < .5 - row * .1:
                continue  # broken out by the claws
            if 6 < row < 10 and abs((a - 4.95 + math.pi) % (2 * math.pi) - math.pi) < .13:
                continue  # an arrow slit
            q = r + random.uniform(-.05, .05)
            box(m, V((math.cos(a) * (q - .3), math.sin(a) * (q - .3), z)), (.62, 2 * math.pi * q / n * .975, H * .965), a, rough=.018)
    n = 17
    for k in range(n):
        a = 2 * math.pi * k / n + .1
        if min(abs((a - h + math.pi) % (2 * math.pi) - math.pi) for h in hands + [0]) < .33 or abs(a - math.pi) < .55:
            continue
        for row, chance in ((0, 1), (1, .92), (2, .55)):
            if random.random() < chance:
                box(m, V((math.cos(a) * (R - .22), math.sin(a) * (R - .22), .2 + row * .34)), (.55, .66, .33), a + random.uniform(-.05, .05), rough=.022)
        box(m, V((math.cos(a) * (R + .1), math.sin(a) * (R + .1), -1.12)), (.4, .22, .34), a, rough=.02)
    ob = m.done(near, col, False)
    b = ob.modifiers.new("Worn edges", "BEVEL"); b.width, b.segments = .035, 2
    floor = Mesh("Tower floor")
    tower_mesh(floor, (0, 0, 0), R - .5, -.02, -10.5, seg=48, crown=False)
    floor.done(near, col, False)
    rubble = Mesh("Rubble")
    for k in range(46):
        a = random.choice(hands + [0]) + random.uniform(-.45, .45)
        d = R + random.uniform(-.9, .1)
        s = random.uniform(.06, .24)
        box(rubble, (math.cos(a) * d, math.sin(a) * d, s * .4), (s, s * random.uniform(.6, 1), s * .8), random.random() * 6, random.random(), rough=s * .16)
    b = rubble.done(near, col, False).modifiers.new("Worn edges", "BEVEL"); b.width, b.segments = .02, 2

    far, k = Mesh("Castle"), stone_material("Castle stone", blocks=True, moss=.35)
    for x, y, r, top in ((5, 34, 3.6, 4.5), (12, 40, 4.6, 9), (21, 44, 5.2, 12.5), (16, 48, 2.6, 17), (28, 50, 5, 11), (-1, 41, 2.6, 1.5), (7, 51, 3.4, 8), (35, 43, 4.5, 7)):
        tower_mesh(far, (x, y, 0), r, top, -22)
    for a, b, top in (((5, 34), (12, 40), 2.2), ((12, 40), (21, 44), 6), ((21, 44), (35, 43), 5), ((-1, 41), (7, 51), 1), ((7, 51), (21, 44), 6.5), ((21, 44), (28, 50), 8)):
        wall_mesh(far, a, b, top, -22, 2.2)
    wall_mesh(far, (35, 43), (72, 50), -3.2, -4.6, 2.4)
    for q in range(5):
        x = 40 + q * 7
        tower_mesh(far, (x, 44 + q * 1.32, 0), 1.0, -4.4, -26, crown=False, seg=16)
    ob = far.done(k, col, False)
    block_uv(ob)
    torch, flame = Mesh("Torches"), Nodes("Torch fire", (1, .35, .06))
    flame.b.inputs["Emission Color"].default_value = (1, .33, .05, 1)
    flame.b.inputs["Emission Strength"].default_value = 2.2
    for x, y, z in ((4.2, 30.2, -1.5), (6.8, 30.6, -1.7), (9.2, 35.5, -.8), (13.4, 35.2, 1.5), (18.3, 39.0, 2.5), (23.4, 39.1, 3), (-.7, 38.2, -2.6)):
        torch.tube([(x, y, z), (x, y, z + .1), (x + .03, y, z + .3), (x + .1, y, z + .62)], [.05, .15, .12, .01], 10, 10)
    torch.done(flame.m, col)
    holes, glow, poles, cloth = Mesh("Windows"), Mesh("Lit windows"), Mesh("Flag poles"), Nodes("Flag", (.16, .012, .01), .9)
    random.seed(8)
    for x, y, rr, top in ((5, 34, 3.6, 4.5), (12, 40, 4.6, 9), (21, 44, 5.2, 12.5), (16, 48, 2.6, 17), (28, 50, 5, 11), (-1, 41, 2.6, 1.5), (7, 51, 3.4, 8), (35, 43, 4.5, 7)):
        for k in range(9):
            q, z = random.uniform(-2.6, .2), top - random.choice((2.6, 5.2, 7.8, 10.4))
            c = V((x + math.cos(q) * rr * .985, y + math.sin(q) * rr * .985, z))
            box(glow if k % 5 == 0 else holes, c, (.2, .3, 1.15), q)
        poles.tube([(x, y, top), (x, y, top + 3.6)], [.07, .05], 4, 8)
        flag = Mesh("Flag")
        for i in range(17):
            for j in range(9):
                flag.v.append(V((i * .17, 0, -j * .15 * (1 - i * .018)))); flag.w.append({})
        for i in range(16):
            for j in range(8):
                flag.f.append((i * 9 + j, i * 9 + j + 1, i * 9 + j + 10, i * 9 + j + 9))
        o = flag.done(cloth.m, col)
        o.location, o.rotation_euler = (x - 33, y, top - 4.5), (0, .12, -.35)
        w = o.modifiers.new("Wind", "WAVE")
        w.use_normal, w.use_x, w.use_y, w.height, w.width, w.narrowness, w.speed, w.time_offset = True, True, False, .2, .9, 1.6, .09, -random.randint(80, 200)
    holes.done(Nodes("Dark window", (.004, .004, .005)).fog().m, col, False); poles.done(cloth.m, col)
    lit = Nodes("Lit window", (1, .4, .1)); lit.b.inputs["Emission Color"].default_value = (1, .36, .07, 1); lit.b.inputs["Emission Strength"].default_value = .8
    glow.done(lit.m, col, False)
    guard = Mesh("Guards")
    for x, y in ((42.0, 43.9), (43.6, 44.2)):
        guard.tube([(x, y, -3.2), (x, y, -2.2), (x, y, -1.6), (x, y, -1.45), (x, y, -1.1)], [.22, .3, .28, .13, .14], 16, 10)
    guard.thorn((44.1, 44.2, -3.1), (44.1, 44.2, -.2), .04, None)
    guard.done(Nodes("Guard", (.02, .018, .018), .7).fog(25, 190).m, col)
    for o in ("Castle", "Torches", "Guards", "Windows", "Lit windows", "Flag poles"):
        for v in col.objects[o].data.vertices:
            v.co.x -= 33; v.co.z -= 8  # behind and below the dragon, as the camera sees it

    land = Nodes("Land", rough=1)
    co, nz, c = land.add("TexCoord"), land.add("TexNoise", Scale=.12, Detail=12.0, Roughness=.75), land.ramp((.35, (.012, .018, .01)), (.55, (.04, .048, .026)), (.72, (.12, .115, .1)))
    land.link(co, "Object", nz, "Vector"); land.link(nz, 0, c, 0); land.link(c, 0, land.b, "Base Color")
    land.fog()
    for name, y0, y1, base, high, scale, step in (("Hills", -70, 105, -27, 24, .034, 1.5), ("Mountains", 105, 260, -24, 46, .016, 2.6)):
        v, f, nx, ny = [], [], int(360 / step), int((y1 - y0) / step)
        for j in range(ny + 1):
            for i in range(nx + 1):
                x, y = -190 + i * step, y0 + j * step
                q = noise.ridged_multi_fractal(V((x * scale, y * scale, 1.7)), .95, 2.1, 7, 1.0, 2.0) * .42
                valley = 1 - .85 * math.exp(-((x + 8 + 14 * math.sin(y * .05)) / 24) ** 2)
                rise = smooth(y, 30, 71) if name == "Hills" else smooth(y, y0, y0 + (y1 - y0) * .55)
                rock = 15 * math.exp(-((x + 21) ** 2 + (y - 45) ** 2) / 420) if name == "Hills" else 0
                v.append((x, y, base + high * q * valley * (.25 + .75 * rise) + rock + noise.noise(V((x, y, 0)) * .5) * .8))
        for j in range(ny):
            for i in range(nx):
                a = j * (nx + 1) + i
                f.append((a, a + 1, a + nx + 2, a + nx + 1))
        me = bpy.data.meshes.new(name); me.from_pydata(v, [], f); me.materials.append(land.m)
        me.polygons.foreach_set("use_smooth", [True] * len(f))
        col.objects.link(bpy.data.objects.new(name, me))


SUN = V((-.12, .97, .13)).normalized()


def sky(mood="storm"):
    """The light: "storm" (grey clouds, low sun), "dawn", "night" or "fire"."""
    if _guest():
        return _guest_sky(mood)
    looks = {"storm": ((.008, .015, .021), (.045, .074, .095), (.22, .3, .35), (.42, .3, .2), 1.0, 3.6), "dawn": ((.09, .08, .1), (.36, .27, .25), (.8, .52, .36), (1, .5, .2), 1.15, 4.2),
             "night": ((.004, .006, .012), (.012, .018, .034), (.04, .055, .095), (.1, .15, .3), 1.0, 1.0), "fire": ((.03, .01, .008), (.16, .045, .02), (.5, .13, .04), (1, .25, .05), 1.1, 2.4)}
    dark, mid, light, sun, power, key = looks.get(mood, looks["storm"])
    MIST[0] = {"night": (.012, .017, .032), "dawn": (.42, .3, .25), "fire": (.13, .04, .02)}.get(mood, (.085, .12, .142))
    for m in bpy.data.materials:
        if m.node_tree and (mist := m.node_tree.nodes.get("Mist")):
            mist.inputs[0].default_value = (*MIST[0], 1)
    s = bpy.context.scene
    w = s.world or bpy.data.worlds.new("World")
    s.world, w.use_nodes = w, True
    t = w.node_tree
    t.nodes.clear()
    new = lambda k: t.nodes.new("ShaderNode" + k)
    co, mp, nz, rp, bg, out = new("TexCoord"), new("Mapping"), new("TexNoise"), new("ValToRGB"), new("Background"), new("OutputWorld")
    mp.name, mp.inputs["Scale"].default_value = "Clouds", (1.35, 1.35, 3.0)
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value, nz.inputs["Roughness"].default_value, nz.inputs["Distortion"].default_value = 1.5, 12, .6, .35
    e = rp.color_ramp.elements
    e.new(.55)
    for x, (at, c) in zip(e, ((.36, dark), (.51, mid), (.68, light))):
        x.position, x.color = at, (*c, 1)
    dot, pw, mx = new("VectorMath"), new("Math"), new("Mix")
    dot.operation, pw.operation, pw.inputs[1].default_value = "DOT_PRODUCT", "POWER", 40
    dot.inputs[1].default_value = SUN
    mx.data_type, mx.blend_type, mx.inputs[7].default_value = "RGBA", "SCREEN", (*sun, 1)
    clamp = new("Clamp")
    for a, o, b, i in ((co, 0, mp, 0), (mp, 0, nz, 0), (nz, 0, rp, 0), (co, 0, dot, 0), (dot, 1, clamp, 0), (clamp, 0, pw, 0), (pw, 0, mx, 0), (rp, 0, mx, 6), (mx, 2, bg, 0), (bg, 0, out, 0)):
        t.links.new(a.outputs[o], b.inputs[i])
    bg.inputs[1].default_value = power
    col = group("Light")
    for name, d, energy, c, wide in (("Sun", SUN + Z * .25, key * 1.5, sun, .06), ("Morning", V((.8, -.6, .45)), key * .8, (.86, .93, 1) if mood == "storm" else sun, .35), ("Sky light", V((-.1, -.8, .75)), key * .5, (.74, .83, 1), .9), ("Rim", V((-.8, .45, .5)), key * .8, (.8, .87, 1), .3)):
        l = bpy.data.lights.new(name, "SUN"); l.energy, l.color, l.angle = energy, c, wide
        o = bpy.data.objects.new(name, l); o.rotation_euler = V(d).to_track_quat("Z", "Y").to_euler(); col.objects.link(o)


def rain(on=True, strength=.5):
    """Rain in front of the camera, wherever it goes."""
    s, c = bpy.context.scene, _cam()
    if o := bpy.data.objects.get("Rain"):
        bpy.data.objects.remove(o, do_unlink=True)
    if not on:
        return
    n = Nodes("Rain")
    co, turn, nz, few, dim = n.add("TexCoord"), n.add("Mapping"), n.add("TexNoise", Scale=1.0, Detail=1.0), n.add("MapRange"), n.add("Emission")
    n.link(co, "Window", turn, 0); n.link(turn, 0, nz, "Vector"); n.link(nz, 0, few, 0)
    tall = s.render.resolution_y / s.render.resolution_x
    turn.inputs["Scale"].default_value, turn.inputs["Rotation"].default_value = (210 / tall ** .5, 9 * tall ** .5, 1), (0, 0, .1)
    few.inputs[1].default_value, few.inputs[2].default_value, few.inputs[4].default_value = .56, .8, .3 * strength
    dim.inputs[0].default_value = (.42, .52, .6, 1)
    clear, mx = n.add("BsdfTransparent"), n.add("MixShader")
    n.link(few, 0, mx, 0)
    n.t.links.new(clear.outputs[0], mx.inputs[1]); n.t.links.new(dim.outputs[0], mx.inputs[2]); n.t.links.new(mx.outputs[0], n.out.inputs[0])
    if n.t.animation_data:
        n.t.animation_data_clear()
    where = turn.inputs["Location"]
    for f, y in ((s.frame_start, 0), (s.frame_end, 1.7 * (s.frame_end - s.frame_start))):
        where.default_value = (0, y, 0); where.keyframe_insert("default_value", frame=f)
    for q in n.t.animation_data.action.layers[0].strips[0].channelbags[0].fcurves:
        for k in q.keyframe_points:
            k.interpolation = "LINEAR"
    me = bpy.data.meshes.new("Rain"); me.from_pydata([(-3, -3, -1.2), (3, -3, -1.2), (3, 3, -1.2), (-3, 3, -1.2)], [], [(0, 1, 2, 3)]); me.materials.append(n.m)
    n.m.surface_render_method = "BLENDED"
    o = bpy.data.objects.new("Rain", me); (bpy.data.collections.get("Light") or s.collection).objects.link(o)
    o.parent, o.visible_shadow, o.hide_select = c, False, True


# ---------- a scene somebody else made ----------
_HANDLES = {"head": r"head|skull", "jaw": r"jaw|mandible", "wingL": r"(\bl\b|left|port).*wing|wing.*(\bl\b|left|port)", "wingR": r"(\br\b|right|starboard).*wing|wing.*(\br\b|right|starboard)"}
_FLAMES = r"fire|flame|torch|spark|cinder|ember|hearth|pyre|volume"


def _guest():
    """The creature of a file that isn't Viola's: its handles (empties), its root, where it is, how big, which way it looks. None when there is none."""
    import re
    s = bpy.context.scene
    if s.objects.get("Dragon rig"):
        return None
    got = {}
    for part, words in _HANDLES.items():
        got[part] = next((o for o in s.objects if o.type == "EMPTY" and o.children and re.search(words, o.name, re.I)), None)
    if not got["head"]:
        return None
    root = got["head"]
    while root.parent:
        root = root.parent
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ V(q) for o in root.children_recursive if o.type == "MESH" and not o.hide_render and not re.search(_FLAMES, o.name, re.I) and max(o.dimensions) < 60 for q in o.bound_box]
    if not pts:
        return None
    lo, hi = V([min(q[i] for q in pts) for i in range(3)]), V([max(q[i] for q in pts) for i in range(3)])
    mid, top = (lo + hi) / 2, got["head"].matrix_world.translation.copy()
    feet = root.matrix_world.translation
    ahead = V((top.x - feet.x, top.y - feet.y, 0))
    ahead = X.copy() if ahead.length < .01 else (X * (1 if ahead.x > 0 else -1) if abs(ahead.x) > 2 * abs(ahead.y) else ahead.normalized())
    skull = [o.matrix_world @ V(q) for o in got["head"].children_recursive if o.type == "MESH" and not o.hide_render and not re.search(_FLAMES, o.name, re.I) for q in o.bound_box]
    face = sum(skull, V((0, 0, 0))) / len(skull) if skull else top
    return {**got, "root": root, "mid": mid, "size": (hi - lo).length / 2, "face": face, "ahead": ahead}


# view: ahead, to the camera's side, up; how far out it reaches; what it looks at; lens
_AROUND = {"hero": (.5, .86, -.04, .66, "mid", 40), "wide": (.35, .94, .05, 1.05, "mid", 35), "front": (.97, .2, .02, .8, "mid", 45), "side": (0, 1, .02, .62, "mid", 45), "back": (-.75, .6, .3, .7, "mid", 40),
           "high": (.5, .6, .62, .7, "mid", 40), "low": (.7, .62, -.3, .82, "mid", 30), "face": (.55, .83, .04, .26, "face", 70), "eye": (.25, .96, .04, .12, "face", 100), "claws": (.6, .75, .12, .35, "feet", 60)}


def _around(g, view, c):
    """Place, target and lens for a view of a guest, on the side its own camera was made for."""
    a, b, up, reach, what, lens = _AROUND[view]
    home, side = V(c.get("home", [0] * 16)[12:15]), g["ahead"].cross(Z)
    side = side if side.dot(home - g["mid"]) >= 0 else -side
    at = {"mid": g["mid"], "face": g["face"], "feet": g["root"].matrix_world.translation + Z * .4}[what]
    r = bpy.context.scene.render
    half = math.atan(18 / lens * min(r.resolution_x, r.resolution_y) / max(r.resolution_x, r.resolution_y))
    wide = min(1.6 * reach, reach * (1.25 if r.resolution_x < r.resolution_y else 1)) * g["size"]
    return at + (g["ahead"] * a + side * b + Z * up).normalized() * wide / math.tan(half) * .8, at, lens


def _keep_home(c):
    """Remembers how the user's own camera was, before it is moved the first time."""
    if "home" in c or "at" in c:
        return
    bpy.context.view_layer.update()
    c["home"], c["home_lens"] = [x for col in c.matrix_world.col for x in col], c.data.lens
    if c.animation_data and c.animation_data.action:
        c.animation_data.action.use_fake_user = True
        c["home_action"] = c.animation_data.action.name
    for k in c.constraints:
        k.mute = True


def _go_home(c):
    """The camera as the file had it."""
    if "home" not in c:
        return
    c.animation_data_clear(); c.data.animation_data_clear()
    q = c["home"]
    c.matrix_world, c.data.lens = Matrix([q[0:4], q[4:8], q[8:12], q[12:16]]).transposed(), c["home_lens"]
    if a := bpy.data.actions.get(c.get("home_action", "")):
        c.animation_data_create().action = a
    for o in c.children:
        if "home" in o:
            q = o["home"]
            o.matrix_world = c.matrix_world @ Matrix([q[0:4], q[4:8], q[8:12], q[12:16]]).transposed()
            del o["home"]
    for k in c.constraints:
        k.mute = False
    for k in ("home", "at", "shots"):
        if k in c:
            del c[k]


def _cover(c):
    """A sky picture that hangs on the camera has to fill the frame, also a tall one or through a wider lens."""
    r = bpy.context.scene.render
    long = max(r.resolution_x, r.resolution_y)
    bpy.context.view_layer.update()
    for o in c.children:
        if o.type != "MESH" or max(o.dimensions) < 20:
            continue
        here = c.matrix_world.inverted() @ o.matrix_world
        if "home" not in o:
            o["home"] = [x for col in here.col for x in col]
        pts = [here @ V(q) for q in o.bound_box]
        lo, hi = V([min(q[i] for q in pts) for i in range(3)]), V([max(q[i] for q in pts) for i in range(3)])
        need = V([-lo.z * 18 / c.data.lens * x / long * 1.04 for x in (r.resolution_x, r.resolution_y)] + [0])  # half the frame, out there
        if lo.x <= -need.x and hi.x >= need.x and lo.y <= -need.y and hi.y >= need.y:
            continue
        k, mid = max(2 * need.x / (hi.x - lo.x), 2 * need.y / (hi.y - lo.y), 1), (lo + hi) / 2
        flat = V((mid.x, mid.y, 0))
        o.matrix_world = c.matrix_world @ Matrix.Diagonal((k, k, 1, 1)) @ Matrix.Translation(-flat) @ here


def _guest_sky(mood):
    """The mood of a guest scene: its own lamps and sky picture in another colour; flames stay as they are. "storm" is how it was."""
    import re
    looks = {"storm": (1, (1, 1, 1), (1, 1, 1)), "night": (.3, (.45, .62, 1), (.13, .19, .34)), "dawn": (1.0, (1, .7, .46), (1.25, .8, .58)), "fire": (.7, (1, .42, .2), (.75, .26, .13))}
    power, tint, air = looks.get(mood, looks["storm"])
    s = bpy.context.scene
    for o in s.objects:
        if o.type == "LIGHT" and not re.search(_FLAMES, o.name, re.I):
            l = o.data
            if "home" not in l:
                l["home"] = [l.energy, *l.color]
            e, *c = l["home"]
            l.energy, l.color = e * power, [min(x * y, 1) for x, y in zip(c, tint)]
    for o in s.camera.children if s.camera else []:
        for m in o.data.materials if o.type == "MESH" else []:
            tr = m.node_tree
            mx = tr.nodes.get("Viola mood")
            if not mx and (im := next((n for n in tr.nodes if n.type == "TEX_IMAGE"), None)):
                mx = tr.nodes.new("ShaderNodeMix"); mx.name, mx.data_type, mx.blend_type, mx.inputs[0].default_value = "Viola mood", "RGBA", "MULTIPLY", 1
                for l in list(im.outputs[0].links):
                    tr.links.new(mx.outputs[2], l.to_socket)
                tr.links.new(im.outputs[0], mx.inputs[6])
            if mx:
                mx.inputs[7].default_value = (*air, 1)
    _live_view()


def _live_view():
    """Somebody else's scene as it will look, with its light, in the quick renderer."""
    s = bpy.context.scene
    if s.render.engine == "CYCLES":  # too slow to look through while directing
        s["home_engine"], s.render.engine = "CYCLES", "BLENDER_EEVEE"
        print("shown with the quick renderer; own_renderer() brings the file's own back")
    look_through()


def own_renderer():
    """The renderer the file had before Viola showed it live."""
    s = bpy.context.scene
    s.render.engine = s.get("home_engine", s.render.engine)


_CAN = ("breathe", "look", "roar", "snap", "flap", "spread")


def _guest_parts(name, t, k, f, g):
    """What a motion adds to a guest's own movement: {handle: turn} in radians."""
    fade, r = smooth(t, 0, .22) * (1 - smooth(t, .78, 1)) * k, {}
    down, a = g["ahead"].cross(-Z), g["ahead"]  # turning about it opens the jaw or lowers the head
    out = smooth(t, .2, .36) * (1 - smooth(t, .78, 1)) * k
    if name == "breathe":
        r = {"head": down * .02 * math.sin(f * .075) * k, "jaw": down * .02 * (1 + math.sin(f * .075)) * k, "wing": .03 * math.sin(f * .075 - .5) * k}
    elif name == "look":
        side = 1 if a.cross(Z).dot(V(bpy.context.scene.camera.matrix_world.translation) - g["mid"]) < 0 else -1
        r = {"head": Z * .32 * side * fade + a * .1 * fade}
    elif name == "roar":
        r = {"head": down * (-.22 * out) + a * .03 * math.sin(f * 1.35) * out, "jaw": down * (.55 * out + .03 * math.sin(f * 1.35) * out), "wing": .18 * out}
    elif name == "snap":
        r = {"jaw": down * .5 * smooth(t, .1, .34) * (1 - smooth(t, .42, .47)) * k, "head": down * .12 * smooth(t, .25, .42) * (1 - smooth(t, .55, 1)) * k}
    elif name == "flap":
        r = {"wing": .34 * math.sin(f * .3) * fade, "head": down * .03 * math.sin(f * .3 + 1) * fade}
    elif name == "spread":
        r = {"wing": .26 * fade}
    return r


def _guest_bake(g):
    """Viola's motions go into the delta channels: the file's own keys stay as they are, and both add up."""
    s, handles = bpy.context.scene, {"head": g["head"], "jaw": g["jaw"], "wingL": g["wingL"], "wingR": g["wingR"]}
    for o in filter(None, handles.values()):
        for bag in _bags(o):
            for q in [q for q in bag.fcurves if q.data_path == "delta_rotation_euler"]:
                bag.fcurves.remove(q)
        o.delta_rotation_euler = (0, 0, 0)
    rows = motions()
    if not rows:
        return
    for f in range(s.frame_start, s.frame_end + 1, 2):
        total = {k: V((0, 0, 0)) for k in handles}
        for name, a, z, k, speed in rows:
            if a <= f <= z:
                for part, v in _guest_parts(name, (f - a) / max(z - a, 1), k, f * speed, g).items():
                    if part == "wing":
                        for side in ("wingL", "wingR"):
                            if o := handles[side]:
                                left = 1 if (o.matrix_world.translation - g["mid"]).dot(Z.cross(g["ahead"])) > 0 else -1
                                total[side] += g["ahead"] * v * left
                    else:
                        total[part] += v
        for k, o in handles.items():
            if o:
                o.delta_rotation_euler = total[k]; o.keyframe_insert("delta_rotation_euler", frame=f)


def _bags(o):
    """Where the keys of an object are kept."""
    a = o.animation_data and o.animation_data.action
    return [b for l in a.layers for st in l.strips for b in st.channelbags] if a else []


def _actor():
    """The one who moves: Viola's dragon, or the guest's root."""
    if rig := bpy.data.objects.get("Dragon rig"):
        return rig
    if g := _guest():
        return g["root"]
    if "design" in bpy.context.scene:  # still a draft: to move it needs its skeleton
        return dragon(.3)
    raise ValueError("there is no creature here that Viola can move: it needs a dragon of Viola's or handles named head, jaw, wing")


def about():
    """What this file has: cameras, named moments, and what of the creature can move."""
    s, g = bpy.context.scene, _guest()
    print("cameras:", ", ".join(o.name for o in s.objects if o.type == "CAMERA"), "| moments:", ", ".join(f"{m.name} {m.frame}" for m in s.timeline_markers) or "none",
          "| motions:", ", ".join(_CAN if g else MOTIONS), "| its own animation stays" if g else "")


def go_to(moment):
    """Jumps to a frame, or to a named moment of the film."""
    s = bpy.context.scene
    if not isinstance(moment, (int, float)):
        found = [m for m in s.timeline_markers if str(moment).lower() in m.name.lower()]
        if not found:
            raise ValueError(f"no moment {moment!r}; there are: {', '.join(m.name for m in s.timeline_markers) or 'none'}")
        moment = found[0].frame
    s.frame_set(int(moment))


def use_camera(name):
    """Looks through another camera of the file: its number (1, 2, ...) or part of its name."""
    s = bpy.context.scene
    all_ = [o for o in s.objects if o.type == "CAMERA"]
    c = all_[name - 1] if isinstance(name, int) and 0 < name <= len(all_) else next((o for o in all_ if str(name).lower() in o.name.lower()), None)
    if not c:
        raise ValueError(f"no camera {name!r}; there are: {', '.join(o.name for o in all_)}")
    s.camera = c
    look_through()


# ---------- the camera ----------
VIEWS = {"hero": ((12.6, -12.2, .7), (1.2, 0, 2.7), 27), "face": ((8.6, -4.6, 2.9), (4.75, -.05, 3.05), 46), "eye": ((6.7, -2.6, 3.15), (4.78, -.3, 3.17), 75),
         "low": ((10.2, -7.6, -3.4), (2.4, 0, 2.3), 30), "wide": ((14.5, -20, 1.8), (1.6, 0, 2.3), 36), "front": ((14.5, -2.4, 1.6), (2.6, 0, 2.7), 45),
         "back": ((-12, -9, 6.5), (2, 0, 2.4), 32), "high": ((10.5, -10, 10.5), (1.6, 0, 1.8), 34), "side": ((1.9, -17.5, 1.9), (1.9, 0, 2.4), 34), "claws": ((6.8, -4.6, .9), (2.5, -.9, .1), 50), "tall": ((11.6, -7.6, -.9), (.75, -.1, 3.1), 27)}


def _aim(o, at):
    q = (V(at) - o.location).to_track_quat("-Z", "Y")
    o.rotation_mode = "QUATERNION"
    if o.rotation_quaternion.dot(q) < 0:
        q.negate()
    o.rotation_quaternion = q


def _where_head(p):
    """A place next to the resting head, carried to where the head is at this moment."""
    rig, p = bpy.data.objects.get("Dragon rig"), V(p) + HEAD - BASE["HEAD"]
    if not rig:
        return p
    bpy.context.view_layer.update()
    b = rig.pose.bones["head"]
    return b.matrix @ b.bone.matrix_local.inverted() @ V(p)


def _cam():
    """The scene's camera, made when there is none."""
    s = bpy.context.scene
    c = s.camera or s.objects.get("Camera")
    if c is None:
        c = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera")); s.collection.objects.link(c)
    s.camera, c.data.clip_end = c, 900
    return c


def _nudge(c, closer, higher, right, lens):
    """Moves the camera about what it looks at; in a close-up a step is smaller."""
    if "at" not in c:  # somebody else's camera: about what it looks at now, as far away as the creature is
        _keep_home(c)
        g, m = _guest(), c.matrix_world.copy()
        look = -(m.to_3x3() @ Z).normalized()
        c.location, c["at"] = m.translation, m.translation + look * max((g["mid"] - m.translation).dot(look) if g else 8.0, .5)
    at = V(c["at"])
    away = V(c.location) - at
    step = min(away.length / 12, 1.0)
    c.location = at + away * (1 - closer) + Z * higher * step + away.cross(Z).normalized() * -right * step
    if lens:
        c.data.lens = lens
    _aim(c, at)
    if c.data.dof.use_dof:
        c.data.dof.focus_object, c.data.dof.focus_distance = None, (V(c.location) - at).length
    if "home" in c:
        _cover(c)


def _place(c, view):
    """The camera at a named view, close ones where the head is now."""
    if g := _guest():
        _keep_home(c)
        loc, at, c.data.lens = _around(g, view, c)
        c["at"], c.location = V(at), loc
        return _cover(c)
    _shape(_look())
    r = bpy.context.scene.render
    loc, at, c.data.lens = VIEWS["tall" if view == "hero" and r.resolution_x < r.resolution_y else view]
    if r.resolution_x > r.resolution_y and view not in ("face", "eye", "claws"):  # a wide picture has room at the sides
        loc = V(at) + (V(loc) - V(at)) * .8
    if view in ("face", "eye"):
        loc, at = _where_head(loc), _where_head(at)
    c["at"], c.location = V(at), loc


def _shots(c):
    import json
    return json.loads(c.get("shots", "[]"))


def _key_shots(c, shots):
    """Writes a camera journey into the film; it is written again when the dragon moves differently."""
    import json
    s = bpy.context.scene
    now = s.frame_current
    _keep_home(c)
    c.animation_data_clear(); c.data.animation_data_clear()
    c["shots"] = json.dumps(shots)
    for f, view, *how in shots:
        s.frame_set(f)
        _place(c, view); _nudge(c, *how)
        c.keyframe_insert("location", frame=f); c.keyframe_insert("rotation_quaternion", frame=f); c.data.keyframe_insert("lens", frame=f)
        if c.data.dof.use_dof:
            c.data.dof.keyframe_insert("focus_distance", frame=f)
    s.frame_set(now)


def camera(view="hero", closer=0.0, higher=0.0, right=0.0, lens=None):
    """Puts the camera: a view by name, or view=None to change the present one, a journey as a whole.
    closer in parts (.2 = 20 %), higher and right in metres."""
    c = _cam()
    if _guest():
        _live_view()
    if view == "original":
        return _go_home(c)
    if view and view not in VIEWS:
        raise ValueError(f"no view {view!r}; there are: {', '.join(VIEWS)}")
    if view is None and (shots := _shots(c)):
        return _key_shots(c, [[f, v, 1 - (1 - a) * (1 - closer), b + higher, d + right, lens or e] for f, v, a, b, d, e in shots])
    if view:
        _keep_home(c)
        c.animation_data_clear(); c.data.animation_data_clear()
        c["shots"] = "[]"
        _place(c, view)
    _nudge(c, closer, higher, right, lens)


def look_through(shading="RENDERED"):
    """The 3D view shows the film as the camera sees it. shading "SOLID" is quick, "MATERIAL" in between."""
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            for sp in a.spaces:
                if sp.type == "VIEW_3D":
                    sp.shading.type = shading
                    region = next((r for r in a.regions if r.type == "WINDOW"), None)
                    if sp.local_view and region:  # the view shows one thing alone: back to the whole scene, at once
                        view = bpy.context.preferences.view
                        smooth, view.smooth_view = view.smooth_view, 0
                        with bpy.context.temp_override(window=w, screen=w.screen, area=a, region=region):
                            bpy.ops.view3d.localview(frame_selected=False)
                        view.smooth_view = smooth
                    sp.region_3d.view_perspective = "CAMERA"
                    sp.overlay.show_overlays = shading != "RENDERED"
                    if region:
                        with bpy.context.temp_override(window=w, screen=w.screen, area=a, region=region):
                            if bpy.ops.view3d.view_center_camera.poll():
                                bpy.ops.view3d.view_center_camera()  # the picture as large as the view allows


def say(*words):
    """What a script wants to tell."""
    print(*words)


def show_bones(on=True):
    """The skeleton over the dragon, as animators see it."""
    look_through("SOLID" if on else "RENDERED")
    if g := _guest():
        for o in [g["root"], *g["root"].children_recursive]:
            if o.type == "EMPTY":
                o.hide_viewport, o.show_in_front, o.show_name = not on, on, on
        return print("this file has no skeleton, but handles: they are shown")
    if not (rig := bpy.data.objects.get("Dragon rig")):
        raise ValueError("there is no skeleton in this scene")
    rig.hide_viewport = not on


def play():
    """Plays the film in the 3D view; play again stops it."""
    bpy.ops.screen.animation_play()


def camera_move(shots):
    """A camera journey: [(1, "eye"), (72, "face"), (192, "hero", .1)] - frame, view and how much closer, eased in between."""
    if bad := [x[1] for x in shots if x[1] not in VIEWS]:
        raise ValueError(f"no view {bad[0]!r}; there are: {', '.join(VIEWS)}")
    _key_shots(_cam(), [[int(f), v, closer[0] if closer else 0, 0, 0, None] for f, v, *closer in shots])
    bpy.context.scene.frame_set(int(shots[0][0]))


def film(seconds=8, vertical=True, fps=24, quality="good"):
    """Size, length and quality of the film: quality "draft", "good" or "best" (Cycles, slow)."""
    s = bpy.context.scene
    if not _guest():  # a guest's film keeps its own length
        s.render.fps, s.frame_start, s.frame_end = fps, 1, int(seconds * fps)
    s.render.resolution_x, s.render.resolution_y = (1080, 1920) if vertical else (1920, 1080)
    s.render.resolution_percentage = 50 if quality == "draft" else 100
    s.render.engine = "CYCLES" if quality == "best" else "BLENDER_EEVEE"
    if quality == "best":
        s.cycles.device, s.cycles.samples, s.cycles.use_denoising = "GPU", 96, True
    else:
        s.eevee.taa_render_samples = 16 if quality == "draft" else 48
        s.eevee.use_raytracing = quality != "draft"
        s.eevee.use_shadows = True
        s.eevee.volumetric_tile_size, s.eevee.volumetric_samples = "8" if quality == "draft" else "4", 96
        s.eevee.use_volume_custom_range, s.eevee.volumetric_start, s.eevee.volumetric_end = True, 1.0, 42.0
    s.view_settings.view_transform = "AgX"
    s.view_settings.look = "AgX - Medium High Contrast"


# ---------- motions ----------
MOTIONS = {"breathe": "chest and neck rise and fall", "look": "the head turns to the camera and back", "roar": "rears up, opens the mouth wide, shakes", "flap": "beats the wings",
           "spread": "opens the wings wide and holds them", "tail": "the tail swings slowly", "prowl": "lowers the head and sways like a hunter", "fire": "breathes fire", "snap": "a quick bite",
           "rocks": "stones break off under the claws"}

def _parts(name, t, k, f):
    """What a motion turns at this moment: {bone: V(roll x, pitch y, yaw z)} in radians; t runs 0..1, f is the frame."""
    fade = smooth(t, 0, .22) * (1 - smooth(t, .78, 1)) * k
    neck = ["neck2", "neck3", "neck4", "neck5"]
    r = {}

    def put(bone, x=0.0, y=0.0, z=0.0):
        r[bone] = r.get(bone, V((0, 0, 0))) + V((x, y, z))

    if name == "breathe":
        w = math.sin(f * .075) * k
        put("spine2", y=-.02 * w); put("neck1", y=.018 * w); put("neck3", y=.03 * w); put("head", y=-.03 * w); put("jaw", y=.035 * (w + k))
        for s, side in ((1, "L"), (-1, "R")):
            put("wing1" + side, x=.035 * w * s); put("wing2" + side, x=.03 * math.sin(f * .075 - .6) * k * s)
    elif name == "look":
        for b in neck:
            put(b, z=-.17 * fade)
        put("head", z=-.32 * fade, x=.12 * fade, y=-.1 * fade)
    elif name in ("roar", "fire"):
        back = smooth(t, 0, .2) * (1 - smooth(t, .24, .36)) * k
        out = smooth(t, .26, .38) * (1 - smooth(t, .8, 1)) * k
        shake = math.sin(f * 1.35) * out
        for b in neck:
            put(b, y=-.2 * back - (.07 if name == "roar" else .03) * out, z=.012 * shake - (.17 if name == "fire" else .1) * out)
        put("neck1", y=-.12 * back); put("head", y=.25 * back - (.55 if name == "roar" else .36) * out, x=.03 * shake); put("jaw", y=.12 * back + .5 * out + .035 * shake)
        for s, side in ((1, "L"), (-1, "R")):
            put("wing1" + side, x=.22 * out * s); put("wing2" + side, x=.12 * out * s + .02 * shake)
    elif name in ("flap", "spread"):
        for s, side in ((1, "L"), (-1, "R")):
            w = math.sin(f * .3) if name == "flap" else -.8
            lag = math.sin(f * .3 - .8) if name == "flap" else -.5
            put("wing1" + side, x=-.42 * w * fade * s, z=-.1 * fade * s); put("wing2" + side, x=-.3 * lag * fade * s)
            for n in range(1, 5):
                late = math.sin(f * .3 - 1.2 - .12 * n) if name == "flap" else -.2
                put(f"finger{n}{side}", x=-.16 * late * fade * s)
        if name == "flap":
            put("spine2", y=.05 * math.sin(f * .3 + 1) * fade); put("neck3", y=-.05 * math.sin(f * .3 + 1) * fade)
    elif name == "tail":
        for n in range(1, 7):
            put(f"tail{n}", x=.085 * math.sin(f * .06 - n * .7) * k, y=.05 * math.sin(f * .045 - n * .6) * k)
    elif name == "prowl":
        for n, b in enumerate(neck):
            put(b, y=.09 * fade, z=.1 * math.sin(f * .07 - n * .5) * fade)
        put("head", y=-.2 * fade, z=.1 * math.sin(f * .07 - 2) * fade); put("spine2", y=.05 * fade)
        for s, side in ((1, "L"), (-1, "R")):
            put("wing1" + side, x=.15 * fade * s)
    elif name == "snap":
        go = smooth(t, .25, .42) * (1 - smooth(t, .55, 1)) * k
        for b in neck:
            put(b, y=(-.1 * smooth(t, 0, .25) * (1 - smooth(t, .25, .4)) + .1 * go))
        put("jaw", y=.45 * smooth(t, .1, .34) * (1 - smooth(t, .42, .47)) * k)
    return r


def motion(name, start=1, end=None, strength=1.0, speed=1.0):
    """Adds a motion between two frames; motions add up. speed .5 = half as fast. The same name again replaces the earlier one there. See MOTIONS."""
    if name not in MOTIONS:
        raise ValueError(f"no motion {name!r}; there are: {', '.join(MOTIONS)}")
    rig, end = _actor(), end or bpy.context.scene.frame_end
    if _guest() and name not in _CAN:
        raise ValueError(f"{name!r} doesn't work in this file; its creature can: {', '.join(_CAN)}." + (" It has its own fire: play it, or go_to() the moment" if name == "fire" else ""))
    rows = [m for m in rig.get("motions", "").split(";") if m and not (m.split(",")[0] == name and int(m.split(",")[1]) < end and int(m.split(",")[2]) > start)]
    rows.append(f"{name},{int(start)},{int(end)},{strength},{speed}")
    rig["motions"] = ";".join(rows)
    _bake(rig)


def stop_motion(name=None):
    """Takes one motion away, or all of them."""
    rig = _actor()
    rig["motions"] = ";".join(m for m in rig.get("motions", "").split(";") if m and name and m.split(",")[0] != name)
    _bake(rig)


def motions():
    """What moves now: [(name, start, end, strength, speed)]."""
    return [(a, int(b), int(c), float(d), float(e[0]) if e else 1.0) for a, b, c, d, *e in (m.split(",") for m in _actor().get("motions", "").split(";") if m)]


def _bake(rig):
    """Writes all motions together into the bones, every second frame."""
    if g := _guest():
        _guest_bake(g)
        if (c := bpy.context.scene.camera) and (shots := _shots(c)):
            _key_shots(c, shots)
        return
    s, rows = bpy.context.scene, motions()
    rig.animation_data_clear()
    _shape(_look())
    turn = {b.name: b.bone.matrix_local.to_3x3().inverted() for b in rig.pose.bones}
    for b in rig.pose.bones:
        b.rotation_mode, b.rotation_quaternion = "QUATERNION", (1, 0, 0, 0)
    used = set()
    for f in range(s.frame_start, s.frame_end + 1, 2):
        total = {}
        for name, a, z, k, speed in rows:
            if a <= f <= z:
                for b, v in _parts(name, (f - a) / max(z - a, 1), k, f * speed).items():
                    total[b] = total.get(b, V((0, 0, 0))) + v
        used |= set(total)
        for b in used:
            if b not in rig.pose.bones:
                continue
            v, p = total.get(b, V((0, 0, 0))), rig.pose.bones[b]
            p.rotation_quaternion = Quaternion(turn[b] @ v.normalized(), v.length) if v.length > 1e-5 else Quaternion()
            p.keyframe_insert("rotation_quaternion", frame=f)
    _fire([(a, z) for n, a, z, k, _ in rows if n == "fire"])
    if (c := s.camera) and (shots := _shots(c)):
        _key_shots(c, shots)
    _rocks([a for n, a, z, k, _ in rows if n == "rocks"])


def _fire_material(length):
    """Glowing gas in a cone along Y: hot in the middle, torn at the edge, streaming outwards."""
    m = bpy.data.materials.get("Dragon fire") or bpy.data.materials.new("Dragon fire")
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    new = lambda k: t.nodes.new("ShaderNode" + k)

    def math_(op, a, b=0.0):
        n = new("Math"); n.operation = op
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                t.links.new(v, n.inputs[i])
        return n.outputs[0]

    co, sep, mp, nz, out, vol, rp = new("TexCoord"), new("SeparateXYZ"), new("Mapping"), new("TexNoise"), new("OutputMaterial"), new("VolumePrincipled"), new("ValToRGB")
    t.links.new(co.outputs["Object"], sep.inputs[0]); t.links.new(co.outputs["Object"], mp.inputs[0]); t.links.new(mp.outputs[0], nz.inputs["Vector"])
    mp.name, mp.inputs["Scale"].default_value = "Stream", (1.15, .5, 1.15)
    nz.inputs["Scale"].default_value, nz.inputs["Detail"].default_value, nz.inputs["Roughness"].default_value, nz.inputs["Distortion"].default_value = 1.25, 5, .62, .7
    x, y, z = sep.outputs
    wide = math_("ADD", math_("MULTIPLY", y, .135), .1)
    away = math_("DIVIDE", math_("SQRT", math_("ADD", math_("MULTIPLY", x, x), math_("MULTIPLY", z, z))), wide)
    torn = math_("MULTIPLY", math_("SUBTRACT", nz.outputs[0], .5), math_("ADD", math_("MULTIPLY", y, .42), .9))
    d = math_("ADD", math_("SUBTRACT", math_("SUBTRACT", 1.0, away), math_("MULTIPLY", math_("DIVIDE", y, length), .62)), torn)
    d.node.use_clamp = True
    power = new("Value"); power.name = "Fire power"
    d = math_("MULTIPLY", d, power.outputs[0])
    e = rp.color_ramp.elements
    e.new(.3); e.new(.62)
    for el, (at, c) in zip(e, ((0, (.4, .02, .001)), (.26, (1, .13, .003)), (.55, (1, .33, .02)), (.9, (1, .66, .2)))):
        el.position, el.color = at, (*c, 1)
    t.links.new(d, rp.inputs[0]); t.links.new(rp.outputs[0], vol.inputs["Emission Color"])
    t.links.new(math_("MULTIPLY", math_("POWER", d, 1.6), 9.5), vol.inputs["Emission Strength"])
    t.links.new(math_("MULTIPLY", d, .9), vol.inputs["Density"])
    vol.inputs["Color"].default_value = (.03, .015, .01, 1)
    t.links.new(vol.outputs[0], out.inputs["Volume"])
    return m, mp, power


def _fire(times):
    """Fire out of the mouth, its light and sparks, for each (start, end)."""
    col = group("Fire")
    if not times:
        return
    s, rig, L = bpy.context.scene, bpy.data.objects["Dragon rig"], 8.5
    m, stream, power = _fire_material(L)
    if m.node_tree.animation_data:
        m.node_tree.animation_data_clear()
    cone, seg = Mesh("Dragon fire"), 20
    for j in range(9):
        y = L * j / 8
        for k in range(seg):
            q = 2 * math.pi * k / seg
            cone.v.append(V((math.cos(q), 0, math.sin(q))) * (.3 + y * .36) + Y * y); cone.w.append({})
    for j in range(8):
        for k in range(seg):
            cone.f.append((j * seg + k, (j + 1) * seg + k, (j + 1) * seg + (k + 1) % seg, j * seg + (k + 1) % seg))
    cone.f += [tuple(range(seg)), tuple(reversed(range(8 * seg, 9 * seg)))]
    lamp = bpy.data.lights.new("Fire light", "POINT")
    lamp.color, lamp.shadow_soft_size, lamp.energy = (1, .36, .08), .6, 0
    lo = bpy.data.objects.new("Fire light", lamp); col.objects.link(lo)
    fire, bone = cone.done(m, col, False), rig.data.bones["head"].length
    for o, at in ((fire, (0, .95 * BIG, -.36 * BIG)), (lo, (0, 3.2, .1))):
        o.parent, o.parent_type, o.parent_bone, o.location = rig, "BONE", "head", V(at) - Y * bone
    knob, flow = power.outputs[0], stream.inputs["Location"]
    random.seed(5)
    spark = Nodes("Sparks", (1, .3, .05)); spark.b.inputs["Emission Color"].default_value = (1, .3, .04, 1); spark.b.inputs["Emission Strength"].default_value = 14
    now, hidden = s.frame_current, []
    fire.rotation_euler = (.05, 0, 0)  # between the jaws, not along the snout
    for a, z in times:
        f0, f1 = a + int((z - a) * .32), a + int((z - a) * .8)
        for f, v, sy in ((f0 - 1, 0, .1), (f0 + 9, 1, 1), (f1 - 4, 1, 1), (f1 + 8, 0, 1)):
            knob.default_value = v; knob.keyframe_insert("default_value", frame=f)
            fire.scale = (1, sy, 1); fire.keyframe_insert("scale", frame=f)
        for f in range(f0, f1 + 10, 3):
            flow.default_value = (.02 * (f - f0), -.155 * (f - f0), 0); flow.keyframe_insert("default_value", frame=f)
            lamp.energy = random.uniform(1100, 1900) if f0 + 3 < f < f1 else 0; lamp.keyframe_insert("energy", frame=f)
        hidden += [(f0 - 1, False), (f1 + 9, True)]
        s.frame_set((f0 + f1) // 2)
        h = rig.matrix_world @ rig.pose.bones["head"].matrix
        mouth, d = h @ V((0, 1.7 * BIG, -.5)), (h.to_3x3() @ V((0, 1, .05))).normalized()
        for q in range(110):
            k = Mesh("Flame spark"); k.ball((0, 0, 0), random.uniform(.007, .024), None, 6)
            o = k.done(spark.m, col, False)
            v, g0 = (d + V([random.gauss(0, .16) for _ in range(3)])) * random.uniform(3.5, 7), random.randint(f0 + 5, max(f1 - 3, f0 + 6))
            for g in range(0, 33, 8):
                u = g / 24
                o.location = mouth + v * u * (1 - .3 * u) + Z * (.9 * u * u) + V((math.sin(q + u * 7), math.cos(q * 2 + u * 6), 0)) * .12 * u
                o.scale = [max(1 - g / 32, 0)] * 3
                if g == 0:  # a streak along its way, as a camera sees a fast spark
                    for x in o.data.vertices:
                        x.co += v.normalized() * x.co.dot(v.normalized()) * 4
                o.keyframe_insert("location", frame=g0 + g); o.keyframe_insert("scale", frame=g0 + g)
            for g, off in ((s.frame_start - 1, True), (g0, False), (g0 + 32, True)):
                o.hide_render = o.hide_viewport = off
                o.keyframe_insert("hide_render", frame=g); o.keyframe_insert("hide_viewport", frame=g)
    for f, off in [(s.frame_start - 1, True)] + hidden:
        fire.hide_render = fire.hide_viewport = off
        fire.keyframe_insert("hide_render", frame=f); fire.keyframe_insert("hide_viewport", frame=f)
    s.frame_set(now)


def _rocks(starts):
    """Stones break off the rim and fall."""
    col = group("Falling stones")
    random.seed(11)
    mat = bpy.data.materials.get("Tower stone")
    for a in starts:
        for q in range(26):
            m, s = Mesh("Stone"), random.uniform(.05, .22)
            box(m, (0, 0, 0), (s, s * random.uniform(.6, 1), s * .8), rough=s * .2)
            o = m.done(mat, col, False)
            ang = random.choice((-1, 1)) * math.atan2(1.1, 2.4) + random.uniform(-.35, .35)
            p, v, f0 = V((math.cos(ang) * 2.8, math.sin(ang) * 2.8, random.uniform(-.7, .1))), V((math.cos(ang), math.sin(ang), .4)) * random.uniform(.4, 1.3), a + random.randint(0, 40)
            spin = [random.uniform(-4, 4) for _ in range(3)]
            for g in range(0, 49, 4):
                t = g / 24
                o.location = p + v * t - Z * 4.9 * t * t; o.rotation_euler = [x * t for x in spin]
                o.keyframe_insert("location", frame=f0 + g); o.keyframe_insert("rotation_euler", frame=f0 + g)


# ---------- building blocks for anything else ----------
def start_empty():
    """Takes away Blender's own start cube, light and camera when nobody has touched them; never anything of the user's."""
    for name, at in (("Cube", (0, 0, 0)), ("Light", (4.0762, 1.0055, 5.9039)), ("Camera", (7.3589, -6.9258, 4.9583))):
        o = bpy.context.scene.objects.get(name)
        if o and (o.location - V(at)).length < .01 and not o.animation_data and (o.type != "MESH" or len(o.data.vertices) == 8):
            bpy.data.objects.remove(o, do_unlink=True)


def _part(name, verts, faces, material, at, bevel=0.0, smooth_=True):
    me = bpy.data.meshes.new(name)
    me.from_pydata([V(v) for v in verts], [], faces)
    me.polygons.foreach_set("use_smooth", [smooth_] * len(faces))
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    o.location = at
    if material:
        me.materials.append(material)
    if bevel:
        b = o.modifiers.new("Soft edges", "BEVEL"); b.width, b.segments, b.limit_method = bevel, 3, "ANGLE"
        o.modifiers.new("Clean light", "WEIGHTED_NORMAL")
    return o


def lathe(name, profile, material=None, at=(0, 0, 0), soft=True):
    """A turned shape (cup, vase, bottle, lamp, pawn, wheel): profile [(radius, height), ...] from the bottom outside, up, over the rim
    and down inside. at = where its height 0 is."""
    p = curve([(r, 0, z) for r, z in profile], len(profile) * 8) if soft else [V((r, 0, z)) for r, z in profile]
    seg, v, f = 64, [], []
    for q in p:
        v += [(max(q.x, 0) * math.cos(2 * math.pi * k / seg), max(q.x, 0) * math.sin(2 * math.pi * k / seg), q.z) for k in range(seg)]
    for j in range(len(p) - 1):
        f += [(j * seg + k, j * seg + (k + 1) % seg, (j + 1) * seg + (k + 1) % seg, (j + 1) * seg + k) for k in range(seg)]
    return _part(name, v, f, material, at)


def block(name, size, material=None, at=(0, 0, 0), bevel=.02):
    """A box with soft edges; size (x, y, z), at = its middle."""
    x, y, z = (s / 2 for s in size)
    v = [(a * x, b * y, c * z) for a in (-1, 1) for b in (-1, 1) for c in (-1, 1)]
    return _part(name, v, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)], material, at, min(bevel, min(size) * .45))


def wood(colour=(.27, .12, .045), name="Wood"):
    n = Nodes(name, rough=.45)
    co, mp, nz, fine = n.add("TexCoord"), n.add("Mapping"), n.add("TexNoise", Scale=2.2, Detail=8.0, Distortion=1.4), n.add("TexNoise", Scale=9.0, Detail=10.0)
    mp.inputs["Scale"].default_value = (.7, 7, 7)
    n.link(co, "Object", mp, "Vector"); n.link(mp, 0, nz, "Vector"); n.link(mp, 0, fine, "Vector")
    c = n.ramp((.3, [x * .4 for x in colour]), (.52, colour), (.72, [min(x * 1.7, 1) for x in colour]))
    n.link(nz, 0, c, 0); n.link(c, 0, n.b, "Base Color")
    b = n.add("Bump", Strength=.25, Distance=.01)
    n.link(fine, 0, b, "Height"); n.link(b, 0, n.b, "Normal")
    return n.m


def metal(colour=(1, .62, .2), rough=.18, name="Gold"):
    """gold by default; silver (.8, .8, .82), copper (.9, .4, .25), iron (.2, .2, .21)."""
    n = Nodes(name, colour, rough, 1.0)
    z, r = n.add("TexNoise", Scale=6.0, Detail=8.0), n.add("MapRange")
    r.inputs[3].default_value, r.inputs[4].default_value = rough * .6, rough * 1.7
    n.link(z, 0, r, 0); n.link(r, 0, n.b, "Roughness")
    return n.m


def glass(colour=(1, 1, 1), name="Glass"):
    n = Nodes(name, colour, .02)
    n.b.inputs["Transmission Weight"].default_value, n.b.inputs["IOR"].default_value = 1, 1.45
    return n.m


def paint(colour, rough=.4, name="Paint"):
    """Any plain colour: plastic, cloth, skin of a toy."""
    return Nodes(name, colour, rough).m


def studio(warm=False, size=3.0, at=(0, 0, .8)):
    """Floor, backdrop, three soft lamps and a camera round something about size metres wide whose middle is at."""
    s, k = bpy.context.scene, size / 3
    if not s.objects.get("Studio floor"):
        prof = [(-40, 0), (3, 0), (4.6, .25), (5.6, 1.2), (6, 2.8), (6, 40)]
        p = curve([(0, y, z) for y, z in prof], 40)
        v = [(x, q.y * k, q.z * k) for q in p for x in (-60 * k, 60 * k)]
        _part("Studio floor", v, [(2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2) for i in range(len(p) - 1)], paint((.16, .09, .055) if warm else (.2, .205, .215), .75, "Backdrop"), (0, 0, 0))
        for name, loc, watt, wide, c in (("Key lamp", (-3.2, -3, 4.4), 420, 2.2, (1, .74, .46) if warm else (1, .96, .9)), ("Fill lamp", (4, -2.6, 2.2), 90, 3, (1, .82, .62) if warm else (.8, .88, 1)),
                                         ("Rim lamp", (2.2, 3.6, 3.8), 380, 1.2, (1, .6, .3) if warm else (.9, .95, 1))):
            l = bpy.data.lights.new(name, "AREA"); l.energy, l.size, l.color = watt * k * k, wide * k, c
            o = bpy.data.objects.new(name, l); s.collection.objects.link(o)
            o.location = V(loc) * k + V((at[0], at[1], 0)); o.rotation_euler = (o.location - V(at)).to_track_quat("Z", "Y").to_euler()
    c = _cam()
    c["shots"], c["at"], c.data.lens = "[]", V(at), 50
    c.location = V(at) + V((3.2, -5.2, 2.3)) * k * (1.5 if s.render.resolution_y > s.render.resolution_x else 1)
    _aim(c, at)
    s.view_settings.view_transform, s.view_settings.look = "AgX", "AgX - Medium High Contrast"
    s.eevee.use_raytracing = True
    look_through("RENDERED")


def _seen(c, pts):
    """Which part of these points is in the camera's picture."""
    from bpy_extras.object_utils import world_to_camera_view
    bpy.context.view_layer.update()
    q = [world_to_camera_view(bpy.context.scene, c, p) for p in pts]
    return sum(0 <= p.x <= 1 and 0 <= p.y <= 1 and p.z > 0 for p in q) / max(len(q), 1)


def check_view(names):
    """New things the camera doesn't show: Viola's own camera turns to them and steps back until they fit, the user's stays and it is said."""
    s = bpy.context.scene
    c = s.camera
    things = [o for n in names if (o := s.objects.get(n)) and o.type in ("MESH", "CURVE", "FONT", "SURFACE", "META") and max(o.dimensions) < 30]
    if not c or not things or _shots(c) or c.animation_data:
        return
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ V(x) for o in things for x in o.bound_box]
    if _seen(c, pts) >= .6:
        return
    if "at" not in c:
        print("careful: the camera doesn't show the new things (it is the user's own camera, so it stays where it is)")
        return
    for o in s.objects:  # what was in the picture stays in it
        box = [o.matrix_world @ V(x) for x in o.bound_box] if o.type == "MESH" and o not in things and max(o.dimensions) < 30 else []
        pts += box if box and _seen(c, box) > .5 else []
    lo, hi = V([min(p[i] for p in pts) for i in range(3)]), V([max(p[i] for p in pts) for i in range(3)])
    at, far = (lo + hi) / 2, max((hi - lo).length, .3)
    for i in range(24):
        c.location = at + V((3.2, -5.2, 2.3)).normalized() * far * (1.2 + .2 * i)
        _aim(c, at)
        if _seen(c, pts) == 1:
            break
    c["at"], c.data.clip_start = at, min(c.data.clip_start, far / 20)
    print("the camera looked past the new things, so it was turned to them")


def show_new(names):
    """New things are shown in colour and as a whole, unless the film camera is looking already."""
    check_view(names)
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type != "VIEW_3D" and not (a.type == "CONSOLE" and any(x.type == "VIEW_3D" for x in a.spaces)):
                continue
            sp = next(x for x in a.spaces if x.type == "VIEW_3D")
            if sp.shading.type == "SOLID":
                sp.shading.type = "MATERIAL"
            r3 = sp.region_3d
            if r3 and r3.view_perspective != "CAMERA":
                pts = [o.matrix_world @ V(c) for n in names if (o := bpy.context.scene.objects.get(n)) and o.type in ("MESH", "CURVE", "FONT", "SURFACE", "META") for c in o.bound_box]
                if pts:
                    lo, hi = V([min(p[i] for p in pts) for i in range(3)]), V([max(p[i] for p in pts) for i in range(3)])
                    r3.view_location, r3.view_distance = (lo + hi) / 2, max((hi - lo).length * 1.5, .5)


# ---------- everything at once, and the pictures ----------
_OURS = ("Dragon", "Castle", "Light", "Fire", "Falling stones")


def _strangers(s):
    """Is there anything in this scene that Viola's film didn't make?"""
    ours = {o.name for n in _OURS if n in bpy.data.collections for o in bpy.data.collections[n].objects}
    return any(o.name not in ours and o.name not in ("Cube", "Light", "Camera", "Rain") for o in s.objects)


def _own_scene(name):
    """A new scene; everything that is there stays as it is, in its own."""
    for n in _OURS:
        if g := bpy.data.collections.get(n):
            g.name = "Earlier " + n.lower()
    for n in ("Dragon rig", "Rain"):
        if o := bpy.data.objects.get(n):
            o.name = "Earlier " + n.lower()
    bpy.ops.scene.new(type="EMPTY")
    bpy.context.scene.name = name
    print("made in a new scene; the old one is untouched")


def dragon_scene(seconds=8, vertical=True, mood="storm", detail=1.0):
    """The whole film: dragon, castle, sky, camera and motions, ready to play."""
    s = bpy.context.scene
    if _strangers(s):
        _own_scene("Dragon film")
    else:
        for o in list(s.objects):
            bpy.data.objects.remove(o, do_unlink=True)
    film(seconds, vertical)
    sky(mood); camera("hero"); rain(mood == "storm"); look_through("MATERIAL"); _show()
    castle(); _show()
    dragon(detail); _show()
    show_reel()
    look_through()


def _show():
    """Draws the window now, so the scene is seen growing while it is built."""
    if not bpy.app.background:
        bpy.context.view_layer.update()
        with contextlib.redirect_stdout(io.StringIO()):
            bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=1)


def show_reel():
    """The standard film: eye, face, pull back, roar with fire."""
    e = bpy.context.scene.frame_end
    rig = bpy.data.objects["Dragon rig"]
    rig["motions"] = f"breathe,1,{e},1;tail,1,{e},1;look,{int(e * .26)},{int(e * .56)},.55;rocks,{int(e * .5)},{e},1;spread,{int(e * .45)},{e},1;fire,{int(e * .5)},{e},1"
    _bake(rig)
    camera_move([(1, "eye"), (int(e * .2), "eye", .14), (int(e * .4), "face"), (int(e * .6), "hero"), (e, "hero", .07)])
    bpy.context.scene.frame_set(int(e * .88))


def ideas():
    """What the dragon could do next, for the user to choose from."""
    now = {m[0] for m in motions()}
    print("; ".join(f"{k}: {v}" for k, v in MOTIONS.items() if k not in now), "| moving now:", ", ".join(sorted(now)) or "nothing")


def _folder():
    import os
    p = os.path.join(os.path.expanduser("~"), "Videos", "Viola")
    os.makedirs(p, exist_ok=True)
    return p


def _name(name):
    """A plain file name, so a picture can't land in another folder."""
    return "".join(c for c in str(name) if c.isalnum() or c in " -_").strip()[:60] or "dragon"


def picture(name="dragon", frame=None):
    """Renders one picture into Videos/Viola and says where it is."""
    s = bpy.context.scene
    if frame:
        s.frame_set(frame)
    s.render.image_settings.media_type = "IMAGE"
    s.render.image_settings.file_format = "PNG"
    s.render.filepath = _folder() + "/" + _name(name) + ".png"
    bpy.ops.render.render(write_still=True)
    print("saved", s.render.filepath)


def render_film(name="dragon"):
    """Renders the whole film as mp4 into Videos/Viola. Blender shows its progress window meanwhile; Esc stops it."""
    s = bpy.context.scene
    s.render.image_settings.media_type = "VIDEO"
    s.render.image_settings.file_format = "FFMPEG"
    s.render.ffmpeg.format, s.render.ffmpeg.codec, s.render.ffmpeg.constant_rate_factor = "MPEG4", "H264", "HIGH"
    s.render.filepath = _folder() + "/" + _name(name) + ".mp4"
    if bpy.app.background:
        bpy.ops.render.render(animation=True)
        print("saved", s.render.filepath)
    else:
        bpy.ops.render.render("INVOKE_DEFAULT", animation=True)  # goes on by itself, however long it takes
        print("rendering", s.frame_end - s.frame_start + 1, "frames has started; it will be in", s.render.filepath)
