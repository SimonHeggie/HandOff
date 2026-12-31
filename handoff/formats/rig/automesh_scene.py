"""AutoMesh scene builder: NAMEDIR NAME OUT [key=value ...]

Runs inside a background Blender on the copy of the scene HandOff saved for the export. It reads the
rendered layer pictures (full canvas, one per layer and frame) and the scene's own meshes, bones and
weights, and writes a skeleton project: one weighted mesh per layer, bones projected to the camera
plane and a baked animation. ``formats/rig/automesh.py`` starts it and reads the result into the
neutral rig, so every 2D Rig document type can be written from it. Nothing is saved to the .blend.

It began as the rig2d prototype (prototypes/rig2d/rig2d.py in the development workspace).

Keys used by HandOff: frames=a-b (the rendered range), ref, poses=auto|all|a,b,c (frames whose
pictures are kept; auto finds them from the scene's actions and motion), posestill and posefar
(pixels), posemax, weld (mesh grid spacing in pixels), budget, fade, trim, ik (find the 3D rig's IK limbs; on by default).
"""
import bpy, sys, json, math, os, re
import numpy as np
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree
from mathutils.geometry import delaunay_2d_cdt
from bpy_extras.object_utils import world_to_camera_view
import OpenImageIO as oiio

argv = sys.argv[sys.argv.index('--') + 1:]
PNGDIR, NAME, OUT = argv[0], argv[1], argv[2]
opt = dict(a.split('=', 1) for a in argv[3:])
scene = bpy.context.scene
REF = int(opt.get('ref', scene.frame_start))
MARGIN = int(opt.get('margin', 3)); ALPHA = float(opt.get('alpha', 0.02))
WELD = float(opt.get('weld', 4)); SIMPLIFY = float(opt.get('simplify', 1.0))
INFL = int(opt.get('influences', 4)); MIN_AREA = float(opt.get('min_area', 12))
F0, F1 = (int(v) for v in opt.get('frames', '%d-%d' % (scene.frame_start, scene.frame_end)).split('-'))
ANIM = opt.get('anim', '1') == '1'
POSES = list(range(F0, F1 + 1))               # frames whose pictures are used; narrowed below when poses= is given
FLAT = float(opt.get('flat', 0.12))             # thickness to length ratio under which a rigid prop counts as flat
ONE = opt.get('one_mesh', '1') == '1'          # one mesh per layer even when the layer has separate islands
ALLBONES = opt.get('allbones', '1') == '1'     # keep every deform bone of the armatures involved
REFIT = float(opt.get('refit', 1))            # pull of the 3D weights during the 2D refit; 0 turns the refit off
SUB = int(opt.get('substeps', 1))               # bone keys per frame, sampled from the real motion between frames
SAME = float(opt.get('same', 0.01))            # two frames of a layer are one picture when under this share of solid pixels differ
DRAWORDER = opt.get('draworder', '1') == '1'   # animate the layer order from 3D depth
TURN = float(opt.get('turn', 0.2))              # facing share under which a tracked surface point is no longer followed
CRUSH = float(opt.get('crush', 0.25))           # a correction may not shrink a triangle below this share of its bone-posed area
SMOOTH = int(opt.get('smooth', 1))              # passes of easing each mesh correction over neighbouring frames
RING = opt.get('ring', '0') == '1'               # a second row of vertices right on the picture's own edge, steered onto the true outline every frame
ROOM = int(opt.get('room', 8))                  # outline margin (px) of layers whose picture changes: texture room for a side that turns into view
CLEAN = opt.get('clean', '0') == '1'             # a still layer that only changes by being shaded ships one unshadowed picture
UNTANGLE = opt.get('untangle', '1') == '1'       # relax vertices of folded triangles on each frame
FILL = opt.get('fill', '1') == '1'               # texels a pose cannot see take the reference picture
BIAS = float(opt.get('bias', 0.3))               # still layers: share of a gap, next to the darker pose, in which its shadowed picture swaps
INWARD = opt.get('inward', '1') == '1'       # outline sits the same margin outside the real edge on every frame, in or out
LIFT_FLOOR = float(opt.get('liftfloor', 0.75)); LIFT_RING = int(opt.get('liftring', 4))     # a relit patch is never darker than this share of the lit surface
FOREIGN = float(opt.get('foreign', 0))          # a layer hands a neighbouring limb's bone to its parent when it moves less than this share of the layer
REGISTER = opt.get('register', '1') == '1'; REG_DEPTH = int(opt.get('regdepth', 8)); REG_SMOOTH = int(opt.get('regsmooth', 4))   # pose pictures' edges slid onto the reference picture's edge
LIFT = opt.get('lift', '0') == '1'             # relight shadow texels that are hidden under a front layer at their own pose
ALLVERTS = set(opt['allverts'].split(',')) if opt.get('allverts') else set()   # layers (or 'all') whose mesh keeps every visible base vertex and edge: no thinning by weights, weld grid or budget
VISCHECK = opt.get('vischeck', '0') == '1'; SEENONLY = opt.get('seenonly', '0') == '1'   # count (and with seenonly, stop following) surface points hidden behind the layer's own geometry at a moment
OWNUV = opt.get('ownuv', '0') == '1'            # pose pictures go into the atlas exactly as rendered; each gets its own copy of the mesh whose UVs carry the pose
EDGEFIT = opt.get('edgefit', '0') == '1'; EDGE_BAND = float(opt.get('edgeband', 8))   # vertices near the edge keep their depth inside the true silhouette on every frame
DEEP = float(opt.get('deep', 0.2))             # moving layers: how much darker than the other poses (0..1) counts as a cast shadow
MOVESWAP = opt.get('moveswap', '0') == '1'   # moving layers also swap picture when the least wrong shadow is showing
PERFRAME = opt.get('perframe', '1') == '1'       # outline follows the real silhouette of the geometry on every frame, not only at the poses
REACH = float(opt.get('reach', 40))             # how far (px) the per-frame outline may travel outward
SNAP = float(opt.get('snap', 12))              # how far (px) an outline vertex may be moved to reach the rendered silhouette; 0 = off
DEFORM = opt.get('deform', '1') == '1'         # mesh correction keys that put vertices on the true surface
SHADOW = opt.get('shadow', '0') == '1'         # split moving shadows out of still layers and let them ride their casters
SHADOW_ONLY = set(opt['shadow_only'].split(',')) if opt.get('shadow_only') else None   # limit the shadow split to these layers
RIDE = float(opt.get('ride', 0))                # px falloff with which a shadow point rides its nearest caster; 0 = shadows stay put
SHADOW_HOLD = float(opt.get('shadow_hold', 0.4)) # share of a gap over which a pose's shadow fades away from its pose
SHADOW_ALL = opt.get('shadow_all', '0') == '1'  # also split layers that move
STAGED = opt.get('staged', '1') == '1'          # fade the next picture in before the last one goes out
UNCOVER = opt.get('uncover', '0') == '1'        # a still layer keeps the parts another layer covered in some poses
EDGE = opt.get('edge', 'pose')                  # outline of a clean picture: 'pose' = from the least covered pose, 'min' = inside every pose
BUDGET = int(opt.get('budget', 300))            # most inner mesh points per layer
DEFORM_MIN = float(opt.get('deform_min', 1.0))  # a layer gets mesh keys only if some vertex needs moving this far (px)
PIECE = float(opt.get('piece', 0.25))           # a connected piece of a mesh counts for a layer from this share of its biggest piece
MEMBER = opt.get('member', '1') == '1'          # work out from the pictures which triangles each layer shows
UNION = opt.get('union', '1') == '1'            # one mesh that holds what every pose shows
PASSES = opt.get('passes', '0') == '1'          # also ship the extra passes of each layer as linked meshes
UNDER = [tuple(x.split(':')) for x in opt['under'].split(',')] if opt.get('under') else []   # under=A:B draws layer A just below layer B
STILL = float(opt.get('still', 2.0))            # mean travel (px) under which a layer counts as still
SHADOW_MIN = float(opt.get('shadow_min', 0.06)) # darkening under this share is paint noise, not shadow
PROPWIN = float(opt.get('propwin', 0.5))        # the same for rigid props
FADEWIN = float(opt.get('fadewin', 0.5))        # share of each gap between pictures spent cross-fading (centred)
FADE = opt.get('fade', '0') == '1'             # cross-fade between frame images instead of a hard switch
TRIM = opt.get('trim', '0') == '1'             # fold bones that never move into their parent
SEQ = opt.get('sequence', '1') == '1'          # one image per frame, pulled back to the reference pose
POSDIR = opt.get('position')                  # folder of 32-bit <NAME>_<Layer>_Position.exr files, optional
VIS = float(opt.get('vis', 4))
CUT = float(opt.get('cut', 0))                  # depth change per pixel of edge that counts as a seam; 0 turns it off
SKIP = set(opt.get('skip', 'Combined').split(','))
MODES = {'add', 'multiply', 'screen', 'overlay', 'softlight', 'hardlight', 'ungroup', 'merge', 'ref', 'ignore'}
def label(name):
    head, _, tail = name.rpartition('.')
    return head if head and tail.lower() in MODES else name
os.makedirs(os.path.join(OUT, 'images'), exist_ok=True)
if 'percent' in opt: scene.render.resolution_percentage = int(opt['percent'])      # in memory only
if 'stretch' in opt: scene.render.frame_map_old, scene.render.frame_map_new = (int(v) for v in opt['stretch'].split(':'))   # in memory only
# over=N: the rendered frames F0..F1 are played across N frames. Bones are sampled from the real motion on every
# one of those N frames (no render needed for that); pictures exist only at the rendered frames and are morphed between.
OVER = int(opt.get('over', 0)); SCALE = 1.0
if OVER and F1 > F0:
    scene.render.frame_map_old, scene.render.frame_map_new = F1 - F0, OVER - 1; SCALE = (OVER - 1) / (F1 - F0)   # in memory only
def st(f): return F0 + (f - F0) * SCALE                 # rendered frame number -> time on the stretched timeline
cam = scene.camera
W = round(scene.render.resolution_x * scene.render.resolution_percentage / 100)
H = round(scene.render.resolution_y * scene.render.resolution_percentage / 100)
if 'canvas' in opt:                                # the pictures' own size (HandOff's Scale and document resolution change it)
    _w, _h = (int(v) for v in opt['canvas'].split('x'))
    if (_w, _h) != (W, H):
        scene.render.resolution_percentage = max(1, round(100 * _w / scene.render.resolution_x))      # in memory only
        W, H = _w, _h
log = []
def say(*a):
    line = ' '.join(str(x) for x in a); print('RIG2D', line); log.append(line)

# ---------------------------------------------------------------- scene helpers
for ob in bpy.data.objects:                      # base mesh: subdivision levels off, in memory only
    for m in ob.modifiers:
        if m.type in ('SUBSURF', 'MULTIRES'): m.levels = 0

def project(co):
    u, v, z = world_to_camera_view(scene, cam, co)
    return u * W - W / 2, v * H, z                # skeleton space: x right, y up, origin bottom centre

# ---------------------------------------------------------------- which frames keep their picture
def action_keys(action):
    """Every keyframe time in an action, whichever way this Blender stores its curves."""
    curves = []
    try:
        for layer in action.layers:
            for strip in layer.strips:
                for bag in getattr(strip, 'channelbags', ()): curves += list(bag.fcurves)
    except AttributeError: pass
    if not curves: curves = list(getattr(action, 'fcurves', ()) or ())
    return [k.co[0] for c in curves for k in c.keyframe_points]

def action_ends():
    """First and last key of every action in use, and the ends of every NLA strip, inside the rendered range."""
    found = set()
    for ob in scene.objects:
        ad = ob.animation_data
        if ad is None: continue
        if ad.action is not None:
            ks = [k for k in action_keys(ad.action) if F0 <= k <= F1]
            if ks: found |= {int(round(min(ks))), int(round(max(ks)))}
        for track in ad.nla_tracks:
            for strip in track.strips: found |= {int(round(v)) for v in (strip.frame_start, strip.frame_end) if F0 <= v <= F1}
    return found

def pose_vector(f):
    """Where the moving things are on frame f, in canvas pixels: every deform bone's two ends and every animated object's origin."""
    scene.frame_set(f); out = []
    for ob in scene.objects:
        if ob.type == 'ARMATURE':
            for pb in ob.pose.bones:
                if pb.bone.use_deform:
                    for co in (pb.head, pb.tail): out += list(project(ob.matrix_world @ co)[:2])
        elif ob.type == 'MESH': out += list(project(ob.matrix_world.translation)[:2])
    return np.array(out, np.float64).reshape(-1, 2)

def find_poses(still, far, most):
    """Frames whose pictures are kept. The bones follow the real motion on every frame, so a picture is only needed
    where the look changes most: where each action starts and ends, where the motion starts, stops or turns back,
    and part way through any move longer than ``far`` pixels. ``still`` is the travel per frame (pixels) under which
    nothing counts as moving."""
    chosen = {F0, F1} | action_ends()
    if F1 - F0 < 2: return sorted(chosen)
    P = {f: pose_vector(f) for f in range(F0, F1 + 1)}
    if not len(P[F0]): return sorted(chosen)
    V = {f: P[f + 1] - P[f] for f in range(F0, F1)}                     # travel from f to f + 1, per tracked point
    speed = {f: float(np.linalg.norm(V[f], axis=1).max()) for f in V}
    for f in range(F0 + 1, F1):
        before, after = speed[f - 1] > still, speed[f] > still
        if before != after: chosen.add(f)                               # starts or stops here
        elif before and after:
            big = (np.linalg.norm(V[f - 1], axis=1) > still) & (np.linalg.norm(V[f], axis=1) > still)
            if big.any() and float((V[f - 1][big] * V[f][big]).sum()) < 0: chosen.add(f)      # turns back here
    while len(chosen) < most:                                           # a long move gets a picture part way
        order_ = sorted(chosen); worst, at = far, None
        for a_, b_ in zip(order_, order_[1:]):
            if b_ - a_ < 2: continue
            d = float(np.linalg.norm(P[b_] - P[a_], axis=1).max())
            if d > worst: worst, at = d, min(range(a_ + 1, b_), key=lambda f: abs(float(np.linalg.norm(P[f] - P[a_], axis=1).max()) - d / 2))
        if at is None: break
        chosen.add(at)
    order_ = sorted(chosen)
    while len(order_) > most:                                           # too many: drop the one whose neighbours are most alike
        k = min(range(1, len(order_) - 1), key=lambda i: float(np.linalg.norm(P[order_[i + 1]] - P[order_[i - 1]], axis=1).max()))
        order_.pop(k)
    return order_

if opt.get('poses') and opt['poses'] != 'all' and ANIM:
    if opt['poses'] == 'auto': POSES = find_poses(float(opt.get('posestill', max(0.5, 0.001 * H))), float(opt.get('posefar', 0.5 * max(W, H))), int(opt.get('posemax', 8)))
    else: POSES = sorted({int(v) for v in opt['poses'].split(',') if F0 <= int(v) <= F1} | {REF})
    scene.frame_set(REF)
    say('POSES', POSES, 'of', F0, 'to', F1)
elif ANIM: say('POSES', POSES, 'of', F0, 'to', F1)
SPARSE = len(POSES) < F1 - F0 + 1

_o = project(cam.matrix_world @ Vector((0, 0, -5))); _x = project(cam.matrix_world @ Vector((1, 0, -5)))
ZS = abs(_x[0] - _o[0]) or 1.0                    # pixels per world unit at 5 units, scales depth for the BVH

def layer_objects(vl):
    """Mesh objects a View Layer renders -> {object: is_holdout}."""
    found = {}
    def walk(lc, hold, indirect):
        if lc.collection.hide_render: return
        hold = lc.holdout; indirect = lc.indirect_only        # each collection carries its own flags
        if not lc.exclude and not indirect:                 # Indirect Only collections are not seen by the camera
            for ob in lc.collection.objects:
                if ob.type == 'MESH' and not ob.hide_render and ob.visible_camera: found[ob] = hold or ob.is_holdout
        for c in lc.children: walk(c, hold, indirect)
    walk(vl.layer_collection, False, False)
    return found

def owner_weights(ob):
    """{(armature, bone): weight} for an object that rides on bones: a bone parent, a Child Of or an Armature
    constraint, on the object itself or on a parent up the chain. None when nothing ties it to a bone."""
    seen = 0
    while ob is not None and seen < 32:
        for c in ob.constraints:
            if c.mute or c.influence < 0.5: continue
            if c.type == 'ARMATURE':
                got = {(t.target, t.subtarget): t.weight for t in c.targets if t.target is not None and t.target.type == 'ARMATURE' and t.subtarget and t.weight > 0}
                if got: return got
            elif c.type in ('CHILD_OF', 'COPY_TRANSFORMS') and getattr(c, 'target', None) is not None and c.target.type == 'ARMATURE' and c.subtarget:
                return {(c.target, c.subtarget): 1.0}
        if ob.parent is not None and ob.parent_type == 'BONE' and ob.parent.type == 'ARMATURE' and ob.parent_bone:
            return {(ob.parent, ob.parent_bone): 1.0}
        ob = ob.parent; seen += 1
    return None

def armature_of(ob):
    for m in ob.modifiers:
        if m.type == 'ARMATURE' and m.object is not None and m.show_render: return m.object
    return None

BONES = {}          # key -> dict(kind, arm, name, parent key)
def bone_key(arm, name):
    key = arm.name + ':' + name if len(ARMS) > 1 else name
    if key not in BONES: BONES[key] = dict(arm=arm, bone=name)
    return key
def object_key(ob):
    key = 'object:' + ob.name
    if key not in BONES: BONES[key] = dict(obj=ob)
    return key
ARMS = [o for o in scene.objects if o.type == 'ARMATURE']

def snapshot(obs, dg):
    """World vertices, triangles and edges of the objects at the current frame."""
    out = {}
    for ob in obs:
        obe = ob.evaluated_get(dg)
        try: me = obe.to_mesh()
        except RuntimeError: continue
        if me is None or not len(me.vertices): obe.to_mesh_clear(); continue
        n = len(me.vertices); co = np.empty(n * 3); me.vertices.foreach_get('co', co)
        mw = np.array(obe.matrix_world); co = co.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]
        me.calc_loop_triangles(); nt = len(me.loop_triangles)
        tri = np.empty(nt * 3, dtype=np.int32); me.loop_triangles.foreach_get('vertices', tri)
        ne = len(me.edges); ed = np.empty(ne * 2, dtype=np.int32); me.edges.foreach_get('vertices', ed)
        out[ob.name] = dict(co=co, tri=tri.reshape(nt, 3), edges=ed.reshape(ne, 2), mesh=me, obe=obe)
    return out

def weights_of(ob, snap):
    """Per vertex {bone key: weight} for one object, from vertex groups or its bone parent."""
    me = snap['mesh']; arm = armature_of(ob); n = len(me.vertices)
    own = owner_weights(ob)
    if own:
        total = sum(own.values()); fallback = {bone_key(a, b): w / total for (a, b), w in own.items()}
        if arm is None and n >= 4:
            # a flat or stick-like prop turning in 3D is an exact 2D affine map, so it gets its own bone under its owner
            c = snap['co'] - snap['co'].mean(0); sv = np.linalg.svd(c, compute_uv=False)
            if sv[0] > 1e-9 and sv[2] / sv[0] < FLAT:
                key = object_key(ob); BONES[key]['owner'] = max(fallback, key=fallback.get); BONES[key]['affine'] = True
                fallback = {key: 1.0}
    else: fallback = {object_key(ob): 1.0}
    if arm is None: return [fallback] * n
    names = {g.index: g.name for g in ob.vertex_groups}
    deform = {b.name for b in arm.data.bones if b.use_deform}
    if ALLBONES:
        for nm in deform: bone_key(arm, nm)
    out = []
    for v in me.vertices:
        d = {}
        for g in v.groups:
            nm = names.get(g.group)
            if nm in deform and g.weight > 0: d[bone_key(arm, nm)] = d.get(bone_key(arm, nm), 0) + g.weight
        t = sum(d.values())
        out.append({k: w / t for k, w in d.items()} if t > 1e-6 else fallback)
    return out

