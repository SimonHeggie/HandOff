"""2D rig staged in a .blend: PACKAGE SKELETON.json PICTURES OUT.blend [check=1]

Runs inside a background Blender started with --factory-startup. It reads a skeleton JSON through the
neutral rig and builds the same rig out of Blender's own parts: an armature in the front view plane,
one textured mesh per picture weighted to it, one Action per animation, and Blender IK constraints
where the rig has them, their Influence keyed like the rig's IK mix. Nothing here is specific to one
document type: whatever the neutral rig holds is staged.

A 2D bone can shear and a Blender bone cannot. A bone that shears is therefore two bones: the named
one turns and scales, and a child ``<name>.s`` turns once more, which shears whatever it carries.
A limb under IK gets plain chain bones (``IK <name>``) that Blender's solver turns, and the limb's
own bones ride on them. With ``check=1`` the staged meshes are measured against the rig on every frame.
"""
import re
import bpy, sys, math, runpy
from pathlib import Path
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index('--') + 1:]
ROOT = Path(argv[0]); sys.path.insert(0, str(ROOT.parent))
runpy.run_path(str(ROOT / 'worker.py'), run_name='handoff_tool_bootstrap')
from handoff.formats.rig import model, spine

SOURCE, PICTURES, OUT = Path(argv[1]), Path(argv[2]), Path(argv[3])
opt = dict(a.split('=', 1) for a in argv[4:])
K = 0.01                       # metres per rig pixel
LAYER = 0.002                  # metres between one slot and the next, towards the camera


def say(*a):
    print('RIGBLEND', *a, flush=True)


rig = spine.read(SOURCE, PICTURES)
rig.check()
NB = len(rig.bones)


def m3(m):
    o = model.apply(m, 0, 0); x = model.apply(m, 1, 0); y = model.apply(m, 0, 1)
    return np.array([[x[0] - o[0], y[0] - o[0], o[0]], [x[1] - o[1], y[1] - o[1], o[1]], [0, 0, 1.0]])


def frame_of(origin, direction):
    n = math.hypot(*direction) or 1.0
    c, s = direction[0] / n, direction[1] / n
    return np.array([[c, -s, origin[0]], [s, c, origin[1]], [0, 0, 1.0]])


setup = [m3(m) for m in model.world_matrices(rig, ik=False)]
REST = [frame_of(w[:2, 2], w[:2, 0] if np.hypot(*w[:2, 0]) > 1e-6 else (1, 0)) for w in setup]
LENGTH = [max(b.length * float(np.hypot(*setup[i][:2, 0])), 4.0) for i, b in enumerate(rig.bones)]

# ---- what there is to play: every animation, sampled on whole frames
FPS = rig.fps or 30.0
PLAYS = []
for animation in rig.animations:
    count = max(1, round(animation.duration * FPS))
    PLAYS.append((animation, [f / FPS for f in range(count + 1)]))
if not PLAYS:
    PLAYS.append((None, [0.0]))


def worlds(animation, time):
    return [m3(m) for m in model.world_matrices(rig, animation, time, ik=False)]


# ---- IK limbs: chain bones the solver turns
LIMB = {}                      # rig bone -> (constraint index, place in chain)
for ci, c in enumerate(rig.constraints):
    for k, b in enumerate(c.bones):
        LIMB[b] = (ci, k)


def joint_after(ci, k, w):
    """Canvas point the chain bone ``k`` of constraint ``ci`` ends on, for the bone worlds ``w``."""
    c = rig.constraints[ci]
    if k + 1 < len(c.bones):
        return w[c.bones[k + 1]][:2, 2]
    b = c.bones[k]
    return (w[b] @ np.array([rig.bones[b].length, 0, 1.0]))[:2]


HREST, HLEN = {}, {}
for b, (ci, k) in LIMB.items():
    o, q = setup[b][:2, 2], joint_after(ci, k, setup)
    HREST[b] = frame_of(o, q - o); HLEN[b] = max(float(np.hypot(*(q - o))), 1.0)