def bone_matrix(key, dg):
    b = BONES[key]; ob = (b['obj'] if 'obj' in b else b['arm']).evaluated_get(dg)
    if not ob.is_evaluated: return None
    if 'obj' in b: return np.array(ob.matrix_world)
    return np.array(ob.matrix_world @ ob.pose.bones[b['bone']].matrix)

def evaluate(frame, with_weights=False):
    """Evaluate the scene once per needed View Layer (an object is only evaluated in a layer that holds it)."""
    co = {}; topo = {}; mats = {}
    for vl, obs in COVER:
        if bpy.context.window is not None: bpy.context.window.view_layer = vl
        scene.frame_set(int(math.floor(frame)), subframe=float(frame - math.floor(frame)))
        dg = bpy.context.evaluated_depsgraph_get() if bpy.context.window is not None else vl.depsgraph
        snap = snapshot(obs, dg)
        for n, sn in snap.items():
            co[n] = sn['co']
            if with_weights: wts[n] = weights_of(all_obs[n], sn); topo[n] = dict(tri=sn['tri'], edges=sn['edges'])
            sn['obe'].to_mesh_clear()
        for key in list(BONES):
            if key not in mats:
                m = bone_matrix(key, dg)
                if m is not None: mats[key] = m
    return co, topo, mats

def proj_np(co):
    """Project an (n,3) world array -> (n,3) skeleton x, y and depth in pixel units."""
    out = np.empty((len(co), 3))
    for i, c in enumerate(co):
        x, y, z = project(Vector(c)); out[i] = (x, y, z * ZS)
    return out

# ---------------------------------------------------------------- image helpers
def read(path):
    cfg = oiio.ImageSpec(); cfg.attribute('oiio:UnassociatedAlpha', 1)      # give the file's own straight colours, never premultiplied
    inp = oiio.ImageInput.open(path, cfg)
    if inp is None: return None
    spec = inp.spec(); px = inp.read_image(0, 0, 0, spec.nchannels, 'uint8'); inp.close()
    return np.asarray(px).reshape(spec.height, spec.width, spec.nchannels)
def readf(path):
    cfg = oiio.ImageSpec(); cfg.attribute('oiio:UnassociatedAlpha', 1)      # give the file's own straight colours, never premultiplied
    inp = oiio.ImageInput.open(path, cfg)
    if inp is None: return None
    spec = inp.spec(); px = inp.read_image(0, 0, 0, spec.nchannels, 'float'); inp.close()
    return np.asarray(px).reshape(spec.height, spec.width, spec.nchannels)
def write(path, px):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    spec = oiio.ImageSpec(px.shape[1], px.shape[0], px.shape[2], 'uint8')
    spec.attribute('oiio:UnassociatedAlpha', 1)                             # the pixels are straight colour: store them untouched
    out = oiio.ImageOutput.create(path); out.open(path, spec); out.write_image(np.ascontiguousarray(px)); out.close()

def dilate(mask, n):
    m = mask.copy()
    for i in range(n):
        p = np.pad(m, 1)
        cross = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
        if i % 2: cross |= p[:-2, :-2] | p[:-2, 2:] | p[2:, :-2] | p[2:, 2:]
        m = cross
    return m

def well_composed(m):
    """Fill pixels so no two regions touch only at a corner (keeps contour tracing unambiguous)."""
    for _ in range(8):
        a, b, c, d = m[:-1, :-1], m[:-1, 1:], m[1:, :-1], m[1:, 1:]
        diag = (a & d & ~b & ~c) | (b & c & ~a & ~d)
        if not diag.any(): break
        m = m.copy(); ys, xs = np.nonzero(diag)
        m[ys, xs] = m[ys + 1, xs] = m[ys, xs + 1] = m[ys + 1, xs + 1] = True
    return m

def rdp(pts, tol):
    """Simplify a closed loop of (x, y) points."""
    pts = np.asarray(pts, float); n = len(pts)
    if n < 8: return pts
    far = int(np.argmax(((pts - pts[0]) ** 2).sum(1)))
    keep = np.zeros(n, bool); keep[[0, far]] = True
    stack = [(0, far), (far, n)]
    while stack:
        a, b = stack.pop()
        if b - a < 2: continue
        p0, p1 = pts[a], pts[b % n]; seg = p1 - p0; L = math.hypot(*seg) or 1e-9
        mid = pts[a + 1:b] - p0
        dist = np.abs(mid[:, 0] * seg[1] - mid[:, 1] * seg[0]) / L
        i = int(np.argmax(dist))
        if dist[i] > tol:
            k = a + 1 + i; keep[k] = True; stack += [(a, k), (k, b)]
    return pts[keep]

def contours(mask):
    """Closed loops around a boolean mask, in pixel-corner coordinates (y down)."""
    m = np.pad(well_composed(mask), 1); nxt = {}
    def emit(sel, sx, sy, ex, ey):
        ys, xs = np.nonzero(sel)
        for y, x in zip(ys.tolist(), xs.tolist()): nxt[(x + sx, y + sy)] = (x + ex, y + ey)
    emit(m & ~np.roll(m, 1, 0), 0, 0, 1, 0); emit(m & ~np.roll(m, -1, 1), 1, 0, 1, 1)
    emit(m & ~np.roll(m, -1, 0), 1, 1, 0, 1); emit(m & ~np.roll(m, 1, 1), 0, 1, 0, 0)
    loops = []
    while nxt:
        start, p = next(iter(nxt.items())); loop = [start]
        while True:
            q = nxt.pop(loop[-1], None)
            if q is None or q == start: break
            loop.append(q)
        if len(loop) >= 4: loops.append(np.array(loop, float) - 1)      # undo the pad
    return loops

def area(loop):
    x, y = loop[:, 0], loop[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))

def inside(points, loops):
    """Even-odd test of (n,2) points against a list of closed loops."""
    odd = np.zeros(len(points), bool); px, py = points[:, 0][:, None], points[:, 1][:, None]
    for lp in loops:
        x0, y0 = lp[:, 0][None], lp[:, 1][None]; x1, y1 = np.roll(lp[:, 0], -1)[None], np.roll(lp[:, 1], -1)[None]
        hit = ((y0 > py) != (y1 > py)) & (px < (x1 - x0) * (py - y0) / np.where(y1 == y0, 1e-12, y1 - y0) + x0)
        odd ^= (hit.sum(1) % 2).astype(bool)
    return odd

# ---------------------------------------------------------------- 2D affine helpers (3x3 arrays)
def affine(a, b, c, d, x, y): return np.array([[a, b, x], [c, d, y], [0, 0, 1.0]])
def decompose(m):
    a, b, c, d = m[0, 0], m[0, 1], m[1, 0], m[1, 1]
    sx = math.hypot(a, c); sy = math.hypot(b, d)
    rot = math.degrees(math.atan2(c, a)) if sx > 1e-9 else 0.0
    if a * d - b * c < 0: sy = -sy; b, d = -b, -d
    roty = math.degrees(math.atan2(d, b)) if abs(sy) > 1e-9 else rot + 90
    shear = (roty - 90 - rot + 180) % 360 - 180
    return dict(x=m[0, 2], y=m[1, 2], rotation=rot, scaleX=sx, scaleY=sy, shearY=shear)
def compose(t):
    r = math.radians(t['rotation']); ry = math.radians(t['rotation'] + 90 + t['shearY'])
    return affine(math.cos(r) * t['scaleX'], math.cos(ry) * t['scaleY'], math.sin(r) * t['scaleX'], math.sin(ry) * t['scaleY'], t['x'], t['y'])

# ================================================================ 1. reference frame
tree = scene.compositing_node_group
node = next(n for n in tree.nodes if n.bl_idname == 'CompositorNodeOutputFile' and (not opt.get('node') or n.name == opt['node']))
# HandOff names the pictures after its own layer labels. Give every output of the node its pictures under the name
# used here, and leave out outputs that have none (hidden layers, the background, empty layers).
_listing = os.path.join(PNGDIR, 'handoff-layers.json')
if os.path.exists(_listing):
    import shutil
    def _plain(text): return re.sub(r'[^0-9a-z]+', '', text.lower())
    _labels = json.load(open(_listing))['labels']; _files = os.listdir(PNGDIR)
    for _item in node.file_output_items:
        _want = label(_item.name)
        _has = next((l for l in _labels if l == _want), None) or next((l for l in _labels if _plain(l) in (_plain(_want), _plain(_item.name))), None)
        if _has is None: SKIP.add(_item.name); print('RIG2D NOPICTURE', _item.name); continue
        if _has != _want:
            for _f in _files:
                if _f.startswith('%s_%s_' % (NAME, _has)) and _f[len(NAME) + len(_has) + 2:-4].isdigit():
                    shutil.copyfile(os.path.join(PNGDIR, _f), os.path.join(PNGDIR, '%s_%s_%s' % (NAME, _want, _f[len(NAME) + len(_has) + 2:])))
def view_layer_of(sock, depth=0):
    if not sock.is_linked or depth > 16: return None
    n = sock.links[0].from_node
    if n.bl_idname == 'CompositorNodeRLayers': return n.layer
    for s in n.inputs:
        r = view_layer_of(s, depth + 1)
        if r: return r
    return None
layers = []
for i, item in enumerate(node.file_output_items):
    vl = view_layer_of(node.inputs[i]) or (item.name if item.name in scene.view_layers else None)
    if item.name in SKIP or label(item.name) in SKIP: continue
    layers.append((item.name, vl))
for a_, b_ in UNDER:
    la = [x for x in layers if label(x[0]) == a_]; lb = [x for x in layers if label(x[0]) == b_]
    if la and lb: layers.remove(la[0]); layers.insert(layers.index(lb[0]) + 1, la[0]); say('ORDER', a_, 'moved just below', b_)
say('canvas', W, H, 'reference frame', REF, 'layers', len(layers))

all_obs = {}
per_layer = {}
for name, vl in layers:
    obs = layer_objects(scene.view_layers[vl]) if vl else {}
    per_layer[name] = obs
    for ob in obs: all_obs[ob.name] = ob
COVER = []; left = set(all_obs)                      # fewest View Layers that between them hold every object
while left:
    best = max((v for _, v in layers if v), key=lambda v: len({o.name for o in layer_objects(scene.view_layers[v])} & left))
    got = {o.name for o in layer_objects(scene.view_layers[best])} & left
    if not got: break
    COVER.append((scene.view_layers[best], [all_obs[n] for n in sorted(got)])); left -= got
say('evaluating in view layers', [v.name for v, _ in COVER])
wts = {}
ref_co, snaps, MREF = evaluate(st(REF), True)
pro = {n: proj_np(c) for n, c in ref_co.items()}

POSEP = {}
def pose_proj(fr):
    if fr not in POSEP: POSEP[fr] = {n: proj_np(c) for n, c in evaluate(st(fr))[0].items()}
    return POSEP[fr]
def member_tris(name, obl, img):
    """Which triangles of the layer's objects does this layer really show? One body mesh is often split over several
    layers by its shader, so the objects alone do not say. A triangle belongs when it lands on the layer's own
    picture in every pose. Uses only the mesh at each pose and the pictures that already exist."""
    tris = []; base_ = 0
    for ob, hold in obl: tris.append(snaps[ob.name]['tri'] + base_); base_ += len(pro[ob.name])
    if not tris: return np.zeros(0, bool)
    tris = np.concatenate(tris); ok = np.ones(len(tris), bool)
    ok &= np.concatenate([np.full(len(snaps[ob.name]['tri']), not hold) for ob, hold in obl])
    for fr in (POSES if ANIM else (REF,)):
        pk = os.path.join(PNGDIR, '%s_%s_%04d.png' % (NAME, label(name), fr)); ik = img if fr == REF else (read(pk) if os.path.exists(pk) else None)
        if ik is None or ik.shape != img.shape: continue
        ck = pro if fr == REF else pose_proj(fr)
        if any(len(ck.get(ob.name, ())) != len(pro[ob.name]) for ob, _ in obl): continue
        P = np.concatenate([ck[ob.name] for ob, _ in obl]); cen = P[tris].mean(1)
        cx = (cen[:, 0] + W / 2).astype(int); cy = (H - cen[:, 1]).astype(int); inn = (cx >= 0) & (cx < W) & (cy >= 0) & (cy < H)
        al = dilate(ik[:, :, 3] > 128, 2); hit = np.zeros(len(tris), bool); hit[inn] = al[cy[inn], cx[inn]]
        ok &= hit | ~inn
    # Another part of the same mesh can sit in front of this layer's picture in every pose (hands over the dress).
    # It is not joined to the real part on the mesh, so per object only the big connected pieces are kept.
    Pr = np.concatenate([pro[ob.name] for ob, _ in obl]); start = 0
    for ob, hold in obl:
        nt = len(snaps[ob.name]['tri']); sel = np.nonzero(ok[start:start + nt])[0] + start; start += nt
        if len(sel) < 2: continue
        par = {}
        def find(i):
            while par.setdefault(i, i) != i: par[i] = par[par[i]]; i = par[i]
            return i
        for ti in sel:
            a_, b_, c_ = (int(v) for v in tris[ti]); ra = find(a_); par[find(b_)] = ra; par[find(c_)] = ra
        T = Pr[tris[sel]]; ar = np.abs((T[:, 1, 0] - T[:, 0, 0]) * (T[:, 2, 1] - T[:, 0, 1]) - (T[:, 1, 1] - T[:, 0, 1]) * (T[:, 2, 0] - T[:, 0, 0]))
        comp = np.array([find(int(tris[ti][0])) for ti in sel]); tot = {}
        for c_, a_ in zip(comp.tolist(), ar.tolist()): tot[c_] = tot.get(c_, 0) + a_
        big = max(tot.values()); drop = np.array([tot[c_] < PIECE * big for c_ in comp.tolist()])
        ok[sel[drop]] = False
    return ok