def split(L, before):
    """(turn, scale along, scale across, second turn) with L = R(turn) S R(second turn), nearest to ``before``."""
    U, S, Vt = np.linalg.svd(L)
    s1, s2 = float(S[0]), float(S[1])
    if np.linalg.det(U) < 0: U[:, 1] *= -1; s2 = -s2
    if np.linalg.det(Vt) < 0: Vt[1, :] *= -1; s2 = -s2
    a, b = math.atan2(U[1, 0], U[0, 0]), math.atan2(Vt[1, 0], Vt[0, 0])
    if abs(s1 - s2) < 1e-7 * max(s1, 1e-9):             # no squash at all: the two turns are free to share
        b0 = before[3] if before else 0.0
        options = [(a + b - b0, s1, s2, b0)]
    else:
        h = math.pi / 2
        options = [(a, s1, s2, b), (a + math.pi, s1, s2, b + math.pi), (a + h, s2, s1, b - h), (a - h, s2, s1, b + h)]

    def near(x, ref):
        return ref + (x - ref + math.pi) % (2 * math.pi) - math.pi
    if before:
        options = [(near(o[0], before[0]), o[1], o[2], near(o[3], before[3])) for o in options]
        return min(options, key=lambda o: abs(o[0] - before[0]) + abs(o[3] - before[3]))
    options = [(near(o[0], 0), o[1], o[2], near(o[3], 0)) for o in options]
    return min(options, key=lambda o: abs(o[3]))


# ---- every bone's channels on every frame of every animation
# TRACK[name] = per animation, per frame: (x, y, turn, scale along, scale across); parents by name
PARENT, FRAMEOF, BLEN, TRACK, DEFORM = {}, {}, {}, {}, {}
names = set()


def unique(name):
    while name in names:
        name += '_'
    names.add(name); return name


for b in rig.bones:
    names.add(b.name)
order = []                                              # (blender bone, kind, rig bone)
for i, b in enumerate(rig.bones):
    if i in LIMB:
        order.append((unique('IK ' + b.name), 'chain', i))
    order.append((b.name, 'bone', i))
INNER = {}                                              # rig bone -> name of its shearing child, when it needs one
CHAIN = {i: n for n, kind, i in order if kind == 'chain'}

results = {n: [] for n, _, _ in order}
inner_turns = {}
pose_now = {}                                           # per (animation index): filled frame by frame
shears = np.zeros(NB, bool)
passes = []
for ani, (animation, times) in enumerate(PLAYS):
    per_frame = []
    for t in times:
        w = worlds(animation, t)
        pose = [w[i] @ np.linalg.inv(setup[i]) @ REST[i] for i in range(NB)]   # what each deforming bone must be
        chain_pose = {}
        local = {}
        for i, b in enumerate(rig.bones):
            p = b.parent
            under = pose[p] @ np.linalg.inv(REST[p]) if p is not None else np.eye(3)
            if i in LIMB:
                ci, k = LIMB[i]
                G = under @ HREST[i]
                if k > 0:
                    # Rides the chain bone before it, without that bone's stretch (Inherit Scale: None), so the
                    # solver meets plain rigid bones: it starts where the stretched bone ends and turns with it.
                    prev = rig.constraints[ci].bones[k - 1]
                    P = chain_pose[prev]
                    at = (P @ np.linalg.inv(HREST[prev]) @ HREST[i])[:2, 2]
                    turn = math.atan2(P[1, 0], P[0, 0]) + math.atan2(HREST[i][1, 0], HREST[i][0, 0]) - math.atan2(HREST[prev][1, 0], HREST[prev][0, 0])
                    G = np.array([[math.cos(turn), -math.sin(turn), at[0]], [math.sin(turn), math.cos(turn), at[1]], [0, 0, 1.0]])
                o = np.linalg.inv(G) @ np.append(w[i][:2, 2], 1.0)
                q = np.linalg.inv(G) @ np.append(joint_after(ci, k, w), 1.0)
                d = q[:2] - o[:2]
                turn, stretch = math.atan2(d[1], d[0]), float(np.hypot(*d)) / HLEN[i]
                A = np.array([[math.cos(turn) * stretch, -math.sin(turn), o[0]], [math.sin(turn) * stretch, math.cos(turn), o[1]], [0, 0, 1.0]])
                chain_pose[i] = G @ A
                local[('chain', i)] = (o[0], o[1], turn, stretch, 1.0)
                under = chain_pose[i] @ np.linalg.inv(HREST[i])
            A = np.linalg.inv(under @ REST[i]) @ pose[i]
            local[('bone', i)] = A
            c0, c1 = A[:2, 0], A[:2, 1]
            if abs(float(c0 @ c1)) > 1e-5 * max(float(np.hypot(*c0) * np.hypot(*c1)), 1e-9):
                shears[i] = True
        per_frame.append(local)
    passes.append(per_frame)

for n, kind, i in order:
    if kind == 'bone' and shears[i]:
        INNER[i] = unique(rig.bones[i].name + '.s')
for ani, per_frame in enumerate(passes):
    for n, kind, i in order:
        rows, turns, before = [], [], None
        for local in per_frame:
            if kind == 'chain':
                x, y, turn, s, _ = local[('chain', i)]
                if rows:
                    turn = rows[-1][2] + (turn - rows[-1][2] + math.pi) % (2 * math.pi) - math.pi
                rows.append((x, y, turn, s, 1.0)); continue
            A = local[('bone', i)]
            if i in INNER:
                before = split(A[:2, :2], before)
                rows.append((A[0, 2], A[1, 2], before[0], before[1], before[2])); turns.append(before[3])
            else:
                c0 = A[:2, 0]; sx = float(np.hypot(*c0)) or 1e-9
                turn = math.atan2(c0[1], c0[0])
                if rows:
                    turn = rows[-1][2] + (turn - rows[-1][2] + math.pi) % (2 * math.pi) - math.pi
                rows.append((A[0, 2], A[1, 2], turn, sx, float(np.linalg.det(A[:2, :2])) / sx))
        results[n].append(rows)
        if kind == 'bone' and i in INNER:
            inner_turns.setdefault(INNER[i], []).append(turns)

# ---- the scene
for ob in list(bpy.data.objects):
    bpy.data.objects.remove(ob, do_unlink=True)
scene = bpy.context.scene
scene.render.fps = round(FPS); scene.render.resolution_x, scene.render.resolution_y = int(rig.width), int(rig.height)
scene.render.resolution_percentage = 100; scene.render.film_transparent = True
scene.render.engine = 'BLENDER_EEVEE'
scene.view_settings.view_transform = 'Standard'       # pictures are finished pixels: show them as they are
bpy.context.preferences.edit.keyframe_new_interpolation_type = 'LINEAR'

arm_data = bpy.data.armatures.new(rig.name + ' Rig')
arm = bpy.data.objects.new(rig.name + ' Rig', arm_data)
rig_collection = bpy.data.collections.new('Rig'); scene.collection.children.link(rig_collection)
rig_collection.objects.link(arm)
arm.show_in_front = True; arm_data.display_type = 'STICK'
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')


def place(name, rest, length, parent):
    eb = arm_data.edit_bones.new(name)
    c, s = rest[0, 0], rest[1, 0]
    eb.head = (0, 0, 0); eb.tail = (0, 1, 0)
    eb.matrix = Matrix(((0, c, -s, rest[0, 2] * K), (-1, 0, 0, 0), (0, s, c, rest[1, 2] * K), (0, 0, 0, 1)))
    eb.length = max(length * K, 0.005)
    if parent:
        eb.parent = arm_data.edit_bones[parent]
    eb.use_connect = False; eb.inherit_scale = 'FULL'
    return eb


def deform_name(i):
    return INNER.get(i, rig.bones[i].name)