meshes = []          # built mesh records
for name, vl in layers:
    suffix = '_%04d.png' % REF
    path = os.path.join(PNGDIR, '%s_%s%s' % (NAME, label(name), suffix))
    if not os.path.exists(path): suffix = '.png'; path = os.path.join(PNGDIR, '%s_%s%s' % (NAME, label(name), suffix))   # still export
    img = read(path) if os.path.exists(path) else None
    if img is None or img.shape[2] < 4: say('SKIP', name, 'no image', path); continue
    solid = img[:, :, 3] > ALPHA * 255
    if not solid.any(): say('SKIP', name, 'empty at reference frame'); continue
    # One mesh for every pose: whatever this layer shows in another pose is found on the 3D mesh there, followed back
    # to where that same geometry sits at the reference pose, and the outline is widened to hold it. Geometry that
    # lands inside the outline is simply folded in. Nothing is rendered: only the mesh is evaluated at each pose.
    if UNION and per_layer[name]:
        obl = [(ob, hold) for ob, hold in per_layer[name].items() if ob.name in pro]
        tris_ = []; base_ = 0
        for ob, hold in obl:
            t = snaps[ob.name]['tri'] + base_; tris_ += [tuple(int(i) for i in r) for r in t]; base_ += len(pro[ob.name])
        mem_ = member_tris(name, obl, img) if MEMBER else np.array([not hold for ob, hold in obl for _ in snaps[ob.name]['tri']], bool)
        tris_ = [t for t, k_ in zip(tris_, mem_) if k_]
        extra = np.zeros_like(solid)
        for fr in (POSES if ANIM else ()):
            if fr == REF or not tris_: continue
            pk = os.path.join(PNGDIR, '%s_%s_%04d.png' % (NAME, label(name), fr)); ik = read(pk) if os.path.exists(pk) else None
            if ik is None or ik.shape != img.shape or np.array_equal(ik, img): continue
            ck = pose_proj(fr)
            if any(len(ck.get(ob.name, ())) != len(pro[ob.name]) for ob, _ in obl): continue
            vk = np.concatenate([ck[ob.name] for ob, _ in obl]); vr = np.concatenate([pro[ob.name] for ob, _ in obl])
            bk = BVHTree.FromPolygons([tuple(v) for v in vk], tris_, epsilon=0.0)
            rr, cc = np.nonzero(ik[:, :, 3] > 128); up = Vector((0, 0, 1))
            for r_, c_ in zip(rr.tolist(), cc.tolist()):
                x = c_ + 0.5 - W / 2; y = H - (r_ + 0.5)
                loc, nor, idx, dist = bk.ray_cast(Vector((x, y, -1e7)), up)
                if idx is None: continue
                ia, ib, ic = tris_[idx]; a, b, c = vk[ia], vk[ib], vk[ic]
                den = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
                if abs(den) < 1e-9: continue
                u = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / den; v = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / den
                q = vr[ia] * (1 - u - v) + vr[ib] * u + vr[ic] * v
                cr, rr_ = int(q[0] + W / 2), int(H - q[1])
                if 0 <= rr_ < H and 0 <= cr < W: extra[rr_, cr] = True
        if extra.any():
            extra = ~dilate(~dilate(extra, 2), 2)                    # close the pinholes the mapping leaves
            lab_ = extra & ~solid
            if lab_.sum() >= 12: say('UNION', name, 'outline widened by', int(lab_.sum()), 'px for the other poses'); solid = solid | extra
    margin_ = MARGIN; changes_ = False
    if ANIM:
        others_ = [os.path.join(PNGDIR, '%s_%s_%04d.png' % (NAME, label(name), fr)) for fr in POSES if fr != REF]
        if any(os.path.exists(q_) and not np.array_equal(read(q_), img) for q_ in others_): margin_ = max(ROOM, MARGIN); changes_ = True
    mask = dilate(solid, margin_)
    ys, xs = np.nonzero(mask); x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    safe = label(name).replace('/', '_')
    write(os.path.join(OUT, 'images', safe + '.png'), img[y0:y1, x0:x1])
    passes = []
    prefix = '%s_%s_' % (NAME, label(name))
    for f in (sorted(os.listdir(PNGDIR)) if PASSES else ()):
        if f.startswith(prefix) and f.endswith(suffix) and f != os.path.basename(path):
            pname = f[len(prefix):-len(suffix)]
            if any(f.startswith('%s_%s_' % (NAME, label(other))) and len(label(other)) > len(label(name)) for other, _ in layers): continue
            pimg = read(os.path.join(PNGDIR, f))
            if pimg is not None and pimg.shape[:2] == img.shape[:2]:
                write(os.path.join(OUT, 'images', safe + '_Passes', pname + '.png'), pimg[y0:y1, x0:x1]); passes.append(pname)
    # contour loops in skeleton space
    loops = []
    for lp in contours(mask):
        lp = rdp(lp, SIMPLIFY)
        if len(lp) >= 3 and abs(area(lp)) >= MIN_AREA: loops.append(np.column_stack((lp[:, 0] - W / 2, H - lp[:, 1])))
    if not loops: say('SKIP', name, 'no contour'); continue
    ring_loops = []
    if RING and changes_:
        for lp in contours(dilate(solid, 1)):
            lp = rdp(lp, SIMPLIFY)
            if len(lp) >= 3 and abs(area(lp)) >= MIN_AREA: ring_loops.append(np.column_stack((lp[:, 0] - W / 2, H - lp[:, 1])))
    # projected geometry of this layer: BVH over everything it renders, holdouts included
    obs = per_layer[name]; bverts = []; btris = []; owner = []; base = 0; vis_pts = []; vis_w = []; vis_edges = []
    offsets = {}
    for ob, hold in obs.items():
        if ob.name not in pro: continue
        p = pro[ob.name]; offsets[ob.name] = base
        bverts += [tuple(v) for v in p]; t = snaps[ob.name]['tri'] + base
        btris += [tuple(int(i) for i in r) for r in t]; owner += [(ob.name, hold)] * len(t); base += len(p)
    if MEMBER and not POSDIR and btris:
        mem_ = member_tris(name, [(ob, hold) for ob, hold in obs.items() if ob.name in pro], img)
        if mem_.sum() >= 3:
            say('MEMBER', name, 'triangles shown by this layer', int(mem_.sum()), 'of', len(btris))
            btris = [t for t, k_ in zip(btris, mem_) if k_]; owner = [o for o, k_ in zip(owner, mem_) if k_]
    bvh = BVHTree.FromPolygons(bverts, btris, epsilon=0.0) if btris else None
    flat2 = [(v[0], v[1], 0.0) for v in bverts] if MEMBER and not POSDIR and btris else None
    bvh2 = BVHTree.FromPolygons(flat2, btris, epsilon=0.0) if flat2 else None
    tri_local = {}
    # which surface does each pixel show? The Position pass answers that even when a shader hides part of a mesh
    POS = None; trusted = None; kd = None; wbvh = None; wverts = []
    ppath = os.path.join(POSDIR, '%s_%s_Position.exr' % (NAME, label(name))) if POSDIR else None
    if ppath and os.path.exists(ppath) and btris:
        pimg = readf(ppath)
        if pimg is not None and pimg.shape[:2] == (H, W) and pimg.shape[2] >= 4:
            POS = pimg[:, :, :3]; trusted = (pimg[:, :, 3] > 0.99) & (img[:, :, 3] > 250)
            if trusted.any():
                for ob, hold in obs.items():
                    if ob.name in pro: wverts += [tuple(v) for v in ref_co[ob.name]]
                wbvh = BVHTree.FromPolygons(wverts, btris, epsilon=0.0)
                tr, tc = np.nonzero(trusted); kd = KDTree(len(tr))
                for i, (r_, c_) in enumerate(zip(tr.tolist(), tc.tolist())): kd.insert((c_, r_, 0), i)
                kd.balance()
            else: POS = None
    def weigh(idx, loc, verts_of, direct, depth):
        obn = owner[idx][0]; off = offsets[obn]; ia, ib, ic = (i - off for i in btris[idx])
        a, b, c = (Vector(verts_of[i]) for i in btris[idx])
        v0, v1, v2 = b - a, c - a, Vector(loc) - a
        d00, d01, d11, d20, d21 = v0.dot(v0), v0.dot(v1), v1.dot(v1), v2.dot(v0), v2.dot(v1)
        den = d00 * d11 - d01 * d01
        if abs(den) < 1e-12: bw = (1.0, 0.0, 0.0)
        else:
            v = (d11 * d20 - d01 * d21) / den; w = (d00 * d21 - d01 * d20) / den
            bw = (max(0.0, 1 - v - w), max(0.0, v), max(0.0, w)); t = sum(bw) or 1.0; bw = tuple(k / t for k in bw)
        acc = {}
        for i, k in zip((ia, ib, ic), bw):
            for key, wv in wts[obn][i].items(): acc[key] = acc.get(key, 0) + wv * k
        return acc, depth, (obn, (ia, ib, ic), bw, direct)
    def lookup(x, y):
        """Weights and depth at a skeleton-space point: the surface the pixel shows, else the front-most, else the nearest."""
        if bvh is None: return None
        if POS is not None:
            c_, r_ = int(x + W / 2), int(H - y)
            ok = 0 <= r_ < H and 0 <= c_ < W and bool(trusted[r_, c_])
            if not ok:
                _, i, _ = kd.find((x + W / 2, H - y, 0)); r_, c_ = int(tr[i]), int(tc[i])
            loc, nor, idx, dist = wbvh.find_nearest(Vector(POS[r_, c_].tolist()))
            if idx is not None and not owner[idx][1]:
                return weigh(idx, loc, wverts, ok and dist * ZS < VIS * 2, project(loc)[2] * ZS)
        loc, nor, idx, dist = bvh.ray_cast(Vector((x, y, -1e7)), Vector((0, 0, 1)))
        direct = idx is not None and not owner[idx][1]
        if not direct and bvh2 is not None:           # just outside the layer's own surface: the nearest of it in the picture plane
            loc, nor, idx, dist = bvh2.find_nearest(Vector((x, y, 0.0)))
            if idx is None or owner[idx][1]: return None
            r_ = weigh(idx, loc, flat2, False, 0.0)
            return r_[0], float(sum(bverts[i][2] * b_ for i, b_ in zip(btris[idx], r_[2][2]))), r_[2]
        if not direct:
            loc, nor, idx, dist = bvh.find_nearest(Vector((x, y, float(np.median([v[2] for v in bverts[:64]])))))
            if idx is None or owner[idx][1]: return None
        return weigh(idx, loc, bverts, direct, float(loc[2]))
    # interior points: visible base vertices where the weights change, welded on a pixel grid
    kept = {}; remap = {}
    for ob, hold in obs.items():
        if hold or ob.name not in pro: continue
        p = pro[ob.name]; w = wts[ob.name]; ed = snaps[ob.name]['edges']; off = offsets[ob.name]
        px = np.clip((p[:, 0] + W / 2).astype(int), 0, W - 1); py = np.clip((H - p[:, 1]).astype(int), 0, H - 1)
        onart = solid[py, px]
        varies = np.zeros(len(p), bool)
        for a, b in ed:
            wa, wb = w[a], w[b]
            if wa is not wb and any(abs(wa.get(k, 0) - wb.get(k, 0)) > 0.02 for k in set(wa) | set(wb)): varies[a] = varies[b] = True
        full_ = 'all' in ALLVERTS or name in ALLVERTS
        if full_: varies[:] = True
        for i in np.nonzero(onart & varies)[0]:
            if POS is not None:
                if not trusted[py[i], px[i]] or np.linalg.norm(POS[py[i], px[i]] - ref_co[ob.name][i]) * ZS > VIS: continue   # this layer shows another surface here
            else:
                hit = bvh.ray_cast(Vector((p[i, 0], p[i, 1], -1e7)), Vector((0, 0, 1)))
                if hit[0] is None or hit[0][2] < p[i, 2] - 1.0: continue          # hidden behind something
            cell = (int(p[i, 0] // (0.25 if full_ else WELD)), int(p[i, 1] // (0.25 if full_ else WELD)))
            if cell not in kept: kept[cell] = (p[i, 0], p[i, 1])
            remap[off + i] = cell
        for a, b in ed:
            ca, cb = remap.get(off + a), remap.get(off + b)
            if ca is not None and cb is not None and ca != cb: vis_edges.append((ca, cb))
    k_ = 1                                         # a vertex budget keeps the rig light: thin the inner points evenly
    while len({(c[0] // k_, c[1] // k_) for c in kept}) > BUDGET and not ('all' in ALLVERTS or name in ALLVERTS): k_ += 1
    if k_ > 1:
        nk = {}; cmap = {}
        for c, pt in kept.items(): g = (c[0] // k_, c[1] // k_); nk.setdefault(g, pt); cmap[c] = g
        say('BUDGET', name, 'inner points', len(kept), '->', len(nk)); kept = nk
        vis_edges = [(cmap[a], cmap[b]) for a, b in vis_edges if cmap[a] != cmap[b]]
    cells = list(kept); cell_index = {c: i for i, c in enumerate(cells)}
    verts = []; edges = []
    for lp in loops:
        s0 = len(verts); verts += [tuple(p) for p in lp]; edges += [(s0 + i, s0 + (i + 1) % len(lp)) for i in range(len(lp))]
    n_contour = len(verts)
    for lp in ring_loops:
        s0 = len(verts); verts += [tuple(p) for p in lp]; edges += [(s0 + i, s0 + (i + 1) % len(lp)) for i in range(len(lp))]
    inner = np.array([kept[c] for c in cells]) if cells else np.zeros((0, 2))
    if len(inner):
        ok = inside(inner, loops)
        cell_index = {}
        for c, good, p in zip(cells, ok, inner):
            if good: cell_index[c] = len(verts); verts.append(tuple(p))
        edges += list({(min(cell_index[a], cell_index[b]), max(cell_index[a], cell_index[b])) for a, b in vis_edges if a in cell_index and b in cell_index})
    cv, ce, cf, *_ = delaunay_2d_cdt([Vector(v) for v in verts], edges, [], 0, 0.01, False)
    cv = np.array([tuple(v) for v in cv]); cf = np.array([f for f in cf if len(f) == 3], dtype=int)
    if not len(cf): say('SKIP', name, 'triangulation empty'); continue
    cf = cf[inside(cv[cf].mean(1), loops)]
    a, b, c = cv[cf[:, 0]], cv[cf[:, 1]], cv[cf[:, 2]]
    sign = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    cf = cf[np.abs(sign) > 1e-6]; sign = sign[np.abs(sign) > 1e-6]
    cf[sign < 0] = cf[sign < 0][:, ::-1]
    # seams: where neighbouring vertices sit at very different depths, two surfaces only touch in the picture.
    # Triangles bridging them are removed so the parts can move apart without webbing.
    found = {}
    def at(i):
        if i not in found: found[i] = lookup(float(cv[i][0]), float(cv[i][1]))
        return found[i]
    if CUT > 0:
        ok = np.ones(len(cf), bool)
        for ti, t in enumerate(cf):
            for a_, b_ in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                ra, rb = at(int(a_)), at(int(b_))
                if ra is None or rb is None: continue
                if abs(ra[1] - rb[1]) > CUT * float(np.hypot(*(cv[a_] - cv[b_]))) + 8: ok[ti] = False; break
        if ok.any() and not ok.all(): say('SEAM', name, 'removed', int((~ok).sum()), 'of', len(cf), 'triangles'); cf = cf[ok]
    # islands
    parent = list(range(len(cv)))
    def find(i):
        while parent[i] != i: parent[i] = parent[parent[i]]; i = parent[i]
        return i
    for t in cf:
        r = find(t[0])
        for k in t[1:]: parent[find(k)] = r
    groups = {}
    for ti, t in enumerate(cf): groups.setdefault(find(t[0]), []).append(ti)
    islands = sorted(groups.values(), key=len, reverse=True)
    for isl_i, tis in enumerate(islands):
        tris = cf[tis]
        directed = {(int(t[k]), int(t[(k + 1) % 3])) for t in tris for k in range(3)}
        nxt = {}
        for a_, b_ in directed:
            if (b_, a_) not in directed: nxt.setdefault(a_, []).append(b_)
        bl = []
        while nxt:
            start = next(iter(nxt)); loop = [start]; cur = start
            while True:
                outs = nxt.get(cur)
                if not outs: break
                b_ = outs.pop();
                if not outs: del nxt[cur]
                if b_ == start: break
                loop.append(b_); cur = b_
            bl.append(loop)
        if not bl: continue
        hull = max(bl, key=lambda l: abs(area(cv[l])))
        if abs(area(cv[hull])) < MIN_AREA: continue
        order = list(dict.fromkeys(hull)); seen = set(order)
        for t in tris:
            for k in t:
                if int(k) not in seen: seen.add(int(k)); order.append(int(k))
        idx = {v: i for i, v in enumerate(order)}
        pts = cv[order]; tri_out = [[idx[int(k)] for k in t] for t in tris]
        vw = []; vdepth = []; vsrc = []
        geo = (dict(offsets), np.array(btris, int), base) if btris else None
        at_ = {(round(float(p_[0]), 2), round(float(p_[1]), 2)): i_ for i_, p_ in enumerate(pts)}; ringpairs = []
        for lp in ring_loops:
            li = [at_.get((round(float(p_[0]), 2), round(float(p_[1]), 2))) for p_ in lp]
            ringpairs += [(a_, b_) for a_, b_ in zip(li, li[1:] + li[:1]) if a_ is not None and b_ is not None and a_ >= len(dict.fromkeys(hull)) and b_ >= len(dict.fromkeys(hull))]
        for ci in order:
            r = at(ci)
            if r is None: vw.append(None); vdepth.append(None); vsrc.append(None)
            else: vw.append(r[0]); vdepth.append(r[1] / ZS); vsrc.append(r[2])
        meshes.append(dict(layer=name, safe=safe, island=isl_i, pts=pts, tris=tri_out, hull=len(dict.fromkeys(hull)),
                           weights=vw, depth=vdepth, src=vsrc, geo=geo, margin=margin_, ringpairs=ringpairs, rect=(int(x0), int(y0), int(x1 - x0), int(y1 - y0)), passes=passes,
                           interior=len(pts) - len(dict.fromkeys(hull))))
    mine = [m for m in meshes if m['layer'] == name]
    if ONE and mine:
        # one mesh per layer: separate islands share it. Outline vertices of every island come first.
        for m in mine: meshes.remove(m)
        hull_map = {}; rest_map = {}; n = 0
        for i, m in enumerate(mine):
            for j in range(m['hull']): hull_map[(i, j)] = n; n += 1
        total_hull = n
        for i, m in enumerate(mine):
            for j in range(m['hull'], len(m['pts'])): rest_map[(i, j)] = n; n += 1
        where = {**hull_map, **rest_map}; inv = sorted(where, key=where.get)
        merged = dict(mine[0], island=0, pts=np.array([mine[i]['pts'][j] for i, j in inv]), hull=total_hull,
                      tris=[[where[(i, k)] for k in t] for i, m in enumerate(mine) for t in m['tris']],
                      weights=[mine[i]['weights'][j] for i, j in inv], depth=[mine[i]['depth'][j] for i, j in inv], src=[mine[i]['src'][j] for i, j in inv],
                      edges=[v for i, m in enumerate(mine) for j in range(m['hull']) for v in (2 * hull_map[(i, j)], 2 * hull_map[(i, (j + 1) % m['hull'])])],
                      ringpairs=[(where[(i, a_)], where[(i, b_)]) for i, m in enumerate(mine) for a_, b_ in m.get('ringpairs', [])], islands=len(mine))
        meshes.append(merged); mine = [merged]
    say('LAYER', name, 'view layer', vl, 'objects', len([o for o, h in obs.items() if not h]), 'islands', mine[0].get('islands', len(mine)) if mine else 0,
        'vertices', sum(len(m['pts']) for m in mine), 'triangles', sum(len(m['tris']) for m in mine), 'passes', ','.join(passes) or '-')

# ================================================================ 2. bones
used = set()
for m in meshes:
    for i, w in enumerate(m['weights']):
        if w is None: continue
        top = sorted(w.items(), key=lambda kv: -kv[1])[:INFL]; top = [(k, v) for k, v in top if v >= 0.02] or top[:1]
        t = sum(v for _, v in top); m['weights'][i] = {k: v / t for k, v in top}; used.update(k for k, _ in top)
if ALLBONES: used.update(k for k, b in BONES.items() if 'arm' in b and k in MREF)      # every deform bone, weighted or not
def parent_key(key, twins=True, skip=()):
    b = BONES[key]
    if 'obj' in b: return b.get('owner')
    arm, pb = b['arm'], b['arm'].pose.bones[b['bone']].parent
    while pb is not None:
        for nm in ((pb.name, 'DEF-' + re.sub(r'^(ORG|MCH|DEF)-', '', pb.name)) if twins else (pb.name,)):   # a helper bone stands in for its deform twin
            cand = arm.name + ':' + nm if len(ARMS) > 1 else nm
            if cand in used and cand != key and cand not in skip: return cand
        pb = pb.parent
    return None
used.update(b['owner'] for b in BONES.values() if b.get('owner') and b['owner'] in MREF)
order = []; parents = {k: parent_key(k) for k in used}
for k in list(parents):                                        # a twin can sit below the bone itself: never allow a loop
    seen = set(); c = k
    while c is not None and c not in seen: seen.add(c); c = parents[c]
    if c is not None:
        for x in seen: parents[x] = parent_key(x, True, seen)
def visit(k):
    if k in order: return
    if parents[k] is not None: visit(parents[k])
    order.append(k)
for k in sorted(used): visit(k)

if FOREIGN > 0:
    # A layer picks up a little weight from the limb next to it (the torso's armhole follows the upper arm in 3D). On a
    # flat layer that sits behind the limb this drags its edge around with the limb. Where a bone moves only a small
    # part of a layer, and most of that bone's weight is in other layers, the layer hands that weight to the bone's
    # parent, children first, so a layer only follows bones it really owns.
    total = {}
    for m in meshes:
        for w in m['weights']:
            for k, v in (w or {}).items(): total[k] = total.get(k, 0.0) + v
    for layer_ in dict.fromkeys(m['layer'] for m in meshes):
        ms_ = [m for m in meshes if m['layer'] == layer_]; n_ = sum(len(m['weights']) for m in ms_)
        for k in reversed(order):
            own = sum((w or {}).get(k, 0.0) for m in ms_ for w in m['weights'])
            if own <= 0 or parents.get(k) is None: continue
            def below(b_):
                while b_ is not None:
                    if b_ == k: return True
                    b_ = parents.get(b_)
                return False
            sub = sum(v for m in ms_ for w in m['weights'] for b_, v in (w or {}).items() if below(b_))
            if sub / n_ < FOREIGN and own < 0.25 * total.get(k, own):
                for m in ms_:
                    for w in m['weights']:
                        if w and k in w: w[parents[k]] = w.get(parents[k], 0.0) + w.pop(k)
                say('FOREIGN', layer_, 'hands', k, 'to', parents[k], 'share of layer', round(sub / n_, 3), 'share of bone', round(own / total[k], 3))

def ends(key, m):
    """Projected head and tail of a bone, or None for an object."""
    b = BONES[key]
    if 'arm' not in b: return None
    length = b['arm'].data.bones[b['bone']].length
    return project(Vector(m[:3, 3])), project(Vector(m[:3, 3] + m[:3, 1] * length))
def ref_world(key):
    """Reference 2D frame of a bone: origin at the projected head, x along the projected bone."""
    m = MREF[key]; e = ends(key, m); h = e[0] if e else project(Vector(m[:3, 3]))
    dx, dy = (e[1][0] - h[0], e[1][1] - h[1]) if e else (0.0, 0.0); L = math.hypot(dx, dy)
    if L < 1.0: return affine(1, 0, 0, 1, h[0], h[1]), 0.0
    return affine(dx / L, -dy / L, dy / L, dx / L, h[0], h[1]), L
REFW = {}; LEN = {}; REFM = {}
for k in order: REFW[k], LEN[k] = ref_world(k); REFM[k] = MREF[k]
support = {k: [] for k in order}
for obn, ws in wts.items():
    for i, w in enumerate(ws):
        for k, v in w.items():
            if k in support and v > 0.25: support[k].append((ref_co[obn][i], v))

def similarity(key, mats):
    """Best rotation, uniform scale and move (no squash) taking a bone's reference points to where they are now."""
    D = mats[key] @ np.linalg.inv(REFM[key]); pts = support[key]
    if len(pts) > 400: pts = pts[::len(pts) // 400]
    m = REFM[key]; L = 1.0 / ZS * 20
    own = [(m[:3, 3], 0.2), (m[:3, 3] + m[:3, 1] * L, 0.2), (m[:3, 3] + m[:3, 0] * L, 0.2), (m[:3, 3] + m[:3, 2] * L, 0.2)]
    P = np.array([p for p, _ in pts] + [p for p, _ in own]); wv = np.array([w for _, w in pts] + [w for _, w in own])
    src = proj_np(P)[:, :2]; dst = proj_np(P @ D[:3, :3].T + D[:3, 3])[:, :2]
    cs = (src * wv[:, None]).sum(0) / wv.sum(); cd = (dst * wv[:, None]).sum(0) / wv.sum()
    s = (src - cs) @ np.array([1, 1j]); d = (dst - cd) @ np.array([1, 1j])
    den = float((wv * np.abs(s) ** 2).sum())
    a = complex((wv * np.conj(s) * d).sum() / den) if den > 1e-9 else 1 + 0j
    if abs(a) < 1e-6: a = 1 + 0j
    R = np.array([[a.real, -a.imag], [a.imag, a.real]]); out = np.eye(3); out[:2, :2] = R; out[:2, 2] = cd - R @ cs
    return out

def affine_fit(key, mats):
    """Best full 2D affine taking a flat prop's reference points to where they are now."""
    D = mats[key] @ np.linalg.inv(REFM[key]); pts = support[key]
    if len(pts) < 6: return similarity(key, mats)
    if len(pts) > 600: pts = pts[::len(pts) // 600]
    P = np.array([p for p, _ in pts]); src = proj_np(P)[:, :2]; dst = proj_np(P @ D[:3, :3].T + D[:3, 3])[:, :2]
    sol, *_ = np.linalg.lstsq(np.column_stack((src, np.ones(len(src)))), dst, rcond=None)
    out = np.eye(3); out[:2, :] = sol.T
    return out if abs(np.linalg.det(out[:2, :2])) > 1e-4 else similarity(key, mats)

def world_now(key, mats):
    """A bone's 2D frame now. Armature bones follow their projected axis, so a twist never squashes the mesh;
    the length along the bone scales with foreshortening. Objects and end-on bones use the similarity fit."""
    e = ends(key, mats[key])
    if e is not None and LEN[key] >= 2.0:
        dx, dy = e[1][0] - e[0][0], e[1][1] - e[0][1]; L = math.hypot(dx, dy)
        if L > 0.25 * LEN[key]:
            sx = L / LEN[key]; dx, dy = dx / L, dy / L
            return affine(dx * sx, -dy, dy * sx, dx, e[0][0], e[0][1])
    return (affine_fit(key, mats) if BONES[key].get('affine') else similarity(key, mats)) @ REFW[key]

def locals_at(world, order_, parents_):
    out = {}
    for k in order_:
        p = parents_[k]; out[k] = decompose(world[k] if p is None else np.linalg.inv(world[p]) @ world[k])
    return out

# ================================================================ 3. frames
fps = scene.render.fps / scene.render.fps_base
FRAMES = list(POSES) if ANIM and order else []
WORLD = {}; DELTA = {}; MATS3 = {}
if SPARSE and FRAMES: TS = [float(f) for f in range(F0, F1 + 1)]          # pictures at the poses, bones and mesh keys on every rendered frame
elif OVER and FRAMES and opt.get('keys') == 'poses': TS = sorted({float(st(f)) for f in FRAMES})     # keys only at the rendered poses: the player blends everything between
elif OVER and FRAMES: TS = sorted(set(float(v) for v in range(F0, F0 + OVER)) | {st(f) for f in FRAMES})
else: TS = sorted({f + i / SUB for f in FRAMES[:-1] for i in range(SUB)} | set(FRAMES)) if FRAMES else []
for m in meshes: m['truth'] = [dict() for _ in m['pts']]; m['truthz'] = [dict() for _ in m['pts']]; m['conf'] = [dict() for _ in m['pts']]; m['zall'] = [dict() for _ in m['pts']]         # per vertex: frame -> where its surface point really is
# How squarely each vertex's surface point faces the camera at the reference frame (1 = flat on, 0 = edge on).
# An outline vertex beside a camera-facing surface (a masked edge, like the torso at the armpit) can ride that surface.
# One on the rim of a round limb cannot: its surface point rolls out of sight, so it keeps following the bones.
for m in meshes:
    r = np.zeros(len(m['pts']))
    for vi, src in enumerate(m['src']):
        if src is None or src[0] not in ref_co or max(src[1]) >= len(ref_co[src[0]]): continue
        a, b, c = (np.array(ref_co[src[0]][i]) for i in src[1]); a3 = np.linalg.norm(np.cross(b - a, c - a))
        p = [pro[src[0]][i] for i in src[1]]; a2 = abs((p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[1][1] - p[0][1]) * (p[2][0] - p[0][0]))
        r[vi] = a2 / a3 if a3 > 1e-12 else 0.0
    top = np.percentile(r[r > 0], 95) if (r > 0).any() else 1.0
    m['facing'] = np.clip(r / top, 0, 1)
def silhouette(geo, pnow):
    """Where the layer's own geometry lands in the picture at one moment: a mask made from the posed mesh alone."""
    offs, T, total = geo; V = np.zeros((total, 3))
    for obn, off in offs.items():
        if obn not in pnow or off + len(pnow[obn]) > total: return None
        V[off:off + len(pnow[obn])] = pnow[obn]
    P = V[T][:, :, :2]; long_ = np.maximum(np.hypot(*(P[:, 1] - P[:, 0]).T), np.maximum(np.hypot(*(P[:, 2] - P[:, 1]).T), np.hypot(*(P[:, 0] - P[:, 2]).T)))
    n_ = np.clip(np.ceil(long_ / 1.2).astype(int), 1, 64); mask = np.zeros((H, W), bool)
    for k_ in np.unique(n_):
        Q = P[n_ == k_]; ij = [(i, j) for i in range(k_ + 1) for j in range(k_ + 1 - i)]
        B = np.array([(i / k_, j / k_, 1 - (i + j) / k_) for i, j in ij])
        S_ = np.einsum('sb,tbc->tsc', B, Q).reshape(-1, 2)
        c_ = (S_[:, 0] + W / 2).astype(int); r_ = (H - S_[:, 1]).astype(int); ok = (c_ >= 0) & (c_ < W) & (r_ >= 0) & (r_ < H)
        mask[r_[ok], c_[ok]] = True
    return ~dilate(~dilate(mask, 1), 1)
def area2(p): return (p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[1][1] - p[0][1]) * (p[2][0] - p[0][0])
# IK limbs of the 3D rig. A limb counts when a bone with an IK constraint reaches one or two bones up, and exported
# bones lie along those bones at rest (the constrained bones themselves, or the deform bones a control rig drives
# from them). Whether the limb is in IK at a moment is measured, not read from the rig's switch: the exported limb's
# end sits on the IK chain's end while the constraint is on. That holds for any rig, not only one kind of switch.
def _on_segment(p, a, b, tol):
    ab = b - a; L2 = ab.length_squared
    t = max(0.0, min(1.0, (p - a).dot(ab) / L2)) if L2 > 1e-12 else 0.0
    return (p - (a + ab * t)).length <= tol
def switch_path(arm, start, chain):
    """Constraints through which an exported bone follows the IK chain: [(bone, constraint), ...], or [] when it is the chain itself.
    Their influences multiplied are the rig's own IK/FK switch, whatever the rig calls it."""
    if start in chain: return []
    seen = {start}; queue = [(start, [])]
    for _ in range(64):
        if not queue: break
        name, path = queue.pop(0)
        pb = arm.pose.bones.get(name)
        if pb is None or len(path) > 4: continue
        steps = [(c.subtarget, path + [(name, c.name)]) for c in pb.constraints
                 if getattr(c, 'target', None) is arm and getattr(c, 'subtarget', '') and c.type in ('COPY_TRANSFORMS', 'COPY_ROTATION', 'COPY_LOCATION', 'CHILD_OF', 'ARMATURE')]
        if pb.parent is not None: steps.append((pb.parent.name, path))
        for nxt, way in steps:
            if nxt in chain and way: return way
            if nxt not in seen: seen.add(nxt); queue.append((nxt, way))
    return None
def ik_limbs():
    found = []
    for arm in ARMS:
        exported = [(k, arm.data.bones[BONES[k]['bone']]) for k in order if BONES[k].get('arm') is arm and BONES[k]['bone'] in arm.data.bones]
        for pb in arm.pose.bones:
            for c in pb.constraints:
                if c.type != 'IK' or c.mute or c.target is None: continue
                chain = [pb]
                while (c.chain_count == 0 or len(chain) < c.chain_count) and chain[-1].parent is not None: chain.append(chain[-1].parent)
                if len(chain) > 2:
                    say('IK-SKIP', pb.name, 'reaches', len(chain), 'bones; 2D rig IK takes one or two'); continue
                halves = []
                for cb in chain:
                    a, b = cb.bone.head_local, cb.bone.tail_local; tol = 0.02 * (b - a).length + 1e-5
                    inside = [(k, (eb.head_local - a).length) for k, eb in exported if _on_segment(eb.head_local, a, b, tol) and _on_segment(eb.tail_local, a, b, tol)
                              and (eb.tail_local - eb.head_local).length > 1e-6]
                    halves.append([k for k, _ in sorted(inside, key=lambda kv: kv[1])])
                lower, upper = halves[0], (halves[1] if len(chain) == 2 else [])
                if not lower or (len(chain) == 2 and not upper): continue
                name = re.sub(r'^(ORG|MCH|DEF)-', '', BONES[lower[0]]['bone'])
                found.append(dict(name=name.split(':')[-1], upper=upper, lower=lower, on=[], arm=arm, end=pb.name, constraint=c.name, last=BONES[lower[-1]]['bone'],
                                  reach=sum(cb.bone.length for cb in chain), switch=switch_path(arm, BONES[lower[0]]['bone'], {cb.name for cb in chain})))
    seen = set(); out = []
    for limb in found:                                          # two constraints can drive one limb (a rig with spare chains): first wins
        key = tuple(limb['lower'])
        if key not in seen: seen.add(key); out.append(limb)
    return out
IK_LIMBS = ik_limbs() if opt.get('ik', '1') == '1' and order else []
def ik_probe(f):
    for limb in IK_LIMBS:
        on = False
        for vl, _ in COVER:
            arm = limb['arm'].evaluated_get(vl.depsgraph)
            if not arm.is_evaluated: continue
            end, last = arm.pose.bones.get(limb['end']), arm.pose.bones.get(limb['last'])
            if end is None or last is None: break
            c = end.constraints.get(limb['constraint'])
            gap = (arm.matrix_world @ end.tail - arm.matrix_world @ last.tail).length
            mix = 1.0
            for bone_, name_ in (limb['switch'] or []):
                sw = arm.pose.bones[bone_].constraints.get(name_) if bone_ in arm.pose.bones else None
                mix *= 0.0 if sw is None or sw.mute else sw.influence
            on = bool(c is not None and not c.mute and c.influence > 0.5 and mix > 0.5 and gap <= 0.02 * limb['reach'] * max(arm.matrix_world.to_scale()))
            break
        limb['on'].append([round((f - F0) / fps, 6), on])
for f in TS:
    co_now, _, mats = evaluate(f)
    WORLD[f] = {k: world_now(k, mats) for k in order}
    MATS3[f] = {k: np.array(mats[k], dtype=float) for k in order if k in mats}
    ik_probe(f)
    pnow = {n: proj_np(c) for n, c in co_now.items()}
    DELTA[f] = {k: WORLD[f][k] @ np.linalg.inv(REFW[k]) for k in order}
    for m in meshes:
        if PERFRAME and m.get('geo'): m.setdefault('sil', {})[f] = silhouette(m['geo'], pnow)
        hid_bvh = None
        if (VISCHECK or SEENONLY) and m.get('geo'):
            offs_, T_, total_ = m['geo']; V_ = np.zeros((total_, 3)); okg = True
            for obn_, off_ in offs_.items():
                if obn_ not in pnow or off_ + len(pnow[obn_]) > total_: okg = False; break
                V_[off_:off_ + len(pnow[obn_])] = pnow[obn_]
            if okg and len(T_): hid_bvh = BVHTree.FromPolygons([tuple(v) for v in V_], [tuple(int(i) for i in t) for t in T_], epsilon=0.0)
        for vi, src in enumerate(m['src']):
            if src is None or src[0] not in pnow: continue
            obn, ids, bw, direct = src
            if hid_bvh is not None and max(ids) < len(pnow[obn]):
                # is this surface point the one the camera sees, or is it behind another part of the same layer?
                h3 = sum(pnow[obn][i] * b for i, b in zip(ids, bw)); hit_ = hid_bvh.ray_cast(Vector((float(h3[0]), float(h3[1]), -1e7)), Vector((0, 0, 1)))
                hidden_ = hit_[0] is not None and hit_[0][2] < h3[2] - 2.0
                m.setdefault('hid', {}).setdefault(f, {})[vi] = (bool(hidden_), float(h3[0]), float(h3[1]))
                if hidden_ and SEENONLY: continue
            if max(ids) < len(pnow[obn]): m['zall'][vi][f] = float(sum(pnow[obn][i][2] * b for i, b in zip(ids, bw)))   # depth, edge vertices too
            if max(ids) >= len(pnow[obn]): continue
            a0 = area2([pro[obn][i] for i in ids]); a1 = area2([pnow[obn][i] for i in ids])
            if a0 * a1 <= 0 or abs(a1) < 0.2 * abs(a0): continue          # the point has turned away from the camera
            here = sum(pnow[obn][i][:2] * b for i, b in zip(ids, bw)); m['conf'][vi][f] = min(1.0, abs(a1) / max(abs(a0), 1e-9))
            # an outline vertex sits just outside the surface: it rides rigidly on its nearest surface point
            if direct: m['truth'][vi][f] = here
            elif m['facing'][vi] >= 0.5:
                wt = m['weights'][vi] or {}; L = sum(DELTA[f][k][:2, :2] * v for k, v in wt.items()) if wt else np.eye(2)
                m['truth'][vi][f] = here + L @ (m['pts'][vi] - sum(pro[obn][i][:2] * b for i, b in zip(ids, bw)))
            else: m['rim'] = m.get('rim', set()) | {vi}
            m['truthz'][vi][f] = float(sum(pnow[obn][i][2] * b for i, b in zip(ids, bw)))
def fit_errors():
    out = {}
    for m in meshes:
        for (x, y), wt, tr in zip(m['pts'], m['weights'], m['truth']):
            for f, true in tr.items():
                if not wt: continue
                got = sum((DELTA[f][k] @ np.array([x, y, 1.0]))[:2] * v for k, v in wt.items())
                out.setdefault(m['layer'], []).append(float(np.hypot(*(got - true))))
    return out
errs_before = fit_errors()

# Refit weights in 2D. The 3D weights are right for 3D bones; flattened bones swing much further in the picture,
# so a little arm weight on the chest drags it. Each vertex keeps its own bones but the shares are re-solved so
# the flat rig lands where the real surface point is at every captured frame, staying close to the 3D weights.
def simplex(v):
    u = np.sort(v)[::-1]; css = np.cumsum(u) - 1; rho = np.nonzero(u - css / (np.arange(len(v)) + 1) > 0)[0][-1]
    return np.maximum(v - css[rho] / (rho + 1), 0)
if REFIT > 0 and len(FRAMES) > 1:
    changed = 0
    for m in meshes:
        solved = {}
        for vi, ((x, y), wt, tr) in enumerate(zip(m['pts'], m['weights'], m['truth'])):
            frames = [f for f in tr if f != st(REF)]
            if not wt or len(wt) < 2 or not frames: continue
            keys = list(wt); w0 = np.array([wt[k] for k in keys]); v = np.array([x, y, 1.0])
            A = np.concatenate([np.column_stack([(DELTA[f][k] @ v)[:2] for k in keys]) for f in frames]); T = np.concatenate([tr[f] for f in frames])
            lam = REFIT * len(frames); eta = 1.0 / (np.linalg.norm(A, 2) ** 2 + lam); w = w0.copy()
            for _ in range(200): w = simplex(w - eta * (A.T @ (A @ w - T) + lam * (w - w0)))
            if np.abs(w - w0).max() > 0.02: changed += 1
            solved[vi] = (tuple(sorted(keys)), {k: float(c) for k, c in zip(keys, w) if c > 1e-3})
        if not solved: continue
        ids = list(solved); P = m['pts'][ids]
        for vi, wt in enumerate(m['weights']):
            if vi in solved: m['weights'][vi] = solved[vi][1]; continue
            if not wt or len(wt) < 2: continue                         # edge vertices follow the nearest solved one
            d = ((P - m['pts'][vi]) ** 2).sum(1); j = int(np.argmin(d))
            if d[j] <= 15 ** 2 and solved[ids[j]][0] == tuple(sorted(wt)): m['weights'][vi] = dict(solved[ids[j]][1])
        for vi, wt in enumerate(m['weights']):
            if wt:
                t = sum(wt.values()); m['weights'][vi] = {k: c / t for k, c in wt.items()}
    say('weight refit: vertices changed', changed)
errs = fit_errors()

# Draw order from 3D depth. Where two layers overlap in the picture, the 3D scene says which one is nearer the
# camera. The layer list is trusted at the reference frame; later, a pair only swaps when the 3D order of that pair
# really flips. Pairs where the list already disagrees with 3D at the reference frame are the artist's choice and stay.
RP = {}
def rig_pos_cache(m, f):
    if (id(m), f) not in RP: RP[(id(m), f)] = rig_pos(m, f)
    return RP[(id(m), f)]
def rig_pos(m, f):
    d = dict(DELTA[f]); d[None] = np.eye(3)
    return np.array([sum((d[k] @ np.array([x, y, 1.0]))[:2] * v for k, v in (wt or {None: 1.0}).items()) for (x, y), wt in zip(m['pts'], m['weights'])])

# Mesh correction. Flat bones cannot roll a limb, so the rig alone lands some surface points several pixels off.
# Every vertex with a known surface point is moved onto where that point really is, on every frame; vertices without
# one (outline, or turned away from the camera) take the correction of their nearest tracked neighbours. With the
# mesh on the true surface, the pictures of different poses line up in texture space and can morph without ghosting.
def layer_alpha(layer, f):
    """Rendered alpha of one layer at a rendered frame (full canvas, 0..1), or None."""
    for cand in ('%s_%s_%04d.png' % (NAME, label(layer), f), '%s_%s.png' % (NAME, label(layer))):
        p = os.path.join(PNGDIR, cand)
        if os.path.exists(p):
            img = read(p)
            return img[:, :, 3].astype(np.float32) / 255 if img is not None and img.shape[0] == H and img.shape[1] == W else None
    return None
def alpha_at(A, x, y):
    c = np.clip(np.round(x + W / 2 - 0.5).astype(int), 0, W - 1); r = np.clip(np.round(H - y - 0.5).astype(int), 0, H - 1)
    return A[r, c]
def blend_linear(m, f):
    d = dict(DELTA[f]); d[None] = np.eye(3)
    return np.array([sum(d[k][:2, :2] * v for k, v in (wt or {None: 1.0}).items()) for wt in m['weights']])
if DEFORM and FRAMES:
    for m in meshes:
        n = len(m['pts']); m['off'] = {}; worst = 0.0; raw_d = {}
        # 1. interior: tracked vertices go to their true surface point, the rest follow their tracked neighbours
        for f in TS:
            D = np.zeros((n, 2)); have = np.array([vi for vi in range(n) if f in m['truth'][vi]], int)
            if f != st(REF) and len(have) >= 3:
                P = rig_pos_cache(m, f); D[have] = np.array([m['truth'][vi][f] for vi in have]) - P[have]
                # a surface point turning away from the camera is trusted less and less: its correction eases over to
                # that of its well-seen neighbours, so nothing jumps when tracking is lost
                conf = np.array([np.clip((m['conf'][vi].get(f, 0.0) - TURN) / max(1e-6, 1 - TURN) * 2, 0, 1) if f in m['truth'][vi] else 0.0 for vi in range(n)])
                good = have[conf[have] >= 0.5]
                if len(good) >= 3:
                    rim = np.zeros(n, bool); rim[sorted(m.get('rim', ()))] = True
                    d2 = ((m['pts'][:, None, :] - m['pts'][good][None]) ** 2).sum(2); d2[good, np.arange(len(good))] = 1e18   # not itself
                    k = min(4, len(good) - 1); near = np.argsort(d2, 1)[:, :k]; w = 1.0 / (np.take_along_axis(d2, near, 1) + 1.0); w /= w.sum(1, keepdims=True)
                    around = (D[good][near] * w[:, :, None]).sum(1)
                    D = D * conf[:, None] + around * (1 - conf)[:, None]; D[rim] = 0
                else: D *= conf[:, None]
            raw_d[f] = D
        # 2. outline: at each rendered pose the outline is moved onto the real rendered silhouette (searching along
        #    its normal); between poses that shift is carried in the vertex's own bone frame
        hn = m['hull']
        moving = max(float(np.abs(rig_pos_cache(m, f) - m['pts']).max()) for f in TS) > 1.0     # a layer that never moves keeps its outline
        if SNAP > 0 and hn >= 3 and (moving or opt.get('snap_still') == '1'):
            if m.get('edges'): pairs = [(m['edges'][i] // 2, m['edges'][i + 1] // 2) for i in range(0, len(m['edges']), 2)]
            else: pairs = [(i, (i + 1) % hn) for i in range(hn)]
            nxt = {a: b for a, b in pairs}; prv = {b: a for a, b in pairs}; hull = np.array([i for i in range(hn) if i in nxt and i in prv], int)
            def normals(Q):
                tgt = Q[[nxt[i] for i in hull]] - Q[[prv[i] for i in hull]]; nn = np.column_stack((tgt[:, 1], -tgt[:, 0]))
                return nn / np.maximum(np.hypot(nn[:, 0], nn[:, 1]), 1e-9)[:, None]
            A0 = layer_alpha(m['layer'], REF); side = np.ones(len(hull))
            if A0 is not None:                                        # which way is outward: away from the picture at the reference
                N0 = normals(m['pts']); Q0 = m['pts'][hull]
                inn = alpha_at(A0, Q0[:, 0] - 5 * N0[:, 0], Q0[:, 1] - 5 * N0[:, 1]); out = alpha_at(A0, Q0[:, 0] + 5 * N0[:, 0], Q0[:, 1] + 5 * N0[:, 1])
                side = np.where(out > inn, -1.0, 1.0)
            steps = np.arange(SNAP, -SNAP - 0.01, -0.5); shifts = {}
            for fr in FRAMES:
                f = st(fr)
                if fr == REF: shifts[f] = np.zeros((len(hull), 2)); continue
                A = layer_alpha(m['layer'], fr)
                if A is None: shifts[f] = np.zeros((len(hull), 2)); continue
                Q = rig_pos_cache(m, f) + raw_d[f]; N = normals(Q) * side[:, None]; base = Q[hull]
                S = np.stack([alpha_at(A, base[:, 0] + s_ * N[:, 0], base[:, 1] + s_ * N[:, 1]) for s_ in steps], 1) >= max(ALPHA * 2, 0.04)   # from outside inward
                first = S.argmax(1); found = S.any(1) & ~S[:, 0]
                move = np.where(found, steps[first] + MARGIN, 0.0)
                for _ in range(2):                                    # an outline should not zig-zag: soften along the loop
                    idx = {int(v): i for i, v in enumerate(hull)}
                    move = np.array([(move[idx[prv[int(v)]]] + 2 * move[i] + move[idx[nxt[int(v)]]]) / 4 if prv[int(v)] in idx and nxt[int(v)] in idx else move[i] for i, v in enumerate(hull)])
                shifts[f] = N * move[:, None]
            pf = sorted(shifts); Lh = {f: blend_linear(m, f)[hull] for f in TS}
            per = PERFRAME and m.get('sil') and all(m['sil'].get(f) is not None for f in TS)
            if per:
                # per-frame accuracy: on every frame the outline goes to the real edge of the layer's geometry there (and
                # of its picture at a pose), walking outward along its normal until it leaves the shape
                out_s = np.arange(0, REACH + 0.01, 0.5); in_s = np.arange(0, -SNAP - 0.01, -0.5); pose_of = {st(fr): fr for fr in FRAMES}; reach_ = 0.0
                for f in TS:
                    if f == st(REF): shifts[f] = np.zeros((len(hull), 2)); continue
                    M = m['sil'][f].astype(np.float32)
                    if f in pose_of:
                        A = layer_alpha(m['layer'], pose_of[f])
                        if A is not None: M = np.maximum(M, (A >= max(ALPHA * 2, 0.04)).astype(np.float32))
                    Q = rig_pos_cache(m, f) + raw_d[f]; N = normals(Q) * side[:, None]; base = Q[hull]
                    So = np.stack([alpha_at(M, base[:, 0] + s_ * N[:, 0], base[:, 1] + s_ * N[:, 1]) for s_ in out_s], 1) > 0.5
                    Si = np.stack([alpha_at(M, base[:, 0] + s_ * N[:, 0], base[:, 1] + s_ * N[:, 1]) for s_ in in_s], 1) > 0.5
                    exit_ = np.where((~So).any(1), out_s[(~So).argmax(1)], 0.0)            # inside the shape: first step that is outside
                    enter = np.where(Si.any(1), in_s[Si.argmax(1)] + 0.5, -99.0)         # outside it: back to the first step that is inside
                    # the outline waits a margin outside the surface; it only moves once the real edge comes close to it,
                    # so a side turning into view unrolls into the spare texture room at full sharpness
                    if INWARD:
                        # every pose's picture must reach the same line of the mesh as the reference picture does, or two
                        # pictures shown through one mesh during a fade have two different edges (a doubled outline). So the
                        # outline sits the layer's own margin outside the real edge on every frame, moving in as well as out.
                        move = np.where(So[:, 0], exit_, np.where(enter > -90, enter, -m.get('margin', MARGIN))) + m.get('margin', MARGIN)
                    else: move = np.maximum(0.0, np.where(So[:, 0], exit_, enter) + min(2, m.get('margin', MARGIN)))
                    idx = {int(v): i for i, v in enumerate(hull)}
                    for _ in range(2):
                        move = np.array([(move[idx[prv[int(v)]]] + 2 * move[i] + move[idx[nxt[int(v)]]]) / 4 if prv[int(v)] in idx and nxt[int(v)] in idx else move[i] for i, v in enumerate(hull)])
                    shifts[f] = N * move[:, None]; reach_ = max(reach_, float(move.max()))
                say('OUTLINE', m['layer'], 'per frame, furthest move px', round(reach_, 1))
            ringmove = {}
            if per and m.get('ringpairs'):
                # the picture's own edge has its own row of vertices. On every frame that row is put on the true outline of
                # the geometry, in or out, so the drawn edge is right between the poses and not only at them.
                rn = {a: b for a, b in m['ringpairs']}; rp = {b: a for a, b in m['ringpairs']}; ring = np.array([i for i in rn if i in rp and rn[i] in rp and rp[i] in rn], int)
                if len(ring) >= 3:
                    ri = {int(v): i for i, v in enumerate(ring)}
                    def rnormals(Q):
                        tgt = Q[[rn[int(i)] for i in ring]] - Q[[rp[int(i)] for i in ring]]; nn = np.column_stack((tgt[:, 1], -tgt[:, 0]))
                        return nn / np.maximum(np.hypot(nn[:, 0], nn[:, 1]), 1e-9)[:, None]
                    rside = np.ones(len(ring))
                    if A0 is not None:
                        N0 = rnormals(m['pts']); Q0 = m['pts'][ring]
                        rside = np.where(alpha_at(A0, Q0[:, 0] + 4 * N0[:, 0], Q0[:, 1] + 4 * N0[:, 1]) > alpha_at(A0, Q0[:, 0] - 4 * N0[:, 0], Q0[:, 1] - 4 * N0[:, 1]), -1.0, 1.0)
                    out_s = np.arange(0, REACH + 0.01, 0.5); in_s = np.arange(0, -SNAP - 0.01, -0.5); far_ = 0.0
                    for f in TS:
                        if f == st(REF): continue
                        M = m['sil'][f].astype(np.float32)
                        if f in pose_of:
                            A = layer_alpha(m['layer'], pose_of[f])
                            if A is not None: M = np.maximum(M, (A >= 0.5).astype(np.float32))
                        Q = rig_pos_cache(m, f) + raw_d[f]; N = rnormals(Q) * rside[:, None]; base = Q[ring]
                        So = np.stack([alpha_at(M, base[:, 0] + s_ * N[:, 0], base[:, 1] + s_ * N[:, 1]) for s_ in out_s], 1) > 0.5
                        Si = np.stack([alpha_at(M, base[:, 0] + s_ * N[:, 0], base[:, 1] + s_ * N[:, 1]) for s_ in in_s], 1) > 0.5
                        exit_ = np.where((~So).any(1), out_s[(~So).argmax(1)], 0.0); enter = np.where(Si.any(1), in_s[Si.argmax(1)] + 0.5, -1.0)
                        move = np.where(So[:, 0], exit_, enter) + 1.0
                        for _ in range(2):
                            move = np.array([(move[ri[rp[int(v)]]] + 2 * move[i] + move[ri[rn[int(v)]]]) / 4 if rp[int(v)] in ri and rn[int(v)] in ri else move[i] for i, v in enumerate(ring)])
                        raw_d[f][ring] += N * move[:, None]; far_ = max(far_, float(np.abs(move).max()))
                    say('RING', m['layer'], 'edge vertices', len(ring), 'furthest move px', round(far_, 1))
            for f in TS:
                if f in shifts: add = shifts[f]
                else:
                    f0 = max(x for x in pf if x <= f); f1 = min(x for x in pf if x >= f); u = (f - f0) / max(f1 - f0, 1e-9)
                    e0 = np.einsum('nij,nj->ni', np.linalg.inv(Lh[f0]), shifts[f0]); e1 = np.einsum('nij,nj->ni', np.linalg.inv(Lh[f1]), shifts[f1])
                    add = np.einsum('nij,nj->ni', Lh[f], e0 * (1 - u) + e1 * u)
                raw_d[f][hull] += add
        # 2a. edge fit. A surface point near the rim of a round limb rolls toward or away from the edge as the limb
        #     turns, so a mesh that only follows surface points puts each pose picture's edge on a different line of the
        #     mesh (doubled outlines in a fade). A limb reads as a flat shape whose edge is its silhouette, so every
        #     vertex in a band along the reference edge keeps its own depth inside the true silhouette on every frame.
        #     Deeper in, vertices follow the surface as before. Pictures are pulled through this mesh afterwards, so
        #     each one is still exact at its own pose.
        if EDGEFIT and moving and m.get('sil') and all(m['sil'].get(f) is not None for f in TS):
            def _box(a_, r_):
                k_ = 2 * r_ + 1; p_ = np.pad(a_, r_, mode='edge'); c_ = np.cumsum(np.cumsum(p_, 0), 1); c_ = np.pad(c_, ((1, 0), (1, 0)))
                return (c_[k_:, k_:] - c_[:-k_, k_:] - c_[k_:, :-k_] + c_[:-k_, :-k_]) / (k_ * k_)
            R_ = int(EDGE_BAND) + 14
            def sdepth(mask):
                out_ = np.zeros(mask.shape, np.float32); cur = mask.copy(); inv = ~mask
                def grow1(m_, i_):                       # alternate 4 and 8 neighbours: close to round distances
                    p_ = np.pad(m_, 1); o_ = p_[1:-1, 1:-1] | p_[:-2, 1:-1] | p_[2:, 1:-1] | p_[1:-1, :-2] | p_[1:-1, 2:]
                    if i_ % 2: o_ |= p_[:-2, :-2] | p_[:-2, 2:] | p_[2:, :-2] | p_[2:, 2:]
                    return o_
                for i_ in range(R_): out_ -= ~cur; cur = grow1(cur, i_)
                for i_ in range(R_): inv = grow1(inv, i_); out_ += ~inv
                return _box(out_, 1)
            def bil(S_, x_, y_):
                c_ = np.clip(x_ + W / 2 - 0.5, 0, W - 1.001); r_ = np.clip(H - y_ - 0.5, 0, H - 1.001); c0 = c_.astype(int); r0 = r_.astype(int); fc = c_ - c0; fr_ = r_ - r0
                return (S_[r0, c0] * (1 - fc) + S_[r0, c0 + 1] * fc) * (1 - fr_) + (S_[r0 + 1, c0] * (1 - fc) + S_[r0 + 1, c0 + 1] * fc) * fr_
            pose2 = {st(fr): fr for fr in FRAMES}
            def mask_at(f_):
                M_ = np.asarray(m['sil'][f_]) > 0
                if f_ in pose2:
                    A_ = layer_alpha(m['layer'], pose2[f_])
                    if A_ is not None: M_ = M_ | (A_ >= 0.5)
                return M_
            d0 = bil(sdepth(mask_at(st(REF))), m['pts'][:, 0], m['pts'][:, 1])
            band = (np.arange(n) >= hn) & (d0 > -3) & (d0 < EDGE_BAND); wv = np.clip((EDGE_BAND - d0) / (EDGE_BAND / 2), 0, 1); far_ = 0.0
            if band.any():
                for f in TS:
                    if f == st(REF): continue
                    Sf = sdepth(mask_at(f)); grow_, gcol_ = np.gradient(Sf)
                    Q = rig_pos_cache(m, f) + raw_d[f]; q = Q[band].copy()
                    for _ in range(5):
                        e_ = d0[band] - bil(Sf, q[:, 0], q[:, 1]); gx_ = bil(gcol_, q[:, 0], q[:, 1]); gy_ = -bil(grow_, q[:, 0], q[:, 1]); gl_ = np.hypot(gx_, gy_)
                        stp = np.clip(e_, -3, 3) * (gl_ > 0.3) / np.maximum(gl_, 0.3)
                        q[:, 0] += gx_ / np.maximum(gl_, 1e-6) * stp; q[:, 1] += gy_ / np.maximum(gl_, 1e-6) * stp
                    mv = (q - Q[band]) * wv[band][:, None]; ln_ = np.hypot(mv[:, 0], mv[:, 1]); mv *= np.minimum(1.0, 12.0 / np.maximum(ln_, 1e-6))[:, None]
                    raw_d[f][band] += mv; far_ = max(far_, float(np.hypot(mv[:, 0], mv[:, 1]).max()))
                say('EDGEFIT', m['layer'], 'band vertices', int(band.sum()), 'of', n, 'furthest move px', round(far_, 1))
        # 2b. no flicker: each vertex's correction is eased over neighbouring frames, measured in its own bone frame
        Lall = {f: blend_linear(m, f) for f in TS}
        for _ in range(SMOOTH):
            loc = [np.einsum('nij,nj->ni', np.linalg.inv(Lall[f]), raw_d[f]) for f in TS]
            for i, f in enumerate(TS):
                if f == st(REF): continue
                e = (loc[max(i - 1, 0)] + 2 * loc[i] + loc[min(i + 1, len(TS) - 1)]) / 4
                raw_d[f] = np.einsum('nij,nj->ni', Lall[f], e)
        # 3. never fold or crush a triangle: pull back the correction of any vertex whose triangle would flip
        T = np.array(m['tris']); alphas = []
        def areas(Q): return (Q[T[:, 1], 0] - Q[T[:, 0], 0]) * (Q[T[:, 2], 1] - Q[T[:, 0], 1]) - (Q[T[:, 1], 1] - Q[T[:, 0], 1]) * (Q[T[:, 2], 0] - Q[T[:, 0], 0])
        a_ref = areas(m['pts'])
        for f in TS:
            D = raw_d[f]; alpha = np.ones(n)
            if D.any():
                P = rig_pos_cache(m, f); a_rig = areas(P)
                for _ in range(40):
                    a_now = areas(P + D * alpha[:, None])
                    bad = (a_now * a_ref <= 0) & (a_rig * a_ref > 0) | ((np.abs(a_now) < CRUSH * np.abs(a_rig)) & (np.abs(a_rig) > 0.5))
                    if not bad.any(): break
                    hit = np.zeros(n, bool); hit[T[bad].ravel()] = True; alpha[hit] *= 0.75
            alphas.append(alpha)
        # the pull-back itself must not flicker either: take the strongest pull-back within two frames, then ease it
        nT = len(TS); low = [np.min([alphas[j] for j in range(max(i - 2, 0), min(i + 3, nT))], 0) for i in range(nT)]
        for i, f in enumerate(TS):
            a = (low[max(i - 1, 0)] + 2 * low[i] + low[min(i + 1, nT - 1)]) / 4
            m['off'][f] = raw_d[f] * a[:, None]; worst = max(worst, float(np.hypot(m['off'][f][:, 0], m['off'][f][:, 1]).max()))
        # 4. untangle: where the flat rig itself folds the mesh (a limb showing another side), the folded vertices are
        #    relaxed between their neighbours on that frame, so hidden geometry tucks in behind the outline instead of
        #    showing through as teeth
        if UNTANGLE:
            nb = [set() for _ in range(n)]
            for t_ in T:
                for a_ in t_: nb[a_] |= {int(b_) for b_ in t_ if b_ != a_}
            hullset = set(range(hn)); fixed_ = 0; rel = {}
            for f in TS:
                if f == st(REF): continue
                P = rig_pos_cache(m, f); Q = P + m['off'][f]; Q0 = Q.copy()
                for _ in range(80):
                    a_now = areas(Q); bad = (a_now * a_ref <= 0) | (np.abs(a_now) < 0.08 * np.abs(a_ref))
                    if not bad.any(): break
                    for v_ in set(T[bad].ravel().tolist()):
                        ring = [b_ for b_ in nb[v_] if (b_ in hullset) == (v_ in hullset)] or list(nb[v_])
                        Q[v_] = 0.5 * Q[v_] + 0.5 * Q[ring].mean(0)
                rel[f] = Q - Q0; fixed_ = max(fixed_, int((np.abs(rel[f]).sum(1) > 0.01).sum()))
            if fixed_:
                fs = [f for f in TS if f in rel]
                for i, f in enumerate(fs):      # eased over neighbouring frames so the tuck does not pop
                    e = (rel[fs[max(i - 1, 0)]] + 2 * rel[f] + rel[fs[min(i + 1, len(fs) - 1)]]) / 4
                    m['off'][f] = m['off'][f] + e; worst = max(worst, float(np.hypot(m['off'][f][:, 0], m['off'][f][:, 1]).max()))
                say('UNTANGLE', m['layer'], 'most vertices relaxed on one frame', fixed_)
        res = [float(np.hypot(*(m['truth'][vi][f] - (rig_pos_cache(m, f)[vi] + m['off'][f][vi])))) for f in TS for vi in range(n) if f in m['truth'][vi]]
        raw = [float(np.hypot(*(m['truth'][vi][f] - rig_pos_cache(m, f)[vi]))) for f in TS for vi in range(n) if f in m['truth'][vi]]
        if raw and np.mean(raw) >= 0.3: say('RESID', m['layer'], 'bones only mean/p95 px', round(float(np.mean(raw)), 2), round(float(np.percentile(raw, 95)), 1), 'with mesh keys', round(float(np.mean(res)), 2), round(float(np.percentile(res, 95)), 1))
        if worst < DEFORM_MIN: del m['off']
        else: say('DEFORM', m['layer'], 'largest correction px', round(worst, 1))

if VISCHECK and FRAMES:
    for m in meshes:
        for fr in FRAMES:
            f = st(fr); hd = m.get('hid', {}).get(f)
            if not hd: continue
            A = layer_alpha(m['layer'], fr); nh = sum(1 for v in hd.values() if v[0]); off_pic = 0
            if A is not None: off_pic = sum(1 for v in hd.values() if not v[0] and alpha_at(A, np.array([v[1]]), np.array([v[2]]))[0] < 0.5)
            say('VISIBLE', m['layer'], 'pose frame', f, 'tracked surface points', len(hd), 'behind own layer', nh, 'not in the picture (covered by another layer or cut)', off_pic)
        worst_f = max(m.get('hid', {}), key=lambda f_: sum(1 for v in m['hid'][f_].values() if v[0]), default=None)
        if worst_f is not None: say('VISIBLE', m['layer'], 'most hidden at time', worst_f, sum(1 for v in m['hid'][worst_f].values() if v[0]), 'of', len(m['hid'][worst_f]))
if PERFRAME and FRAMES:      # the true outline of each layer's geometry on every frame, kept beside the rig so the preview can measure edge accuracy
    np.savez_compressed(os.path.join(OUT, 'sil.npz'), **{'%s|%s' % (m['safe'], f): v for m in meshes if m.get('sil') for f, v in m['sil'].items() if v is not None})
POSED = {}
def posed(m, f):
    """Every vertex of a layer where the flat rig puts it at time f, with the depth of its surface point (nan if unknown)."""
    key = (m['layer'], f)
    if key not in POSED:
        P = rig_pos(m, f) + (m['off'][f] if 'off' in m else 0)
        POSED[key] = (P, np.array([z.get(f, np.nan) for z in m['zall']]))
    return POSED[key]
def depth_votes(A, B, f):
    """(count where A is nearer, count where B is nearer) over A's vertices that land inside B's triangles."""
    P, za = posed(A, f); PB, zB = posed(B, f); keep = ~np.isnan(za); P = P[keep]; za = za[keep]
    tb = np.array([t for t in B['tris'] if not np.isnan(zB[list(t)]).any()])
    if len(P) < 3 or not len(tb): return 0, 0
    T = PB[tb]; Z = zB[tb]
    if P[:, 0].max() < T[:, :, 0].min() or P[:, 0].min() > T[:, :, 0].max() or P[:, 1].max() < T[:, :, 1].min() or P[:, 1].min() > T[:, :, 1].max(): return 0, 0
    a, b, c = T[:, 0], T[:, 1], T[:, 2]; v0 = b - a; v1 = c - a; den = v0[:, 0] * v1[:, 1] - v0[:, 1] * v1[:, 0]
    ok = np.abs(den) > 1e-9; den = np.where(ok, den, 1.0)
    d = P[:, None, :] - a[None]; u = (d[:, :, 0] * v1[None, :, 1] - d[:, :, 1] * v1[None, :, 0]) / den; v = (v0[None, :, 0] * d[:, :, 1] - v0[None, :, 1] * d[:, :, 0]) / den
    hit = ok[None] & (u >= 0) & (v >= 0) & (u + v <= 1)
    pi, ti = np.nonzero(hit)
    if not len(pi): return 0, 0
    _, first = np.unique(pi, return_index=True); pi, ti = pi[first], ti[first]
    zb = Z[ti, 0] * (1 - u[pi, ti] - v[pi, ti]) + Z[ti, 1] * u[pi, ti] + Z[ti, 2] * v[pi, ti]
    near = np.abs(za[pi] - zb) > 1e-6
    return int(((za[pi] < zb) & near).sum()), int(((za[pi] > zb) & near).sum())
def depth_map(m, f, q=2):
    """Depth picture of one layer at time f: its posed triangles filled with the depth of their surface points."""
    P, z = posed(m, f); w, h = W // q + 1, H // q + 1; out = np.full((h, w), np.nan, np.float32)
    X = (P[:, 0] + W / 2) / q; Y = (H - P[:, 1]) / q
    for t in m['tris']:
        t = list(t); zt = z[t]
        if np.isnan(zt).any(): continue
        x, y = X[t], Y[t]; x0 = max(int(x.min()), 0); x1 = min(int(x.max()) + 1, w - 1); y0 = max(int(y.min()), 0); y1 = min(int(y.max()) + 1, h - 1)
        if x1 < x0 or y1 < y0: continue
        den = (x[1] - x[0]) * (y[2] - y[0]) - (y[1] - y[0]) * (x[2] - x[0])
        if abs(den) < 1e-9: continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        u = ((gx - x[0]) * (y[2] - y[0]) - (gy - y[0]) * (x[2] - x[0])) / den; v = ((x[1] - x[0]) * (gy - y[0]) - (y[1] - y[0]) * (gx - x[0])) / den
        ins = (u >= 0) & (v >= 0) & (u + v <= 1)
        if ins.any(): out[y0:y1 + 1, x0:x1 + 1][ins] = (zt[0] * (1 - u - v) + zt[1] * u + zt[2] * v)[ins]
    return out
ORDER = {}
if 'dump' in opt:
    import pickle
    pickle.dump([dict(layer=m['layer'], tris=m['tris'], truth=m['truth'], truthz=m['truthz'], pts=m['pts']) for m in meshes], open(opt['dump'], 'wb'))
if DRAWORDER and FRAMES:
    one = {}
    for m in meshes: one.setdefault(m['layer'], m)                 # list order: top first
    names = list(one); rank = {n: i for i, n in enumerate(names)}
    def votes_at(f):
        maps = {n: depth_map(one[n], f) for n in names}; out = {}
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                both = ~np.isnan(maps[a]) & ~np.isnan(maps[b]); n = int(both.sum())
                if n < 12: continue                                         # the two layers do not really overlap here
                x = int((maps[a][both] < maps[b][both]).sum()); out[(a, b)] = (x, n - x)   # a is above b in the list
        return out
    ref_v = votes_at(st(REF))
    sign = 1 if sum(x for x, y in ref_v.values()) >= sum(y for x, y in ref_v.values()) else -1   # which way depth runs
    def decided(v):
        x, y = v if sign > 0 else v[::-1]; t = x + y
        return 'above' if x >= 0.7 * t else 'below' if y >= 0.7 * t else None
    trusted = {k for k, v in ref_v.items() if decided(v) == 'above'}
    say('DRAWORDER pairs overlapping at reference', len(ref_v), 'agreeing with the layer list', len(trusted), 'disagreeing', {k: v for k, v in ref_v.items() if k not in trusted})
    for f in TS:
        v = votes_at(f); flips = [k for k in v if (k in trusted or k not in ref_v) and decided(v[k]) == 'below' and not any(u_[0] in (label(k[0]), label(k[1])) for u_ in UNDER)]   # pairs that only meet later count too
        lean = {k: x for k, x in v.items() if (k in trusted or k not in ref_v) and (x[1] if sign > 0 else x[0]) > 0.5 * sum(x)}
        if lean: say('DRAWORDER-LEAN frame', f, lean)
        edges = {n: set() for n in names}                              # edges[x] = layers that must be drawn above x
        for (a, b) in v:
            if (a, b) in flips: edges[a].add(b)
            else: edges[b].add(a)
        # bottom to top, always taking the lowest layer of the list that is free to go next
        left = set(names); out = []
        while left:
            free = [n for n in left if not any(n in edges[x] for x in left if x != n)]
            if not free: out = None; break
            n = max(free, key=rank.get); out.append(n); left.remove(n)
        if out is None: say('DRAWORDER frame', f, 'has a cycle, keeping the list order'); out = names[::-1]
        ORDER[f] = out
        if flips: say('DRAWORDER frame', f, 'swapped', [(k, v[k]) for k in flips])

# Trim bones by movement: a bone that never moves against its parent is folded into that parent, exactly
setup = locals_at(REFW, order, parents)
def moves(k):
    s = setup[k]
    for f in TS:
        c = locals_at(WORLD[f], [k], parents)[k]
        if (abs((c['rotation'] - s['rotation'] + 180) % 360 - 180) > 0.05 or abs(c['x'] - s['x']) > 0.05 or abs(c['y'] - s['y']) > 0.05
                or abs(c['scaleX'] - 1) > 1e-3 or abs(c['scaleY'] - 1) > 1e-3 or abs(c['shearY']) > 0.05): return True
    return False
if TRIM and FRAMES:
    moving = {k for k in order if moves(k)}
    def kept(k):
        while k is not None and k not in moving: k = parents[k]
        return k
    for m in meshes:
        for i, w in enumerate(m['weights']):
            if w is None: continue
            merged = {}
            for k, v in w.items(): merged[kept(k)] = merged.get(kept(k), 0) + v
            m['weights'][i] = merged
    say('trim bones by movement:', len(order), 'bones ->', len(moving))
    parents = {k: kept(parents[k]) for k in moving}; order = [k for k in order if k in moving]
    setup = locals_at(REFW, order, parents)
REFW[None] = np.eye(3)

# ================================================================ 4. images: one per frame, pulled back to the reference pose
def sample(img, cols, rows):
    """Bilinear lookup in a premultiplied float image; outside the canvas is transparent."""
    h, w = img.shape[:2]; c0 = np.floor(cols - 0.5).astype(int); r0 = np.floor(rows - 0.5).astype(int)
    fc = (cols - 0.5 - c0)[:, None]; fr = (rows - 0.5 - r0)[:, None]; out = 0
    for dr, wr in ((0, 1 - fr), (1, fr)):
        for dc, wc in ((0, 1 - fc), (1, fc)):
            r = r0 + dr; c = c0 + dc; ok = (r >= 0) & (r < h) & (c >= 0) & (c < w)
            out = out + img[np.clip(r, 0, h - 1), np.clip(c, 0, w - 1)] * (wr * wc * ok[:, None])
    return out
UNPOSED = {}
def unpose(layer_meshes, frame_img, f, want_blind=False):
    """Texture for one frame: every texel of the reference mesh takes the pixel its posed triangle covers at that frame."""
    x0, y0, w, h = layer_meshes[0]['rect']; tex = np.zeros((h, w, 4), np.float32); blind = np.zeros((h, w), bool)
    delta = {k: WORLD[f][k] @ np.linalg.inv(REFW[k]) for k in order}; delta[None] = np.eye(3)
    for m in layer_meshes:
        ref = np.column_stack((m['pts'][:, 0] + W / 2 - x0, H - m['pts'][:, 1] - y0))
        now = np.array([sum((delta[k] @ np.array([x, y, 1.0]))[:2] * v for k, v in (wt or {None: 1.0}).items()) for (x, y), wt in zip(m['pts'], m['weights'])])
        if 'off' in m: now = now + m['off'][f]
        UNPOSED['%s|%s' % (m['safe'], f)] = now.copy()           # where the picture was pulled from, to check against what the rig file plays
        now = np.column_stack((now[:, 0] + W / 2, H - now[:, 1]))
        for tri in m['tris']:
            p = ref[tri]; q = now[tri]
            c0, r0 = np.floor(p.min(0)).astype(int); c1, r1 = np.ceil(p.max(0)).astype(int)
            c0, r0, c1, r1 = max(c0, 0), max(r0, 0), min(c1, w - 1), min(r1, h - 1)
            if c1 < c0 or r1 < r0: continue
            gx, gy = np.meshgrid(np.arange(c0, c1 + 1) + 0.5, np.arange(r0, r1 + 1) + 0.5)
            d = (p[1, 1] - p[2, 1]) * (p[0, 0] - p[2, 0]) + (p[2, 0] - p[1, 0]) * (p[0, 1] - p[2, 1])
            if abs(d) < 1e-9: continue
            l0 = ((p[1, 1] - p[2, 1]) * (gx - p[2, 0]) + (p[2, 0] - p[1, 0]) * (gy - p[2, 1])) / d
            l1 = ((p[2, 1] - p[0, 1]) * (gx - p[2, 0]) + (p[0, 0] - p[2, 0]) * (gy - p[2, 1])) / d
            l2 = 1 - l0 - l1; ins = (l0 >= -1e-3) & (l1 >= -1e-3) & (l2 >= -1e-3)
            if not ins.any(): continue
            src = l0[ins][:, None] * q[0] + l1[ins][:, None] * q[1] + l2[ins][:, None] * q[2]
            tex[gy[ins].astype(int), gx[ins].astype(int)] = sample(frame_img, src[:, 0], src[:, 1])
            dq = (q[1, 1] - q[2, 1]) * (q[0, 0] - q[2, 0]) + (q[2, 0] - q[1, 0]) * (q[0, 1] - q[2, 1])
            if dq / d < 0.15: blind[gy[ins].astype(int), gx[ins].astype(int)] = True      # folded away or squashed thin in this pose
    a = tex[:, :, 3:]; rgb = np.where(a > 1e-4, tex[:, :, :3] / np.maximum(a, 1e-4), 0)
    out = (np.clip(np.concatenate((rgb, a), 2), 0, 1) * 255 + 0.5).astype(np.uint8)
    return (out, blind) if want_blind else out

packed = {}                                   # region name -> RGBA uint8, for the atlas
by_layer = {}
for m in meshes: by_layer.setdefault(m['layer'], []).append(m)
sequences = {}                                # layer -> list of region index per frame
BLEND = {'add': 'additive', 'multiply': 'multiply', 'screen': 'screen'}
darkness = {}
shadows = {}                                  # layer -> number of shadow pictures (one per rendered pose)
def travel(m): return float(np.mean([np.hypot(*(rig_pos_cache(m, f) - m['pts']).T).mean() for f in TS])) if TS else 0.0
def box(a, r):
    """Box blur of a 2D array, radius r."""
    if r < 1: return a
    k = 2 * r + 1; p = np.pad(a, r, mode='edge'); c = np.cumsum(np.cumsum(p, 0), 1); c = np.pad(c, ((1, 0), (1, 0)))
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)
for layer, ms in by_layer.items():
    safe = ms[0]['safe']; x0, y0, w, h = ms[0]['rect']
    base = read(os.path.join(OUT, 'images', safe + '.png')); packed[safe] = base
    for p in ms[0]['passes']: packed['%s_Passes/%s' % (safe, p)] = read(os.path.join(OUT, 'images', safe + '_Passes', p + '.png'))
    frames_png = {f: os.path.join(PNGDIR, '%s_%s_%04d.png' % (NAME, label(layer), f)) for f in FRAMES}
    if len(FRAMES) < 2 or not SEQ or not all(os.path.exists(p) for p in frames_png.values()): continue
    raw_ = [read(frames_png[f]) for f in FRAMES]
    if all(r.shape == raw_[0].shape and np.array_equal(r, raw_[0]) for r in raw_[1:]): say('STILL', layer, 'one picture for every frame'); continue
    unique = []; index = []; fracs = []; every = []
    for f in FRAMES:
        if f == REF: tex = base
        else:
            img = read(frames_png[f]).astype(np.float32) / 255; img[:, :, :3] *= img[:, :, 3:]
            tex, blind = unpose(ms, img, st(f), True)
            if FILL and blind.any() and base.shape == tex.shape:
                # geometry this pose cannot see (turned away, tucked behind the outline) keeps the reference picture, eased in
                w_ = np.clip(box(blind.astype(np.float32), 2) * 1.5, 0, 1)[:, :, None]; w_ = w_ * (base[:, :, 3:] > 0)
                bp = base.astype(np.float32); tp = tex.astype(np.float32)
                ta = tp[:, :, 3:] / 255 * (1 - w_); ba = bp[:, :, 3:] / 255 * w_; oa = ta + ba
                tex = np.concatenate(((tp[:, :, :3] * ta + bp[:, :, :3] * ba) / np.maximum(oa, 1e-6), oa * 255), 2).round().astype(np.uint8)
                say('FILL', layer, 'pose', f, 'texels taken from the reference picture', int(blind.sum()))
        every.append(tex)
    if REGISTER and len(every) == len(FRAMES) and REF in FRAMES:
        # Two pictures shown through one mesh during a fade must have their edges on the same line of the mesh, or the
        # outline is doubled. The pose pictures arrive with edges a few px off the reference picture's edge in places
        # (the outline only follows the silhouette at its vertices). Each one is slid, near its edge only, along its
        # own edge normal until its edge lies on the reference picture's edge. Deeper than REG_DEPTH px nothing moves.
        def sdist(mask, R=REG_DEPTH + 4):
            out_ = np.zeros(mask.shape, np.float32); cur = mask.copy(); inv = ~mask
            for _ in range(R): out_ += ~cur; cur = dilate(cur, 1)
            for _ in range(R): inv = dilate(inv, 1); out_ -= ~inv
            return box(out_, 1)
        ri = FRAMES.index(REF); Sr = sdist(every[ri][:, :, 3] > 127)
        regd = {}
        for k_ in range(len(every)):
            t_ = every[k_]
            if k_ == ri or t_.shape != every[ri].shape: continue
            Si = sdist(t_[:, :, 3] > 127); gy, gx = np.gradient(box(Si, 2)); gl = np.maximum(np.hypot(gx, gy), 1e-3)
            fall = np.clip((REG_DEPTH + Sr) / (REG_DEPTH * 0.6), 0, 1) * (np.abs(Sr) < REG_DEPTH + 3)
            d_ = np.clip(Sr - Si, -REG_DEPTH, REG_DEPTH) * fall; d_ = box(box(d_, REG_SMOOTH), REG_SMOOTH)     # smooth along the edge: only a slide the mesh's vertices can follow
            hh, ww = Si.shape; yy, xx = np.mgrid[0:hh, 0:ww].astype(np.float32)
            sx = np.clip(xx + d_ * gx / gl, 0, ww - 1.001); sy = np.clip(yy + d_ * gy / gl, 0, hh - 1.001)
            x0_ = sx.astype(int); y0_ = sy.astype(int); fx = (sx - x0_)[:, :, None]; fy = (sy - y0_)[:, :, None]; tf = t_.astype(np.float32)
            tf[:, :, :3] *= tf[:, :, 3:4] / 255.0                                  # blend premultiplied so no dark fringe is pulled in
            o_ = (tf[y0_, x0_] * (1 - fx) + tf[y0_, x0_ + 1] * fx) * (1 - fy) + (tf[y0_ + 1, x0_] * (1 - fx) + tf[y0_ + 1, x0_ + 1] * fx) * fy
            keep = o_[:, :, 3] < 8; o_[:, :, :3] = np.where(keep[:, :, None], t_[:, :, :3], o_[:, :, :3] * 255.0 / np.maximum(o_[:, :, 3:4], 1.0))
            every[k_] = np.clip(np.round(o_), 0, 255).astype(np.uint8); regd[k_] = (d_ * gx / gl, d_ * gy / gl)
            say('REGISTER', layer, 'pose', FRAMES[k_], 'edge slid, mean/max px', round(float(np.abs(d_[np.abs(Sr) < 1.5]).mean()), 2), round(float(np.abs(d_).max()), 1))
    if REGISTER and len(every) == len(FRAMES) and REF in FRAMES and regd:
        # Sliding a picture's edge would leave it wrong at its own pose. The mesh takes the same slide the other way:
        # a vertex whose texel was slid by d now sits where the mesh used to put the texel d away, so at its own pose
        # every picture is exactly where it was rendered. Between two poses the slide is mixed by time, as the
        # pictures are, so both pictures still share one edge all the way through the fade.
        hh, ww = every[0].shape[:2]; pos_t = [st(f_) for f_ in FRAMES]
        for m in ms:
            if 'off' not in m: continue
            vc = np.clip(np.round(m['pts'][:, 0] + W / 2 - x0).astype(int), 0, ww - 1); vr = np.clip(np.round(H - m['pts'][:, 1] - y0).astype(int), 0, hh - 1)
            dv = {k_: np.stack([dx_[vr, vc], -dy_[vr, vc]], 1) for k_, (dx_, dy_) in regd.items()}        # rig axes: y up
            T_ = np.array(m['tris']); e_ref = np.stack([m['pts'][T_[:, 1]] - m['pts'][T_[:, 0]], m['pts'][T_[:, 2]] - m['pts'][T_[:, 0]]], 2)
            good = np.abs(np.linalg.det(e_ref)) > 1e-6; inv_ref = np.zeros_like(e_ref); inv_ref[good] = np.linalg.inv(e_ref[good]); most = 0.0
            for f in TS:
                j = max(i_ for i_ in range(len(pos_t)) if pos_t[i_] <= f + 1e-9); j2 = min(j + 1, len(pos_t) - 1)
                t = 0.0 if j2 == j else (f - pos_t[j]) / (pos_t[j2] - pos_t[j])
                d_v = (1 - t) * dv.get(j, 0.0) + t * dv.get(j2, 0.0)
                if not np.any(d_v): continue
                now = rig_pos_cache(m, f) + m['off'][f]
                e_now = np.stack([now[T_[:, 1]] - now[T_[:, 0]], now[T_[:, 2]] - now[T_[:, 0]]], 2); A_ = e_now @ inv_ref      # each triangle's map from the reference shape
                J = np.zeros((len(now), 2, 2)); cnt = np.zeros(len(now))
                for c_ in range(3): np.add.at(J, T_[good, c_], A_[good]); np.add.at(cnt, T_[good, c_], 1)
                J[cnt > 0] /= cnt[cnt > 0, None, None]; J[cnt == 0] = np.eye(2)
                mv = np.einsum('vij,vj->vi', J, d_v * np.ones((len(now), 2))); ln_ = np.hypot(*mv.T); lim_ = 1.5 * np.hypot(*(d_v * np.ones((len(now), 2))).T) + 0.5
                mv *= np.minimum(1.0, lim_ / np.maximum(ln_, 1e-6))[:, None]                 # a squashed triangle must not blow the move up
                m['off'][f] = m['off'][f] + mv; most = max(most, float(np.hypot(*mv.T).max()))
            say('REGISTER', layer, 'mesh takes the slide, furthest vertex move px', round(most, 1))
    if LIFT and len(every) == len(FRAMES):
        # A shadow cast by a layer in front (a hand on a wrist band, an arm on the dress) is hidden under that layer in
        # its own pose and only shows, wrongly, once the layer has moved off it. Texels that a layer in front covers at
        # the picture's own pose are never seen at that pose, so they are free: where such a texel is darker than the
        # same texel in a pose that does show it, it takes that pose's colour. Every pose still looks exactly as rendered.
        names_ = list(by_layer); front = names_[:names_.index(layer)]; hid = []
        for f in FRAMES:
            cov = np.zeros((H, W), np.float32)
            for o_ in front:
                A_ = layer_alpha(o_, f)
                if A_ is not None: cov = np.maximum(cov, A_)
            if f == REF: ct = cov[y0:y0 + h, x0:x0 + w]
            else: ct = unpose(ms, np.repeat(cov[:, :, None], 4, 2), st(f))[:, :, 3].astype(np.float32) / 255
            hid.append((ct > 0.9) if ct.shape == every[0].shape[:2] else np.zeros(every[0].shape[:2], bool))
        luml = [(t_[:, :, :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)) for t_ in every]
        for k_ in range(len(every)):
            t_ = every[k_]; others = [j for j in range(len(every)) if j != k_ and every[j].shape == t_.shape]
            if not others or not hid[k_].any(): continue
            # Hidden texels take the colour of a pose that shows them, scaled to the brightness this pose has around the
            # patch (spread inward from the visible rim, easing to the other pose's own level deep inside a wide patch).
            # The mask is feathered a few px past the hidden part, so the dark rim of a contact shadow right at the
            # caster's edge fades out instead of leaving an outline of the caster behind.
            lumw = np.array([0.299, 0.587, 0.114], np.float32)
            score = np.stack([np.where(~hid[j] & (every[j][:, :, 3] > 200), box(luml[j], 1), -1.0) for j in others]); pick = score.argmax(0); ok_ = score.max(0) >= 0
            src = np.zeros(t_.shape, np.float32)
            for n_, j in enumerate(others): sel = pick == n_; src[sel] = every[j][sel]
            Ls = box(src[:, :, :3] @ lumw, 2); Lt = box(luml[k_], 2)
            soft = np.maximum(hid[k_].astype(np.float32), np.clip(box(hid[k_].astype(np.float32), LIFT_RING) * 2.2, 0, 1)) if LIFT_RING > 0 else hid[k_].astype(np.float32)
            vis = (soft < 0.02) & ok_ & (t_[:, :, 3] > 200); ratio = np.clip(Lt / np.maximum(Ls, 1.0), 0.25, 1.6)
            known = vis.copy(); near = np.where(vis, ratio, 0.0).astype(np.float32)
            for _ in range(60):
                if known.all(): break
                d_ = box(known.astype(np.float32), 2); new_ = ~known & (d_ > 0.01)
                near[new_] = (box(near * known, 2) / np.maximum(d_, 1e-6))[new_]; known |= new_
            near = np.maximum(np.where(known, box(near, 3), 1.0), LIFT_FLOOR)
            deep = np.clip((box(hid[k_].astype(np.float32), 14) - 0.55) / 0.4, 0, 1); gain = near * (1 - deep) + np.maximum(near, 1.0) * deep
            want = np.clip(src[:, :, :3] * gain[:, :, None], 0, 255)
            w_ = np.clip((Ls * gain - Lt) / (255 * SHADOW_MIN), 0, 1) * soft * ok_ * (t_[:, :, 3] > 0)
            if (w_ > 0.5).sum() < 12: continue
            w_ = box(w_, 1)[:, :, None]; m_ = w_[:, :, 0] > 0.5
            out_ = t_.astype(np.float32); out_[:, :, :3] = out_[:, :, :3] * (1 - w_) + want * w_
            every[k_] = np.round(out_).astype(np.uint8)
            if FRAMES[k_] == REF: base = every[k_]
            say('LIFT', layer, 'pose', FRAMES[k_], 'hidden shadow texels relit', int(m_.sum()))
    for tex in every:
        for i, u in enumerate(unique):
            solid = np.maximum(u[:, :, 3], tex[:, :, 3]) > 8
            frac = float(((np.abs(u.astype(np.int16) - tex.astype(np.int16)).max(2) > 24) & solid).sum() / max(solid.sum(), 1))
            fracs.append(round(frac, 4))
            ch = (np.abs(u.astype(np.int16) - tex.astype(np.int16)).max(2) > 24) & solid; hh, ww = ch.shape[0] // 12 * 12, ch.shape[1] // 12 * 12
            patch = ch[:hh, :ww].reshape(hh // 12, 12, ww // 12, 12).mean((1, 3)).max() if hh and ww else 0.0   # a small but solid change still counts
            if frac < SAME and patch < 0.5: index.append(i); break       # same picture: under SAME of its solid pixels changed visibly
        else: index.append(len(unique)); unique.append(tex)
    say('CHANGED', layer, 'share of solid pixels that differ between frames', fracs)
    if len(unique) < 2: continue
    mode_ = BLEND.get(layer.rsplit('.', 1)[-1].lower()) if '.' in layer else None
    if (SHADOW or CLEAN) and (not SHADOW_ONLY or layer in SHADOW_ONLY) and not mode_ and ms[0].get('islands', 1) == 1 and (SHADOW_ALL or (travel(ms[0]) < STILL and any(travel(o) >= STILL for o in meshes))):
        # A layer that hardly moves but whose picture changes is being shaded by things moving over it. Keep one clean
        # picture (each texel from the pose where it is brightest) and pull every pose's darkening out as its own
        # shadow picture, so the shadows can travel with what casts them instead of fading on the spot.
        lum = [(t_[:, :, :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)) * (t_[:, :, 3] / 255.0) for t_ in every]
        pick = np.argmax(np.stack([box(l_, 4) for l_ in lum]), 0); clean = np.zeros_like(every[0])
        # blend softly across the borders between poses so the clean picture has no seams
        wsum = np.zeros(pick.shape, np.float32); acc = np.zeros(every[0].shape, np.float32)
        for k_, t_ in enumerate(every):
            w_ = box((pick == k_).astype(np.float32), 3); wsum += w_; acc += t_.astype(np.float32) * w_[:, :, None]
        clean = np.round(acc / np.maximum(wsum, 1e-6)[:, :, None]).astype(np.uint8)
        al_ = np.stack([t_[:, :, 3] for t_ in every]).astype(np.float32); lo_ = al_.min(0); hi_ = al_.max(0)
        # where a texel is solid in one pose and gone in another, something was in front of it (an arm over the torso):
        # the surface is really there, so keep it. Elsewhere stay inside every pose's own edge.
        occ = np.clip(box(((hi_ - lo_) > 150).astype(np.float32), 2) * 2, 0, 1) if UNCOVER else 0
        colour = sum(t_.astype(np.float32) * (t_[:, :, 3:4] / 255.0) for t_ in every) / np.maximum(sum(t_[:, :, 3:4] / 255.0 for t_ in every), 1e-6)
        thin = (clean[:, :, 3] < 250) & (hi_ > 250)
        clean[thin] = np.round(colour[thin]).astype(np.uint8)
        # the outline comes from one pose only (the least covered one): mixing poses texel by texel makes a toothed edge
        base_ = al_[int(np.argmax(al_.reshape(len(every), -1).sum(1)))] if EDGE == 'pose' else lo_
        clean[:, :, 3] = np.round(base_ + (hi_ - base_) * occ).astype(np.uint8)
        clean_was = np.min(np.stack([t_[:, :, 3] for t_ in every]), 0)      # the clean picture never reaches past any pose's own edge
        empty_ = set()
        for k_, t_ in (enumerate(every) if SHADOW else ()):
            # the overlay for a pose is that pose's own picture, shown only where it differs from the clean one, so the
            # pose itself is reproduced exactly (colour included) and the rest of the layer never flickers
            diff = np.abs(t_.astype(np.int16) - clean.astype(np.int16)).max(2).astype(np.float32)
            # the overlay takes over as soon as there is any real difference and reaches a few pixels past it, so the
            # soft rim of a shadow is covered too and no bright line of clean picture is left around it
            a_ = np.clip(box(diff, 1) / (255 * SHADOW_MIN), 0, 1); a_ = np.clip(box(a_, 3) * 3, 0, 1); a_ = box(a_, 1)
            sh = t_.copy(); sh[:, :, 3] = np.round(a_ * t_[:, :, 3]).astype(np.uint8)
            if (sh[:, :, 3] > 24).sum() < 20: empty_.add(k_); continue       # this pose adds nothing over the clean picture
            write(os.path.join(OUT, 'images', '%s_Shadow_%02d.png' % (safe, k_)), sh); packed['%s_Shadow_%02d' % (safe, k_)] = sh
        write(os.path.join(OUT, 'images', safe + '.png'), clean); packed[safe] = clean
        if not SHADOW: say('CLEAN', layer, 'still layer: one picture, the unshadowed part of every pose'); continue
        shadows[layer] = [k_ for k_ in range(len(every)) if k_ not in empty_]
        say('SHADOW', layer, 'clean picture plus overlays for poses', shadows[layer]); continue
    for i, tex in enumerate(unique):
        write(os.path.join(OUT, 'images', '%s_%02d.png' % (safe, i)), tex); packed['%s_%02d' % (safe, i)] = tex
    lum_ = [(t_[:, :, :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)) * (t_[:, :, 3] / 255.0) for t_ in unique]
    top_ = np.max(np.stack(lum_), 0); darkness[layer] = [np.maximum(top_ - l_ - 255 * SHADOW_MIN, 0) for l_ in lum_]      # where each picture carries shadow the others do not
    del packed[safe]; os.remove(os.path.join(OUT, 'images', safe + '.png')); sequences[layer] = (len(unique), index)
    say('SEQUENCE', layer, 'images', len(unique), 'per frame', index)
    if OWNUV and len(ms) == 1 and not ('.' in layer and BLEND.get(layer.rsplit('.', 1)[-1].lower())):
        # The picture is not touched: the mesh is laid over each pose picture where it sits at that pose, and those
        # positions become that picture's UVs. All the distortion lives in the polygons.
        m_ = ms[0]; own = []
        for u in range(len(unique)):
            f = FRAMES[index.index(u)]; img_ = read(frames_png[f])
            Q = m_['pts'] if f == REF else rig_pos_cache(m_, st(f)) + (m_['off'][st(f)] if 'off' in m_ else 0)
            c = Q[:, 0] + W / 2; r = H - Q[:, 1]; ys, xs = np.nonzero(img_[:, :, 3] > 0)
            c0 = int(np.floor(c.min())) - 1; c1 = int(np.ceil(c.max())) + 1; r0 = int(np.floor(r.min())) - 1; r1 = int(np.ceil(r.max())) + 1
            if len(xs): c0 = min(c0, int(xs.min()) - 1); c1 = max(c1, int(xs.max()) + 2); r0 = min(r0, int(ys.min()) - 1); r1 = max(r1, int(ys.max()) + 2)
            c0 = max(c0, 0); r0 = max(r0, 0); c1 = min(c1, W); r1 = min(r1, H); crop = img_[r0:r1, c0:c1].copy()
            write(os.path.join(OUT, 'images', '%s_%02d.png' % (safe, u)), crop); packed['%s_%02d' % (safe, u)] = crop
            own.append(dict(uvs=np.column_stack((np.clip((c - c0) / (c1 - c0), 0, 1), np.clip((r - r0) / (r1 - r0), 0, 1))), w=c1 - c0, h=r1 - r0))
        m_['own'] = own; say('OWNUV', layer, 'pictures stored as rendered, sizes', [(o['w'], o['h']) for o in own])

def write_atlas():
    """Pack every image into atlas pages beside the JSON, the way skeleton exports are normally delivered."""
    items = sorted(packed.items(), key=lambda kv: -kv[1].shape[0])
    def pack(size):
        pages = []
        def new_page(): pages.append(dict(x=2, y=2, row=0, regions=[]))
        new_page()
        for name, im in items:
            h, w = im.shape[:2]; pg = pages[-1]
            if w + 4 > size or h + 4 > size: return None
            if pg['x'] + w + 2 > size: pg['x'] = 2; pg['y'] += pg['row'] + 2; pg['row'] = 0
            if pg['y'] + h + 2 > size: new_page(); pg = pages[-1]
            pg['regions'].append((name, pg['x'], pg['y'], w, h)); pg['x'] += w + 2; pg['row'] = max(pg['row'], h)
        return pages
    # the page width that wastes least: fewest pages first, then fewest pixels
    best = None
    for size_ in (256, 512, 1024, 2048, 4096, 8192):
        pg_ = pack(size_)
        if pg_ is None: continue
        cost = (len(pg_), sum(size_ * min(size_, q['y'] + q['row'] + 2) for q in pg_))
        if best is None or cost < best[0]: best = (cost, size_, pg_)
    size, pages = best[1], best[2]; lines = []
    for pg in pages:
        pg['px'] = np.zeros((size, size, 4), np.uint8)
        for name, x, y, w, h in pg['regions']: pg['px'][y:y + h, x:x + w] = packed[name][:, :, :4]
    for i, pg in enumerate(pages):
        used_h = min(size, pg['y'] + pg['row'] + 2); fname = NAME + ('.png' if i == 0 else '_%d.png' % (i + 1))
        write(os.path.join(OUT, fname), pg['px'][:used_h])
        if i: lines.append('')
        lines += [fname, 'size: %d, %d' % (size, used_h), 'filter: Linear, Linear']
        for name, x, y, w, h in pg['regions']: lines += [name, 'bounds: %d, %d, %d, %d' % (x, y, w, h)]
    with open(os.path.join(OUT, NAME + '.atlas'), 'w') as fh: fh.write('\n'.join(lines) + '\n')
    say('ATLAS', len(pages), 'page(s) of', size, 'regions', len(items))
write_atlas()

# ================================================================ 5. document
def fnum(v): return round(float(v), 4)
bones_json = [dict(name='root')]
for k in order:
    s = setup[k]
    bones_json.append(dict(name=k, parent=parents[k] or 'root', length=fnum(LEN[k]), x=fnum(s['x']), y=fnum(s['y']), rotation=fnum(s['rotation'])))
bone_index = {None: 0, **{k: i + 1 for i, k in enumerate(order)}}
slots = []; skin = {}; extra = dict(meshes={}); seq_anim = {}; fade_anim = {}; slot_of = {}; extra_slots = {}
unbound = {}
for m in reversed(meshes):                                     # list order is top to bottom; slots draw back to front
    slot = m['safe'] if m['island'] == 0 else '%s.%d' % (m['safe'], m['island'] + 1)
    entry = dict(name=slot, bone='root', attachment=m['safe'])
    mode = BLEND.get(m['layer'].rsplit('.', 1)[-1].lower()) if '.' in m['layer'] else None
    if mode: entry['blend'] = mode
    slots.append(entry); slot_of[m['layer']] = entry['name']
    x0, y0, w, h = m['rect']; uvs = []; vertices = []
    for (x, y), wt in zip(m['pts'], m['weights']):
        uvs += [fnum((x + W / 2 - x0) / w), fnum((H - y - y0) / h)]
        wt = wt or {None: 1.0}; vertices.append(len(wt))
        if None in wt: unbound[m['layer']] = unbound.get(m['layer'], 0) + 1
        for k, v in wt.items():
            lx, ly, _ = np.linalg.inv(REFW[k]) @ np.array([x, y, 1.0])
            vertices += [bone_index[k], fnum(lx), fnum(ly), fnum(v)]
    att = dict(type='mesh', uvs=uvs, **({'edges': m['edges']} if m.get('edges') else {}), triangles=[i for t in m['tris'] for i in t], vertices=vertices, hull=m['hull'], width=w, height=h)
    own = m.get('own'); fading = FADE and m['layer'] in sequences and mode != 'multiply' and not own
    times = [fnum((st(f) - F0) / fps) for f in FRAMES]
    if m['layer'] in sequences and not own:
        count, index = sequences[m['layer']]; nxt = index[1:] + index[-1:]; r = FRAMES.index(REF) if REF in FRAMES else 0
        # Morph between pictures: a second copy of the mesh sits above the first. The two take turns: the upper one
        # fades in with the next picture, then fades out again once the lower one has quietly taken the picture after.
        # A picture only ever changes on the copy that is hidden at that moment, so nothing pops and nothing shows through.
        low = [index[i] if i % 2 == 0 or not fading else nxt[i] for i in range(len(index))]
        att['path'] = m['safe'] + '_'; att['sequence'] = dict(count=count, start=0, digits=2, setup=low[r])
        seq_anim.setdefault(slot, {})[m['safe']] = dict(sequence=[dict(time=t, mode='hold', index=i) for t, i in zip(times, low)])
    skin[slot] = {m['safe']: att}
    def deform_keys():
        keys = []
        for f in TS:
            flat = []
            for D, wt in zip(m['off'][f], m['weights']):
                for k in (wt or {None: 1.0}):
                    L = np.linalg.inv(WORLD[f][k][:2, :2]) if k is not None else np.eye(2)
                    flat += [round(float(v), 2) for v in L @ D]
            keys.append(dict(time=fnum((f - F0) / fps), vertices=flat))
        return keys
    if 'off' in m and FRAMES: seq_anim.setdefault(slot, {}).setdefault(m['safe'], {})['deform'] = deform_keys()
    if fading or own:
      if fading:
        top = slot + '.fade'; high = [nxt[i] if i % 2 == 0 else index[i] for i in range(len(index))]
        slots.append(dict(name=top, bone='root', attachment=m['safe'] + '.fade', color='ffffff00', **({'blend': mode} if mode else {})))
        fatt = dict(att); fatt['sequence'] = dict(att['sequence'], setup=high[r])
        skin[top] = {m['safe'] + '.fade': fatt}
        seq_anim.setdefault(top, {})[m['safe'] + '.fade'] = dict(sequence=[dict(time=t, mode='hold', index=i) for t, i in zip(times, high)])
        if 'off' in m: seq_anim[top][m['safe'] + '.fade']['deform'] = seq_anim[slot][m['safe']]['deform']
      if True:
        def ramp(on, off):
            # the swap happens inside the middle FADEWIN share of each gap; outside it one picture is fully shown
            prop = all(BONES.get(k, {}).get('affine') for wt in m['weights'] if wt for k in wt)     # a rigid prop: two views blended look doubled, so swap fast
            keys = []; pad = (1 - (PROPWIN if prop else FADEWIN)) / 2
            for i, t in enumerate(times):
                c = on if i % 2 else off
                if i and pad > 0.001: keys.append(dict(time=fnum(times[i - 1] + (t - times[i - 1]) * (1 - pad)), color=c))
                keys.append(dict(time=t, color=c))
                if i + 1 < len(times) and pad > 0.001: keys.append(dict(time=fnum(t + (times[i + 1] - t) * pad), color=c))
            return keys
        def staged(parity):
            # One copy is fully shown at each pose and the other fully hidden. In each gap the incoming copy fades in
            # first, while the outgoing one is still solid, and only then the outgoing one fades away: never see-through,
            # and a hidden copy's next picture can never stick out past the edge of the one being shown.
            prop = all(BONES.get(k, {}).get('affine') for wt in m['weights'] if wt for k in wt)
            keys = []; pad = (1 - (PROPWIN if prop else FADEWIN)) / 2; C = {True: 'ffffffff', False: 'ffffff00'}
            for i, t in enumerate(times):
                on = i % 2 == parity
                if i:
                    a_, b_ = times[i - 1], t; w0 = a_ + (b_ - a_) * pad; w1 = b_ - (b_ - a_) * pad
                    dk = darkness.get(m['layer']); ix = sequences[m['layer']][1]
                    if BIAS > 0 and dk and travel(m) >= STILL and MOVESWAP and ix[i] != ix[i - 1] and 'off' in m:
                        # A moving layer's pictures carry shadows too (a hand's shadow on a wrist band). The same count as
                        # for a still layer, taken triangle by triangle: each triangle's share of a picture's own shadow is
                        # followed to where the mesh puts it on each frame and counted unless a layer above covers it there.
                        fa, fb = st(FRAMES[i - 1]), st(FRAMES[i]); fs = [f for f in TS if fa <= f <= fb]
                        above = [o for o in meshes[:meshes.index(m)] if o.get('sil')]; rx, ry, rw, rh = m['rect']
                        T_ = np.array(m['tris']); cen = m['pts'][T_].mean(1)
                        tc = np.clip((cen[:, 0] + W / 2 - rx).astype(int), 0, rw - 1); tr_ = np.clip((H - cen[:, 1] - ry).astype(int), 0, rh - 1)
                        e1 = m['pts'][T_[:, 1]] - m['pts'][T_[:, 0]]; e2 = m['pts'][T_[:, 2]] - m['pts'][T_[:, 0]]; ar = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
                        def cover(f, grow_=0):
                            now = (rig_pos_cache(m, f) + m['off'][f])[T_].mean(1); cov = np.zeros(len(T_), bool)
                            c_ = np.clip((now[:, 0] + W / 2).astype(int), 0, W - 1); r_ = np.clip((H - now[:, 1]).astype(int), 0, H - 1)
                            for o in above:
                                if o['sil'].get(f) is not None: cov |= (dilate(o['sil'][f], grow_) if grow_ else o['sil'][f])[r_, c_]
                            return cov
                        def shown(pic, f, own):
                            # only shadow that lies under or right beside a covering layer at the picture's own pose: that is
                            # a shadow cast by that layer, which looks wrong once the layer has moved off it. A limb's own
                            # shading, which changes as it turns, is left alone.
                            cast = box(np.maximum(dk[pic] - 255 * DEEP, 0), 2)[tr_, tc] * ar * cover(own, 6)
                            return float((cast * ~cover(f)).sum())
                        c0 = [shown(ix[i - 1], f, fa) for f in fs]; c1 = [shown(ix[i], f, fb) for f in fs]
                        cost = [sum(c0[:j]) + sum(c1[j:]) for j in range(len(fs) + 1)]; j = int(np.argmin(cost))
                        if min(cost) < 0.7 * cost[len(fs) // 2] and cost[len(fs) // 2] > 40 * 255:        # only when it clearly beats swapping in the middle
                            mid = fs[0] if j == 0 else fs[-1] if j == len(fs) else (fs[j - 1] + fs[j]) / 2
                            mid = min(max(mid, fa + 0.25 * (fb - fa)), fb - 0.25 * (fb - fa))     # never right at a pose: that would pop
                            half = BIAS * (fb - fa) / 2; lo_, hi_ = max(fa + 0.02 * (fb - fa), mid - half), min(fb - 0.02 * (fb - fa), mid + half)
                            w0, w1 = (lo_ - F0) / fps, (hi_ - F0) / fps
                            say('SWAP', m['layer'], 'moving layer, pictures', ix[i - 1], '->', ix[i], 'around frame', round(mid, 2), 'shadow showing', [round(c_ / 255) for c_ in c0], [round(c_ / 255) for c_ in c1])
                    if BIAS > 0 and dk and travel(m) < STILL and ix[i] != ix[i - 1]:
                        # A still layer only changes picture because something shades it, and most of that shadow sits
                        # under whatever casts it. On every frame of the gap, the layers above are laid over both pictures
                        # and the shadow left showing is added up; the swap goes where the least wrong shadow is ever seen.
                        fa, fb = st(FRAMES[i - 1]), st(FRAMES[i]); fs = [f for f in TS if fa <= f <= fb]
                        above = [o for o in meshes[:meshes.index(m)] if o.get('sil')]; rx, ry, rw, rh = m['rect']
                        def shown(pic, f):
                            cov = np.zeros((rh, rw), bool)
                            for o in above:
                                if o['sil'].get(f) is not None: cov |= o['sil'][f][ry:ry + rh, rx:rx + rw]
                            return float((dk[pic] * ~cov).sum())
                        c0 = [shown(ix[i - 1], f) for f in fs]; c1 = [shown(ix[i], f) for f in fs]
                        cost = [sum(c0[:j]) + sum(c1[j:]) for j in range(len(fs) + 1)]; j = int(np.argmin(cost))
                        mid = fs[0] if j == 0 else fs[-1] if j == len(fs) else (fs[j - 1] + fs[j]) / 2
                        if LIFT: mid = min(max(mid, fa + 0.2 * (fb - fa)), fb - 0.2 * (fb - fa))     # with hidden shadows relit little is at stake: never swap right at a pose
                        half = BIAS * (fb - fa) / 2; lo_, hi_ = max(fa + 0.02 * (fb - fa), mid - half), min(fb - 0.02 * (fb - fa), mid + half)
                        w0, w1 = (lo_ - F0) / fps, (hi_ - F0) / fps
                        say('SWAP', m['layer'], 'pictures', ix[i - 1], '->', ix[i], 'around frame', round(mid, 2), 'shadow showing', [round(c_ / 255) for c_ in c0], [round(c_ / 255) for c_ in c1])
                    wm = (w0 + w1) / 2
                    keys += [dict(time=fnum(w0), color=C[False]), dict(time=fnum(wm), color=C[True])] if on else [dict(time=fnum(wm), color=C[True]), dict(time=fnum(w1), color=C[False])]
                keys.append(dict(time=t, color=C[on]))
            return keys
        if own:
            # one slot per pose picture, bottom to top in pose order, each with its own UVs on the same mesh. In a gap the
            # incoming picture fades in while the outgoing one is still solid, then the outgoing one fades away.
            index = sequences[m['layer']][1]; r = FRAMES.index(REF) if REF in FRAMES else 0; sp = [staged(0), staged(1)]; C = {True: 'ffffffff', False: 'ffffff00'}
            def win(i):                                   # fade-in start, hand-over, fade-out end of gap i, as staged() times them
                a_ = sp[i % 2]; b_ = sp[(i + 1) % 2]; j = 1 + 3 * (i - 1)
                return a_[j]['time'], a_[j + 1]['time'], b_[j + 1]['time']
            names_o = []
            for u, o in enumerate(own):
                sfx = '' if u == 0 else '.fade' if u == 1 else '.fade%d' % u; sname = slot + sfx; aname = m['safe'] + sfx; names_o.append(sname)
                a_u = dict(att, uvs=[fnum(v) for v in o['uvs'].reshape(-1)], width=o['w'], height=o['h'], path='%s_%02d' % (m['safe'], u)); a_u.pop('sequence', None)
                if u == 0: entry['color'] = C[index[r] == u]
                else: slots.append(dict(name=sname, bone='root', attachment=aname, color=C[index[r] == u]))
                skin[sname] = {aname: a_u}
                if 'off' in m: seq_anim.setdefault(sname, {}).setdefault(aname, {})['deform'] = seq_anim[slot][m['safe']]['deform']
                keys = [dict(time=times[0], color=C[index[0] == u])]
                for i in range(1, len(times)):
                    if index[i] != index[i - 1]:
                        w0, wm, w1 = win(i)
                        if index[i] == u: keys += [dict(time=w0, color=C[False]), dict(time=wm, color=C[True])]
                        elif index[i - 1] == u: keys += [dict(time=wm, color=C[True]), dict(time=w1, color=C[False])]
                    keys.append(dict(time=times[i], color=C[index[i] == u]))
                fade_anim[sname] = dict(rgba=keys)
                extra['meshes'][sname] = dict(vertex_depth=[None if d is None else fnum(d) for d in m['depth']])
            extra_slots[m['layer']] = names_o[2:]
        elif mode: fade_anim[top] = dict(rgba=ramp('ffffffff', 'ffffff00')); fade_anim[slot] = dict(rgba=ramp('ffffff00', 'ffffffff'))
        elif STAGED: fade_anim[top] = dict(rgba=staged(1)); fade_anim[slot] = dict(rgba=staged(0))
        else: fade_anim[top] = dict(rgba=ramp('ffffffff', 'ffffff00'))
    if m['layer'] in shadows and FRAMES:
        hn = m['hull']; kinds = list(shadows[m['layer']]); names_ = {k: '%s.shadow%d' % (slot, k) for k in kinds}
        cv = [hn]
        clipv = []
        for (x, y), wt in zip(m['pts'][:hn], m['weights'][:hn]):
            wt = wt or {None: 1.0}; clipv.append(len(wt))
            for k, v in wt.items():
                lx, ly, _ = np.linalg.inv(REFW[k]) @ np.array([x, y, 1.0]) if k is not None else (x, y, 1)
                clipv += [bone_index[k], fnum(lx), fnum(ly), fnum(v)]
        if RIDE > 0:
            slots.append(dict(name=slot + '.clip', bone='root', attachment=slot + '.clip'))
            skin[slot + '.clip'] = {slot + '.clip': dict(type='clipping', end=names_[kinds[-1]] if kinds else None, vertexCount=hn, vertices=clipv, color='ce3a3aff')}
        movers = [o for o in meshes if o is not m and travel(o) >= STILL]
        for k in kinds:
            fr = FRAMES[k]; tk = st(fr); here = posed(m, tk)[0]
            CP = np.concatenate([posed(o, tk)[0] for o in movers]); CW = [w_ for o in movers for w_ in o['weights']]
            sv = []
            for q, own in zip(here, m['weights']):
                d2 = ((CP - q) ** 2).sum(1); j = int(np.argmin(d2))
                c = math.exp(-math.sqrt(float(d2[j])) / RIDE) if RIDE > 0 else 0.0      # how much this point rides the caster nearest to it
                wt = {}
                for b_, v in (CW[j] or {None: 1.0}).items(): wt[b_] = wt.get(b_, 0) + c * v
                for b_, v in (own or {None: 1.0}).items(): wt[b_] = wt.get(b_, 0) + (1 - c) * v
                top = sorted(wt.items(), key=lambda kv: -kv[1])[:INFL]; top = [(b_, v) for b_, v in top if v >= 0.02] or top[:1]; tot = sum(v for _, v in top)
                sv.append(len(top))
                for b_, v in top:
                    lx, ly, _ = (np.linalg.inv(WORLD[tk][b_]) @ np.array([q[0], q[1], 1.0])) if b_ is not None else (q[0], q[1], 1)
                    sv += [bone_index[b_], fnum(lx), fnum(ly), fnum(v / tot)]
            satt = dict(att, path='%s_Shadow_%02d' % (m['safe'], k)); satt.pop('sequence', None)
            if RIDE > 0: satt['vertices'] = sv
            elif 'off' in m: seq_anim.setdefault(names_[k], {}).setdefault(names_[k], {})['deform'] = seq_anim[slot][m['safe']]['deform']   # same mesh, same correction keys
            slots.append(dict(name=names_[k], bone='root', attachment=names_[k], color='ffffffff' if fr == REF else 'ffffff00'))
            skin[names_[k]] = {names_[k]: satt}
            keys_ = []
            for j, t_ in enumerate(times):
                if j == k:      # the shadow is only shown close to its own pose: SHADOW_HOLD of the gap either side
                    if j and SHADOW_HOLD < 0.999: keys_.append(dict(time=fnum(t_ - (t_ - times[j - 1]) * SHADOW_HOLD), color='ffffff00'))
                    keys_.append(dict(time=t_, color='ffffffff'))
                    if j + 1 < len(times) and SHADOW_HOLD < 0.999: keys_.append(dict(time=fnum(t_ + (times[j + 1] - t_) * SHADOW_HOLD), color='ffffff00'))
                else: keys_.append(dict(time=t_, color='ffffff00'))
            fade_anim[names_[k]] = dict(rgba=sorted(keys_, key=lambda q_: q_['time']))
        extra_slots[m['layer']] = ([slot + '.clip'] if RIDE > 0 else []) + list(names_.values())
    for p in m['passes']:
        skin[slot]['%s_Passes/%s' % (m['safe'], p)] = dict(type='linkedmesh', parent=m['safe'], skin='default', width=w, height=h)
    extra['meshes'][slot] = dict(vertex_depth=[None if d is None else fnum(d) for d in m['depth']])
for layer, n in unbound.items(): say('ROOT-BOUND', layer, n, 'vertices follow no moving bone')
doc = dict(skeleton=dict(hash='handoff-rig2d', spine='4.2.22', x=-W / 2, y=0, width=W, height=H, images='./images/', audio=''),
           bones=bones_json, slots=slots, skins=[dict(name='default', attachments=skin)], animations={})

report = {}
if FRAMES:
    tl = {k: dict(rotate=[], translate=[], scale=[], shear=[]) for k in order}; last = {k: 0.0 for k in order}
    for f in TS:
        t = fnum((f - F0) / fps); loc = locals_at(WORLD[f], order, parents)
        for k in order:
            s, c = setup[k], loc[k]
            rot = c['rotation'] - s['rotation']; rot += 360 * round((last[k] - rot) / 360); last[k] = rot
            tl[k]['rotate'].append(dict(time=t, value=fnum(rot)))
            tl[k]['translate'].append(dict(time=t, x=fnum(c['x'] - s['x']), y=fnum(c['y'] - s['y'])))
            tl[k]['scale'].append(dict(time=t, x=fnum(c['scaleX']), y=fnum(c['scaleY'])))
            tl[k]['shear'].append(dict(time=t, x=0, y=fnum(c['shearY'])))
    bones_anim = {}
    for k in order:
        d = {}
        for name, fields, neutral in (('rotate', ('value',), 0), ('translate', ('x', 'y'), 0), ('scale', ('x', 'y'), 1), ('shear', ('x', 'y'), 0)):
            if not all(all(abs(key[fl] - neutral) < 1e-3 for fl in fields) for key in tl[k][name]): d[name] = tl[k][name]
        if d: bones_anim[k] = d
    anim = dict(bones=bones_anim)
    if seq_anim: anim['attachments'] = dict(default=seq_anim)
    if fade_anim: anim['slots'] = fade_anim
    if ORDER:
        base = [x['name'] for x in slots]; keys = []; prev = base
        for f in TS:
            now = []
            for layer in ORDER[f]:
                if layer in slot_of: now += [n for n in [slot_of[layer], slot_of[layer] + '.fade'] + extra_slots.get(layer, []) if n in base]
            now += [n for n in base if n not in now]
            if now != prev:
                keys.append(dict(time=fnum((f - F0) / fps), offsets=[dict(slot=n, offset=now.index(n) - i) for i, n in enumerate(base) if now.index(n) != i])); prev = now
        if keys: anim['drawOrder'] = keys
    doc['animations']['HandOff'] = anim
    for layer, e in errs.items():
        if e: report[layer] = dict(mean_px=round(float(np.mean(e)), 2), p95_px=round(float(np.percentile(e, 95)), 2), max_px=round(float(np.max(e)), 2))
    for layer, r in report.items():
        b4 = errs_before.get(layer)
        if r['mean_px'] >= 0.05 or (b4 and np.mean(b4) >= 0.05): say('FIT', layer, r, 'before refit mean', round(float(np.mean(b4)), 2) if b4 else '-')

for limb in IK_LIMBS: say('IK', limb['name'], 'upper', limb['upper'], 'lower', limb['lower'], 'in IK on', sum(1 for _, on in limb['on'] if on), 'of', len(limb['on']), 'keys')
with open(os.path.join(OUT, NAME + '.json'), 'w') as fh: json.dump(doc, fh, separators=(',', ':'))
def unmoved_bones():
    """Bones the 3D rig never moves against their parent over the rendered frames. On the picture they can still drift,
    from perspective alone; the shared Simplify Bones step folds them and keeps that drift as mesh keys."""
    out = []
    for k in order:
        p = parents.get(k)
        rel = [np.linalg.inv(m[p]) @ m[k] for m in MATS3.values() if p is not None and k in m and p in m and m[k].shape == (4, 4) and m[p].shape == (4, 4)]
        if len(rel) < 2: continue
        turn = max(float(np.abs(r[:3, :3] - rel[0][:3, :3]).max()) for r in rel)
        move = max(float(np.abs(r[:3, 3] - rel[0][:3, 3]).max()) for r in rel) / max(float(np.linalg.norm(rel[0][:3, 3])), 1e-6)
        if max(turn, move) < 1e-4: out.append(k)
    return out
UNMOVED = unmoved_bones()
say('UNMOVED', len(UNMOVED), 'of', len(order), 'bones are never moved by the 3D rig against their parent:', ' '.join(UNMOVED))
with open(os.path.join(OUT, NAME + '.rig2d-extra.json'), 'w') as fh: json.dump(dict(extra, fit=report, log=log, unmoved=UNMOVED, ik=[dict(name=l['name'], upper=l['upper'], lower=l['lower'], on=l['on']) for l in IK_LIMBS]), fh, indent=1)
if UNPOSED: np.savez_compressed(os.path.join(OUT, 'unposed.npz'), **UNPOSED); say('UNPOSED keys', sorted({k.split('|')[1] for k in UNPOSED}))
say('WROTE', os.path.join(OUT, NAME + '.json'), 'bones', len(bones_json), 'slots', len(slots), 'frames', len(FRAMES))