for n, kind, i in order:
    b = rig.bones[i]
    above = deform_name(b.parent) if b.parent is not None else None
    if kind == 'chain':
        ci, k = LIMB[i]
        if k > 0:
            above = CHAIN[rig.constraints[ci].bones[k - 1]]
        chain_bone = place(n, HREST[i], HLEN[i], above)
        if k > 0:
            chain_bone.inherit_scale = 'NONE'
    else:
        place(n, REST[i], LENGTH[i], CHAIN.get(i, above))
        if i in INNER:
            place(INNER[i], REST[i], LENGTH[i] * 0.5, n)
bpy.ops.object.mode_set(mode='POSE')
for pb in arm.pose.bones:
    pb.rotation_mode = 'XYZ'
shown = {}
for label in ('Bones', 'IK', 'Shear helpers'):
    shown[label] = arm_data.collections.new(label)
shown['Shear helpers'].is_visible = False
for n, kind, i in order:
    bone = arm_data.bones[n]
    is_target = any(c.target == i for c in rig.constraints)
    shown['IK' if kind == 'chain' or is_target else 'Bones'].assign(bone)
    bone.use_deform = kind == 'bone' and i not in INNER
    if kind == 'bone' and i in INNER:
        shown['Shear helpers'].assign(arm_data.bones[INNER[i]])
for ci, c in enumerate(rig.constraints):
    last = arm.pose.bones[CHAIN[c.bones[-1]]]
    con = last.constraints.new('IK'); con.name = c.name
    con.target = arm; con.subtarget = rig.bones[c.target].name; con.chain_count = len(c.bones); con.use_stretch = False

# ---- pictures
materials = {}


def material(picture, blend):
    key = (picture, blend if blend in ('additive', 'multiply') else 'normal')
    if key in materials:
        return materials[key]
    mat = bpy.data.materials.new(picture if key[1] == 'normal' else f'{picture} ({key[1]})'); mat.use_nodes = True
    nt = mat.node_tree; nt.nodes.clear()
    tex = nt.nodes.new('ShaderNodeTexImage'); info = nt.nodes.new('ShaderNodeObjectInfo'); times = nt.nodes.new('ShaderNodeMath'); times.operation = 'MULTIPLY'
    emit = nt.nodes.new('ShaderNodeEmission'); clear = nt.nodes.new('ShaderNodeBsdfTransparent'); mix = nt.nodes.new('ShaderNodeMixShader'); out = nt.nodes.new('ShaderNodeOutputMaterial')
    for k, node in enumerate((tex, info, times, emit, clear, mix, out)):
        node.location = (k * 220 - 600, 0 if k % 2 else -160)
    source = rig.pictures[picture].file
    if source and Path(source).exists():
        tex.image = bpy.data.images.load(str(source)); tex.image.pack()
        tex.image.alpha_mode = 'STRAIGHT'
    tex.extension = 'CLIP'
    nt.links.new(tex.outputs['Color'], emit.inputs['Color'])
    nt.links.new(tex.outputs['Alpha'], times.inputs[0]); nt.links.new(info.outputs['Alpha'], times.inputs[1])
    nt.links.new(times.outputs[0], mix.inputs['Fac']); nt.links.new(clear.outputs[0], mix.inputs[1]); nt.links.new(emit.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs['Surface'])
    if key[1] == 'additive':                     # light added to what is behind: the picture, dimmed by its alpha, over a clear surface
        add = nt.nodes.new('ShaderNodeAddShader'); nt.links.new(times.outputs[0], emit.inputs['Strength'])
        nt.links.new(clear.outputs[0], add.inputs[0]); nt.links.new(emit.outputs[0], add.inputs[1]); nt.links.new(add.outputs[0], out.inputs['Surface'])
    elif key[1] == 'multiply':                   # what is behind, tinted by the picture: a clear surface coloured white to picture by alpha
        tint = nt.nodes.new('ShaderNodeMix'); tint.data_type = 'RGBA'; tint.inputs['A'].default_value = (1, 1, 1, 1)
        nt.links.new(times.outputs[0], tint.inputs['Factor']); nt.links.new(tex.outputs['Color'], tint.inputs['B'])
        nt.links.new(tint.outputs['Result'], clear.inputs['Color']); nt.links.new(clear.outputs[0], out.inputs['Surface'])
    mat.surface_render_method = 'BLENDED'; mat.use_backface_culling = False
    materials[key] = mat
    return mat


pictures = bpy.data.collections.new('Pictures'); scene.collection.children.link(pictures)
LAYERS = {}                                              # one collection per layer, in drawing order (back first)
def layer_collection(slot_name):
    """Pieces of one layer ('Torso.p00', 'Torso.p01.out') share that layer's collection."""
    label = re.sub(r'\.p\d+(\.out)?$', '', slot_name) or slot_name
    if label not in LAYERS:
        LAYERS[label] = bpy.data.collections.new(label); pictures.children.link(LAYERS[label])
    return LAYERS[label]
MESHES = []                                              # (object, slot index, part)
loose = 0.0
skipped_blend = set()
for si, slot in enumerate(rig.slots):
    if slot.blend not in ('normal', 'additive', 'multiply'):
        skipped_blend.add(slot.blend)
    for part in slot.parts:
        if part.kind == 'mesh':
            points = part.points; tris = [tuple(part.triangles[k:k + 3]) for k in range(0, len(part.triangles) - 2, 3)]
            uvs = [(part.uvs[2 * k], 1.0 - part.uvs[2 * k + 1]) for k in range(len(points))]
        else:
            local = model.local_matrix(part.x, part.y, part.rotation, part.scale_x, part.scale_y, 0.0, 0.0)
            w, h = part.width / 2, part.height / 2
            corners = [model.apply(local, x, y) for x, y in ((-w, -h), (w, -h), (w, h), (-w, h))]
            points = [[(slot.bone, x, y, 1.0)] for x, y in corners]; tris = [(0, 1, 2), (0, 2, 3)]; uvs = [(0, 0), (1, 0), (1, 1), (0, 1)]
        at = []
        for influences in points:
            spots = [(setup[bone] @ np.array([x, y, 1.0]))[:2] for bone, x, y, _ in influences]
            total = sum(wt for *_, wt in influences) or 1.0
            mean = sum(s * wt for s, (*_, wt) in zip(spots, influences)) / total
            loose = max(loose, max(float(np.hypot(*(s - mean))) for s in spots))
            at.append(mean)
        mesh = bpy.data.meshes.new(part.name)
        mesh.from_pydata([(p[0] * K, -si * LAYER, p[1] * K) for p in at], [], tris)
        layer = mesh.uv_layers.new(name='UVMap')
        for loop in mesh.loops:
            layer.data[loop.index].uv = uvs[loop.vertex_index]
        mesh.materials.append(material(part.picture, slot.blend))
        ob = bpy.data.objects.new(part.name, mesh); layer_collection(slot.name).objects.link(ob)
        for vi, influences in enumerate(points):
            for bone, _, _, wt in influences:
                name = deform_name(bone)
                group = ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)
                group.add([vi], wt, 'ADD')
        mod = ob.modifiers.new('Rig', 'ARMATURE'); mod.object = arm
        ob.parent = arm
        ob.color = tuple(slot.colour)
        if slot.shown != part.name:
            ob.hide_render = True; ob.hide_viewport = True
        MESHES.append((ob, si, part))
for n in INNER.values():
    arm_data.bones[n].use_deform = True
for i in INNER:
    arm_data.bones[rig.bones[i].name].use_deform = False

# ---- one Action per animation
START = 1
actions = []
SHAPED = {}                                              # mesh object -> {animation name: its shape key names}
for ani, (animation, times) in enumerate(PLAYS):
    if animation is None:
        break
    action = bpy.data.actions.new(animation.name); action.use_fake_user = True
    arm.animation_data_create(); arm.animation_data.action = action
    for fi, t in enumerate(times):
        frame = START + fi
        for n, kind, i in order:
            x, y, turn, s1, s2 = results[n][ani][fi]
            pb = arm.pose.bones[n]
            pb.location = (0.0, x * K, y * K); pb.rotation_euler = (turn, 0.0, 0.0); pb.scale = (1.0, s1, s2)
            pb.keyframe_insert('location', frame=frame); pb.keyframe_insert('rotation_euler', frame=frame); pb.keyframe_insert('scale', frame=frame)
        for n, rows in inner_turns.items():
            pb = arm.pose.bones[n]; pb.rotation_euler = (rows[ani][fi], 0.0, 0.0); pb.keyframe_insert('rotation_euler', frame=frame)
        for ci, c in enumerate(rig.constraints):
            mix = model.sample(animation.ik.get(ci), t, (c.mix, 1.0))[0]
            con = arm.pose.bones[CHAIN[c.bones[-1]]].constraints[c.name]
            con.influence = mix; con.keyframe_insert('influence', frame=frame)
    fades = {si: keys for si, keys in animation.colours.items() if keys}
    for ob, si, part in MESHES:
        if si not in fades:
            continue
        ob.animation_data_create(); ob.animation_data.action = action
        for fi, t in enumerate(times):
            ob.color = tuple(model.sample(fades[si], t, tuple(rig.slots[si].colour)))
            ob.keyframe_insert('color', frame=START + fi)
    # Mesh keys: the rig moves single mesh points on top of the bones, and a point bound to several bones can sit in a
    # different place for each of them. Blender binds a point in one place. So each frame gets a shape key, worked back
    # through the skinning: with the bones where they are on that frame, every point lands where the rig puts it.
    w_at = [worlds(animation, t) for t in times]
    for ob, si, part in MESHES:
        if part.kind != 'mesh':
            continue
        rest = [v.co.copy() for v in ob.data.vertices]
        blocks = []
        for fi, t in enumerate(times):
            want = model.mesh_points(rig, si, part, animation, t, model.world_matrices(rig, animation, t, ik=False))
            moved, far = [], 0.0
            for vi, influences in enumerate(part.points):
                skin = np.zeros((3, 3))
                for bone, x, y, wt in influences:
                    skin += wt * (w_at[fi][bone] @ np.linalg.inv(setup[bone]))
                total = sum(wt for *_, wt in influences) or 1.0
                try:
                    skin = skin / total                  # Blender shares a point's weights out to one
                    place = np.linalg.solve(skin[:2, :2], np.array(want[vi]) - skin[:2, 2])
                except np.linalg.LinAlgError:
                    place = np.array((rest[vi].x / K, rest[vi].z / K))
                far = max(far, abs(place[0] - rest[vi].x / K), abs(place[1] - rest[vi].z / K))
                moved.append((place[0] * K, rest[vi].y, place[1] * K))
            if far < 0.02:
                blocks.append(None); continue
            if ob.data.shape_keys is None:
                ob.shape_key_add(name='Basis')
            block = ob.shape_key_add(name=f'{animation.name} {START + fi:03d}'); block.value = 0.0
            for vi, co in enumerate(moved):
                block.data[vi].co = co
            blocks.append(block)
        key = ob.data.shape_keys
        if key is None:
            continue
        key.animation_data_create(); key.animation_data.action = action
        own = {b.name: fi for fi, b in enumerate(blocks) if b is not None}
        for block in key.key_blocks[1:]:
            if block.name not in own:
                continue
            for fi in range(len(times)):
                value = 1.0 if own[block.name] == fi else 0.0
                if fi and fi + 1 < len(times) and value == 0.0 and abs(own[block.name] - fi) > 1:
                    continue                             # only the frames around its own need a key
                block.value = value; block.keyframe_insert('value', frame=START + fi)
        SHAPED.setdefault(ob.name, {})[animation.name] = set(own)
    for time, name in animation.events:
        marker = action.pose_markers.new(name); marker.frame = START + round(time * FPS)
    actions.append((action, len(times)))
    say('ACTION', animation.name, 'frames', START, 'to', START + len(times) - 1, 'events', len(animation.events))

# a shape key that belongs to one animation rests at zero in every other one
for ob, si, part in MESHES:
    key = ob.data.shape_keys
    if key is None:
        continue
    for action, _ in actions:
        mine = SHAPED.get(ob.name, {}).get(action.name, set())
        others = [b for b in key.key_blocks[1:] if b.name not in mine]
        if not others:
            continue
        key.animation_data.action = action
        slot = next((sl for sl in action.slots if sl.target_id_type == 'KEY' and sl.name_display == key.name), None)
        if slot is not None:
            key.animation_data.action_slot = slot
        for block in others:
            block.value = 0.0; block.keyframe_insert('value', frame=START)


def use(action):
    """Play ``action`` on the armature, on every picture it fades and on every mesh it reshapes."""
    blocks = [arm] + [m[0] for m in MESHES] + [m[0].data.shape_keys for m in MESHES if m[0].data.shape_keys]
    for block in blocks:
        if block.animation_data is None:
            continue
        slot = next((s for s in action.slots if s.target_id_type == block.id_type and s.name_display == block.name), None)
        if slot is not None:
            block.animation_data.action = action
            block.animation_data.action_slot = slot
        elif block is not arm:
            block.animation_data.action = None


if actions:
    use(actions[0][0])
    scene.frame_start, scene.frame_end = START, START + actions[0][1] - 1
scene.frame_set(scene.frame_start)

cam_data = bpy.data.cameras.new('Camera'); cam_data.type = 'ORTHO'; cam_data.ortho_scale = max(rig.width, rig.height) * K
cam = bpy.data.objects.new('Camera', cam_data); rig_collection.objects.link(cam); scene.camera = cam
cam.location = ((rig.x + rig.width / 2) * K, -10.0, (rig.y + rig.height / 2) * K); cam.rotation_euler = (math.pi / 2, 0, 0)
cam_data.clip_end = 100
for screen in bpy.data.screens:
    for area in screen.areas:
        for space in area.spaces:
            if space.type == 'VIEW_3D':
                space.shading.type = 'MATERIAL'; space.region_3d.view_perspective = 'CAMERA'; space.overlay.show_floor = False

say('STAGED bones', len(arm_data.bones), 'of them shear helpers', len(INNER), 'IK chain bones', len(CHAIN), 'pictures', len(MESHES), 'IK constraints', len(rig.constraints),
    'actions', [a.name for a, _ in actions])
if loose > 0.05:
    say('NOTE mesh points bound to several bones disagree at rest by up to', round(loose, 2), 'px; Blender binds a point in one place')
if skipped_blend:
    say('NOTE blend modes not staged:', ', '.join(sorted(skipped_blend)))


def measure(label, ik=False):
    worst, where = 0.0, ''
    for ani, (animation, times) in enumerate(PLAYS):
        if animation is None:
            continue
        use(actions[ani][0])
        for fi, t in enumerate(times):
            scene.frame_set(START + fi)
            dg = bpy.context.evaluated_depsgraph_get()
            w = model.world_matrices(rig, animation, t, ik=ik)
            for ob, si, part in MESHES:
                if part.kind != 'mesh' or ob.hide_viewport:
                    continue
                want = model.mesh_points(rig, si, part, animation, t, w)
                got = ob.evaluated_get(dg).data.vertices
                for v, p in zip(got, want):
                    e = math.hypot(v.co.x / K - p[0], v.co.z / K - p[1])
                    if e > worst:
                        worst, where = e, f'{part.name} frame {START + fi} of {animation.name}'
    say('CHECK', label, 'worst mesh point against the rig', round(worst, 3), 'px', where)
    return worst


if opt.get('check') == '1' and actions:
    cons = [arm.pose.bones[CHAIN[c.bones[-1]]].constraints[c.name] for c in rig.constraints]
    for con in cons: con.mute = True
    measure('bone keys only (IK muted)')
    for con in cons: con.mute = False
    if cons:
        measure('as staged (Blender IK against the rig with its IK playing)', ik=True)
    use(actions[0][0]); scene.frame_set(scene.frame_start)

OUT.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.wm.save_as_mainfile(filepath=str(OUT), compress=True)
say('WROTE', OUT)
