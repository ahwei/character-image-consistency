# How the 3D pipeline works

English | [繁體中文](3d-pipeline.zh-TW.md)

Think of an artist's wooden mannequin: each body segment starts as a few balls, the joints turn to the preset angles, and a camera is placed in the room. The implementation is plain Python and Pillow, with no 3D engine. It builds a geometric pose reference; an image model later turns that reference into a mannequin card or a clothed character.

## Worked example: `stand-hand-hip`

For the 2026-12-11 test, the default body spec is 164 cm tall. `skeleton.pose_body` gives these lengths; the rounded values match the test brief:

| Segment | Exact length (cm) | Rounded (cm) |
|---|---:|---:|
| Thigh | 38.376 | 38.4 |
| Shank | 35.796 | 35.8 |
| Upper arm | 30.504 | 30.5 |
| Forearm | 23.944 | 23.9 |
| Hand | 17.712 | 17.7 |

The preset's right leg has `raise=12`, `dir=30`, `twist=0`, `knee=18`, `ankle=0`. After forward kinematics and grounding, the right heel is 2.944 cm above the floor and its toe touches the floor. The left heel and toe are both 0.929 cm above it, classified as flat by the 1.5 cm contact tolerance. The horizontal ankle separation is 24.096 cm, rounded to 24 cm in the text. The left foot is described as the weight-bearing foot because it is the only flat foot; this is a heuristic, not a balance simulation.

Grounding moves the lowest point of the entire body/prop geometry to the floor. It does not solve both feet onto the floor independently, which explains the left foot's 0.9 cm gap.

The pipeline is body spec → bone lengths → joint positions → segment surfaces → camera → projected pixels and measurements → prompt text and ordered image references.

## 1. Body spec to bone lengths

[`skeleton.py`](../scripts/character_image/skeleton.py), `pose_body(s)`, converts height fractions and head height into anatomical landmarks and fixed segment lengths. `body.validate_spec` supplies illustrative defaults before this runs. At 164 cm, the hip joint is 81.672 cm high in the nominal body: `crotch + 0.6 × (hip − crotch)`. The thigh ends at the knee landmark; the shank ends at an ankle landmark 7.5 cm above the nominal ground. Arms and hands use fixed fractions of total height.

Verbatim `pose_body`:

```python
def pose_body(s):
    h, hh = s['height_cm'], s['head_h_cm']
    crotch, hip = h*s['crotch_pct'], h*s['hip_pct']
    hj = crotch + .6*(hip-crotch)
    return dict(hj=hj, crotch=crotch, hip=hip, waist=h*s['waist_pct'], chest=h*.725, shoulder=h-hh*1.48,
        neck=h-hh*1.28, chin=h-hh, top=h, thigh=hj-h*s['knee_pct'], shank=h*s['knee_pct']-7.5,
        upper_arm=h*.186, forearm=h*.146, hand=h*.108)
```

These dimensions define the unposed model. Once a joint bends, its endpoint height changes while its bone length stays fixed.

## 2. Joint angles to 3D positions

[`skeleton.py`](../scripts/character_image/skeleton.py), `pose_scene(pose, s)`, uses forward kinematics from a pelvis origin. In the neutral frame, +x is the subject's left, +y is up and +z is forward; `common.SIDES` assigns left +1 and right -1. Coordinates and radii are in centimetres, and rotation inputs are degrees.

`rx`, `ry` and `rz` create rotation matrices; `mat` multiplies them in argument order and `vec` applies the result to a vector. The body frame is `mat(ry(yaw), rx(pitch), rz(roll))`. Spine flex, twist and side bend are split into two half rotations, carried through the hip-to-waist and waist-to-upper-body frames. The head gets its own yaw, pitch and roll after the upper-body rotation.

`swing(side, lift, direction, twist)` composes `mat(ry(side*direction), rx(-lift), ry(-side*direction), ry(side*twist))`. Thus `raise` controls limb lift, `dir` chooses the swing plane and `twist` rotates around the limb's initial axis. Each child frame inherits its parent's rotation. The knee flexes the shank after the thigh swing; the ankle rotates the foot after the shank. The arm follows shoulder → elbow → wrist → hand, using negative elbow/wrist x rotations instead of the leg's positive knee/ankle rotations.

Verbatim leg chain from `pose_scene`:

```python
        l, chain = j[f'{name}_leg'], f'{name}_leg'
        hip = vec(r0, (sgn*s['hip_w']*.245, 0, 0))
        rt = mat(r0, swing(sgn, l['raise'], l['dir'], l['twist']))
        knee = add(hip, vec(rt, (0, -d['thigh'], 0)))
        rs = mat(rt, rx(l['knee']))
        calf = add(knee, vec(rs, (0, -12, 0)))
        ankle = add(knee, vec(rs, (0, -d['shank'], 0)))
        ra = mat(rs, rx(l['ankle']))
        fr = s['ankle_d']*.32
        heel = add(ankle, vec(ra, (0, -(7.5-fr), -s['foot_length']*.2)))
        toe = add(ankle, vec(ra, (0, -(7.5-fr*.75), s['foot_length']*.78)))
        feet[name] = {'heel': (heel, fr), 'toe': (toe, fr*.75), 'ankle': ankle,
```

[`common.py`](../scripts/character_image/common.py), `POSE_RANGES`, is the validation source for joint and body parameters. `poses.validate_pose` applies the arm/leg ranges to both sides. Values omitted in these numeric groups resolve to zero via `common.pose_numbers`.

Verbatim ranges (degrees, except `airborne_cm`):

```python
LIMB = {'raise': (0, 180), 'dir': (-180, 180), 'twist': (-180, 180)}

POSE_RANGES = {
    'camera': {'yaw': (-180, 180), 'pitch': (-85, 85)},
    'body': {'yaw': (-180, 180), 'pitch': (-180, 180), 'roll': (-90, 90), 'airborne_cm': (0, 80)},
    'spine': {'flex': (-60, 110), 'twist': (-60, 60), 'side': (-45, 45)},
    'head': {'yaw': (-90, 90), 'pitch': (-60, 60), 'roll': (-40, 40)},
    'arm': {**LIMB, 'elbow': (0, 160), 'wrist': (-80, 80)},
    'leg': {**LIMB, 'knee': (0, 165), 'ankle': (-40, 80)},
}
```

## 3. Balls to surfaces, then floor and supports

`pose_scene` attaches radii to limb endpoints and intermediate points. The torso uses elliptical rings, the head uses a sampled ellipsoid, and the face direction is marked by a wedge. Most limb segments are capsules or tapered volumes defined by two or three balls. Each foot has a heel ball and a toe ball, plus an ankle ball in the rendered foot segment.

![Joint and ball geometry for stand-hand-hip](images/3d-joints.jpg)

For perspective rendering, [`mesh.py`](../scripts/character_image/mesh.py), `surface_mesh(balls)`, samples each nonzero-radius ball using `skeleton.ellipsoid`, keeps radius-zero points directly, and builds a 3D convex hull. It starts with a tetrahedron, removes faces visible from each new point and closes the boundary with new triangles. A planar set returns no triangular surface. Each nondegenerate segment has a closed convex surface; the assembled body is overlapping segments, not one watertight anatomical mesh. The separate `mesh.hull` helper is a 2D convex hull used by the orthographic path, which projects circles and fills their silhouettes.

Verbatim incremental hull construction from `surface_mesh`:

```python
    faces = [face(a, b, c), face(a, b, d), face(a, c, d), face(b, c, d)]
    for i, p in enumerate(points):
        visible = [f for f in faces if dot(cross(add(points[f[1]], mul(points[f[0]], -1)),
            add(points[f[2]], mul(points[f[0]], -1))), add(p, mul(points[f[0]], -1))) > 1e-7]
        if not visible: continue
        edges = set()
        for x, y, z in visible:
            for u, v in ((x, y), (y, z), (z, x)):
                if (v, u) in edges: edges.remove((v, u))
                else: edges.add((u, v))
        gone = set(visible)
        faces = [f for f in faces if f not in gone] + [face(u, v, i) for u, v in sorted(edges)]
    return points, faces
```

![Closed segment meshes built from the joint geometry](images/3d-mesh.jpg)

Grounding happens in `skeleton.pose_scene` before the camera render builds surfaces. It finds the minimum `center_y − radius` over the body and held props, then translates them so that minimum equals `body.airborne_cm`. The same shift is applied to foot measurements and limb roots.

Verbatim grounding:

```python
    lift = b['airborne_cm'] - min(p[1]-r for pt in parts for p, r in pt['balls'])
    shift = (0, lift, 0)
    for pt in parts: pt['balls'] = [(add(p, shift), r) for p, r in pt['balls']]
    for foot in feet.values():
        foot['ankle'] = add(foot['ankle'], shift)
        for end in ('heel', 'toe'):
            p, r = foot[end]
            foot[end] = (add(p, shift), r)
    roots = {k: add(v, shift) for k, v in roots.items()}
    pelvis = shift
```

Supports are added after this translation. A `seat` is a grey box whose top follows the lowest surface of parts marked `seat` (lower torso and upper thigh pieces). A `wall` is placed behind the torso/head relative to body yaw; a `mat` is a thin box sized from body extents. They are reference geometry, not collision or contact solvers. `describe.SUPPORT_TEXT` tells pose/fuse jobs to keep them grey and final jobs to turn them into scene objects while preserving contact.

## 4. Place the camera

[`camera.py`](../scripts/character_image/camera.py), `resolve_camera`, combines defaults, the pose's camera and explicit overrides. A `distance_cm` enables perspective; otherwise `render.render_pose` stays orthographic. CLI keys `distance` and `lens` map to `distance_cm` and `lens_mm`. Targets are the sampled head centre, chest ring centre or pelvis.

| Parameter | Meaning | Valid range / default |
|---|---|---|
| `yaw` | Orbit around the target | -180° to 180°; preset or 0° |
| `pitch` | Positive looks down | -85° to 85°; preset or 0° |
| `roll` | Rotate screen right/up axes | -45° to 45°; 0° |
| `distance_cm` | Eye-to-target distance | 40–2000 cm; absent by default |
| `lens_mm` | 35 mm equivalent focal length | 14–200 mm; 35 mm |
| `target` | Aim point | `head`, `chest`, `pelvis`; `chest` |

Viewer modes supply eye height and horizontal distance: standing 160/100 cm, sitting 115/100, kneeling 80/90, lying 20/75. `--eye-height`, `--viewer-distance` and `--viewer-yaw` override these values. Given target height `t`, eye height `h` and horizontal distance `d`, pitch is `atan2(h−t, d)` and eye-to-target distance is `hypot(d, h−t)`. The viewer lens defaults to 24 mm. Explicit yaw, pitch or distance in `--camera` conflicts with viewer mode; lens, roll and target are allowed.

Verbatim viewer resolution from `resolve_camera`:

```python
        height, horizontal, _ = VIEWERS[viewer]
        horizontal = horizontal if viewer_distance is None else viewer_distance
        height = height if eye_height is None else eye_height
        if not math.isfinite(horizontal) or horizontal <= 0: raise ValueError('--viewer-distance must be finite and positive')
        if not math.isfinite(height) or height < 0: raise ValueError('--eye-height must be finite and non-negative')
        parts, _, info = pose_scene(pose, spec)
        target = camera_targets(parts, info)[resolved['target']]
        delta = height-target[1]
        resolved.update(yaw=pose['camera']['yaw'] if viewer_yaw is None else viewer_yaw,
            pitch=math.degrees(math.atan2(delta, horizontal)), distance_cm=math.hypot(horizontal, delta),
            lens_mm=overrides.get('lens_mm', 24))
    return validate_camera(resolved)
```

`camera_basis` returns right, up and forward unit vectors. Roll mixes right and up but leaves forward unchanged. `render_perspective` places the eye at `target − forward × distance_cm`; dot products with those axes convert world points into camera coordinates, where positive z is in front of the camera.

Verbatim basis:

```python
def camera_basis(camera):
    yaw, pitch, roll = (math.radians(camera[k]) for k in ('yaw', 'pitch', 'roll'))
    right = (math.cos(yaw), 0, math.sin(yaw))
    up = (math.sin(pitch)*math.sin(yaw), math.cos(pitch), -math.sin(pitch)*math.cos(yaw))
    forward = (math.sin(yaw)*math.cos(pitch), -math.sin(pitch), -math.cos(yaw)*math.cos(pitch))
    return (add(mul(right, math.cos(roll)), mul(up, math.sin(roll))),
        add(mul(right, -math.sin(roll)), mul(up, math.cos(roll))), forward)
```

For this pose, the chest target is at y=119.780 cm. With yaw 15° and roll 0°, the three illustrated placements are:

| Camera | Pitch | Distance (cm) | Eye height above floor (cm) |
|---|---:|---:|---:|
| A | 8° | 230 | 151.790 ≈ 152 |
| B | 75° | 190 | 303.306 ≈ 303 |
| C | -50° | 150 | 4.873 ≈ 5 |

![Three camera placements aimed at the same chest target](images/3d-cameras.jpg)

## 5. Project and rasterize

[`render.py`](../scripts/character_image/render.py), `render_perspective`, projects camera coordinates with `x′ = f × x / z`, `y′ = f × y / z`. Metadata uses a 24 mm sensor height and vertical field of view `2 × atan(12/f)`. A 10 cm near plane (`camera.NEAR_CM`) prevents projection through the eye. A single sketch refuses body geometry whose conservative minimum depth is at or below 10 cm and reports a workable distance; `sketches.make_pose_views` instead moves back in 10 cm steps. `mesh.clip_depth` clips mesh triangles, including supports, against that plane.

A limb chain is shaded darker when its root is more than 2 cm farther away than the pelvis. This is a depth cue using `FAR_CLAY`/`FAR_SUIT`, not lighting simulation.

Verbatim near-plane check, projection and far-side selection:

```python
    minimum = min(view(p)[2]-radius for part in parts for p, radius in part['balls'])
    required = max(40, (math.floor((camera['distance_cm']+NEAR_CM-minimum)*10)+1)/10)
    if minimum <= NEAR_CM:
        raise ValueError(f'Body crosses the {NEAR_CM} cm near clip; minimum workable distance_cm is {required:g} cm')
    focal = camera['lens_mm']
    def project(p): return (focal*p[0]/p[2], focal*p[1]/p[2])
    pelvis_depth = view(info['pelvis'])[2]
    far = {k for k, p in info['roots'].items() if view(p)[2] > pelvis_depth+2}
    colors = {('limb', False): CLAY, ('limb', True): FAR_CLAY, ('shorts', False): SUIT, ('shorts', True): FAR_SUIT}
```

The projected body bounds are fit into 84% of the canvas width/height. Supports do not determine this fit. This automatic fit cancels a lens-only size change, so distance, rather than lens alone, controls the final fitted silhouette's foreshortening. Screen y is inverted for Pillow. Vertices carry reciprocal depth `1/z` into the rasterizer.

Verbatim canvas fit and 2× supersampling:

```python
    xs, ys = [p[0] for p in bounds], [p[1] for p in bounds]
    w, h = POSE_ASPECTS[pose['aspect']]
    scale = min(w*.84/(max(xs)-min(xs)), h*.84/(max(ys)-min(ys)))
    ox = (w-(max(xs)-min(xs))*scale)/2-min(xs)*scale
    oy = (h-(max(ys)-min(ys))*scale)/2+max(ys)*scale
    def screen(p): return ox+p[0]*scale, oy-p[1]*scale
    surfaces = [([(*(v*2 for v in screen(p)), p[2]) for p in points], faces, fill) for points, faces, fill in meshes]
    layer = raster_surfaces(surfaces, w*2, h*2).resize((w, h), Image.Resampling.LANCZOS)
    canvas = Image.new('RGB', (w, h), 'white')
    canvas.paste(layer, (0, 0), layer.getchannel('A'))
```

[`mesh.py`](../scripts/character_image/mesh.py), `raster_surfaces`, scans triangles by pixel centres, interpolates reciprocal depth across each scanline and keeps the larger value (the closer surface) in its z-buffer. A small tolerance keeps coincident surfaces stable. Surface labels supply flat colours and edge outlines. Rasterization runs at twice the output width and height, then Pillow's Lanczos resize smooths the result.

Verbatim depth comparison:

```python
                if len(ends) != 2: continue
                (left, z0), (right, z1) = sorted(ends)
                if right-left < 1e-9: continue
                start, stop = max(0, math.ceil(left-.5)), min(width, math.ceil(right-.5))
                dz = (z1-z0)/(right-left)
                z = z0+(start+.5-left)*dz
                for index in range(y*width+start, y*width+stop):
                    if z > depths[index]*(1+1e-5)+1e-10: depths[index], labels[index] = z, label
                    z += dz
```

![Perspective sketch with nearer and farther limbs shaded differently](images/3d-shaded.jpg)

## 6. Turn measurements into text

`render.render_perspective` measures geometry; [`describe.py`](../scripts/character_image/describe.py), `camera_description`, `foot_description` and `pose_description`, translate it into Traditional Chinese prompt clauses. The wording tells the image model how to interpret foreshortening without changing the underlying pose.

| Measurement | Rule and resulting clause |
|---|---|
| Face direction vs head-to-eye vector | `<70°`: `visible`; `70° ≤ angle <115°`: `profile`; `≥115°`: `hidden`. Hidden/profile rules stop the final prompt from demanding a front-facing, clearly visible face. |
| Pelvis-to-neck axis vs torso-to-eye vector | `≤40°`: strong overhead foreshortening without bending forward; `>140°`: feet near/head far without leaning back. Exactly 140° does not enter the second branch. |
| World face elevation | For a non-hidden face at least 30° away from the camera, `atan2(face_y, hypot(face_x, face_z))` gives tilt relative to the world floor. Absolute elevation `<12°` means level; otherwise state up/down degrees. |
| Screen gaze direction | Only left/right words are added when the normalized camera-horizontal component is beyond ±0.35. Camera roll is included. Screen up/down or diagonal words are not used for head tilt; gaze follows the head, not the camera. |
| Shoulder and hip root projections | Right-minus-left x separation divided by projected figure width. Both gaps `≥0.04` place the subject's right limbs on screen right; both `≤−0.04` put them on screen left. Disagreement or overlap omits the clause. |

Verbatim world tilt and left/right clauses from `camera_description`:

```python
    if face != 'hidden' and measurements.get('face_angle_deg', 0) >= 30:
        elevation = measurements['face_elevation_deg']
        tilt = '頭部保持水平、平視前方，不抬頭也不低頭' if abs(elevation) < 12 else f'頭部{"抬起" if elevation >= 12 else "低下"}約 {max(1, round(abs(elevation)))}°'
        direction = measurements['face_direction_camera']
        horizontal = math.sqrt(dot(direction, direction))*math.cos(math.radians(elevation))
        x = round(direction[0]/horizontal, 12) if horizontal > 1e-9 else 0
        side_text = '，臉偏向畫面右側' if x > .35 else '，臉偏向畫面左側' if x < -.35 else ''
        text += f'；{tilt}{side_text}，視線跟隨頭部方向，不看鏡頭'
    gaps = list(measurements.get('limb_screen_gaps', {}).values())
    limb_side = '右' if len(gaps) == 2 and min(gaps) >= .04 else '左' if len(gaps) == 2 and max(gaps) <= -.04 else ''
    if limb_side:
        text += f'；畫面左右：她的右手、右腳在畫面{limb_side}側，左手、左腳在畫面{"左" if limb_side == "右" else "右"}側，描述中的左右都是指她自己的左右'
```

`skeleton.foot_measurements` measures heel/toe sphere bottoms above ground, clamped at zero. With tolerance 1.5 cm: both endpoints at or below it are `flat`; heel only is `heel`; toe only is `toe`; neither is `off`. Stance is horizontal ankle distance. Exactly one flat foot selects the weight-bearing label.

Verbatim foot measurements:

```python
def foot_measurements(info):
    feet, forward = {}, info['pelvis_forward']
    for side, sign in SIDES:
        foot = info['foot_geometry'][side]
        heel, toe = (max(0, foot[end][0][1]-foot[end][1]) for end in ('heel', 'toe'))
        direction = add(foot['toe'][0], mul(foot['heel'][0], -1))
        angle = math.degrees(math.atan2(forward[2]*direction[0]-forward[0]*direction[2],
            forward[0]*direction[0]+forward[2]*direction[2])) if math.hypot(*forward[::2])*math.hypot(*direction[::2]) > 1e-8 else 0
        feet[side] = {'state': ('flat' if toe <= 1.5 else 'heel') if heel <= 1.5 else ('toe' if toe <= 1.5 else 'off'),
            'heel_cm': heel, 'toe_cm': toe, 'toe_out_deg': sign*angle, 'sole_down': -foot['sole_normal'][1]}
    ankles = [info['foot_geometry'][side]['ankle'] for side, _ in SIDES]
    feet['stance_cm'] = math.hypot(ankles[0][0]-ankles[1][0], ankles[0][2]-ankles[1][2])
    flat = [side for side, _ in SIDES if feet[side]['state'] == 'flat']
    feet['weight'] = flat[0] if len(flat) == 1 else None
```

`describe.foot_description` suppresses the entire sentence when a non-foot body part is at or below 3 cm and `airborne_cm` is zero, covering kneeling, floor sitting, lying and hand-supported poses. Props/supports are excluded from that test. A contacting foot whose downward sole component is below 0.5 omits its individual clause (side/top contact). Toe-in/out is stated only for contacting feet with absolute angle at least 20°. Both airborne feet get a minimum clearance description. A perspective pitch with absolute value at least 30° adds a reminder to trust the contact and spacing text over apparent projection. These are geometry heuristics; they do not calculate pressure or physical balance.

`camera.camera_differs` detects viewer mode, wrapped yaw differences above 30° or pitch differences above 20°. The main pose hint then uses `pose_description(..., filter_camera=True)`: split the preset description at Chinese commas/semicolons/full stops and omit clauses containing `鏡頭`. The appended pose truth always uses this filtered description, so the old preset camera cannot override the new view.

## 7. Keep light and shadows in world space

A rooftop lamp stays put while the camera walks around it. For the 2026-12-11 twelve-view `stand-hand-hip` example, use `--light yaw=60,elevation=10` in every view: yaw 60 sees front light, yaw 15 sees it behind the camera on the left with a shadow extending away and screen right, and yaw −120 looks toward it. One scene has one sun.

`camera.parse_light` requires both yaw (−180–180°) and elevation (1–90°), with the same key/value and numeric validation style as `parse_camera`. Yaw locates the light on the same side as a camera at that yaw; it does not rotate with the current camera. Only perspective sketches and `pose-views` accept it. No light means no additional metadata or prompt changes.

In `render.render_perspective`, the world direction toward the light is expressed in camera right/up/forward axes. A positive forward component is projected as a point at infinity through the figure's own `project` and `screen` transforms. `in_frame` checks the actual fitted canvas, which the final image retains. The shadow starts at the floor below the pelvis and steps 40 cm opposite the horizontal light direction, shortening to the near plane if necessary. Its projected vector determines screen left/right; its dot product with the normalized horizontal camera look direction determines toward/away. Shadow length divided by standing height is `1/tan(elevation)`.

Verbatim measurement and metadata assembly from `render_perspective`:

```python
    if light is not None:
        yaw, elevation = math.radians(light['yaw']), math.radians(light['elevation'])
        direction = (-math.sin(yaw)*math.cos(elevation), math.sin(elevation), math.cos(yaw)*math.cos(elevation))
        light_camera = [dot(direction, axis) for axis in (right, up, forward)]
        position = screen(project(light_camera)) if light_camera[2] > 0 else None
        shadow = (math.sin(yaw), 0, -math.cos(yaw))
        start = view((info['pelvis'][0], 0, info['pelvis'][2]))
        step = [dot(shadow, axis) for axis in (right, up, forward)]
        distance = min(40, max(0, (start[2]-NEAR_CM)/-step[2])) if step[2] < 0 else 40
        end = add(start, mul(step, distance))
        a, b = screen(project(start)), screen(project(end))
        horizontal = (forward[0], 0, forward[2])
        measurements['light'] = {'relative_yaw_deg': (light['yaw']-camera['yaw']+180)%360-180,
            'light_camera': light_camera, 'in_frame': position is not None and 0 <= position[0] < w and 0 <= position[1] < h,
            'screen_px': position, 'shadow': {'screen_vector_px': [b[0]-a[0], b[1]-a[1]],
                'away_from_camera': dot(shadow, horizontal)/math.hypot(horizontal[0], horizontal[2]),
                'length_ratio': 1/math.tan(elevation)}}
        extra.update(light=light, light_text=light_description(light, measurements['light'], w))
```

`describe.light_description` classifies absolute relative yaw at 30°, 75°, 105° and 150° into front, front-side, side, back-side and back light. Camera right/forward determine source placement; a quarter of horizontal length separates axial from diagonal/side placement and suppresses weak lit-side claims. Canvas thirds locate an in-frame source. Shadow depth and normalized screen-horizontal components use a 0.38 threshold; no screen up/down words are emitted. Length rounds to the nearest 0.5 height (minimum 0.5), becomes very long above four heights, and becomes very short at elevation ≥60°. Contact shadows and the studio-shadow override always close the sentence.

Verbatim wording function from `describe.py`:

```python
def light_description(light, measurements, width):
    angle = abs(measurements['relative_yaw_deg'])
    kind = '順光' if angle <= 30 else '側順光' if angle <= 75 else '側光' if angle <= 105 else '側逆光' if angle <= 150 else '逆光'
    right, _, forward = measurements['light_camera']
    horizontal = math.hypot(right, forward)
    side = '左' if right < 0 else '右'
    where = (side if abs(right) >= horizontal*.25 else '正')+('前方' if forward > 0 else '後方')
    if abs(forward) < horizontal*.25: where = side+'側'
    clauses = [f'主光源（例如太陽）高度約 {light["elevation"]:g}°，在相機{where}，屬於{kind}']
    if measurements['in_frame']:
        x = measurements['screen_px'][0]
        position = '左側' if x < width/3 else '右側' if x >= width*2/3 else '中間'
        clauses.append(f'光源出現在畫面{position}的遠處，人物背光，輪廓有邊緣光')
    else: clauses.append('光源不在畫面內，不要把太陽或光源畫進畫面')
    if kind == '順光': clauses.append('人物正面受光')
    elif kind == '逆光': clauses.append('人物大部分在背光陰影中')
    elif abs(right) >= horizontal*.25: clauses.append(f'人物朝畫面{side}側的一面受光，另一側較暗')
    shadow = measurements['shadow']
    depth = '往遠離鏡頭的方向' if shadow['away_from_camera'] > .38 else '朝鏡頭方向' if shadow['away_from_camera'] < -.38 else ''
    dx, dy = shadow['screen_vector_px']
    screen_side = '畫面'+('右側' if dx > 0 else '左側') if abs(dx) > math.hypot(dx, dy)*.38 else ''
    direction = depth+('、偏'+screen_side if depth and screen_side else '往'+screen_side if screen_side else '')
    if direction: clauses.append('影子從腳下'+direction+'延伸'+('，大半被人物擋住' if kind == '順光' else ''))
    ratio = shadow['length_ratio']
    clauses.append('影子很短，集中在腳下' if light['elevation'] >= 60 else
        ('影子很長，' if ratio > 4 else '')+f'長度約身高的 {max(.5, math.floor(ratio*2+.5)/2):g} 倍')
    clauses.extend(('腳與地面接觸處要有接觸陰影', '圖 1 白模的地面陰影只是攝影棚示意，光線與影子方向以這段描述為準'))
    return '光線：'+'；'.join(clauses)+'。'
```

Only final preparation with `--camera-sketch` appends this text after `camera_text` and saves `light`/`light_text` in `job.camera`. Pose and fuse keep the white studio; the sketch pixels remain unchanged even when lighting metadata is supplied.

## 8. What the image model receives

[`sketches.py`](../scripts/character_image/sketches.py), `make_pose_sketch`, writes a clean PNG, JSON metadata and, for perspective, a same-side pose reference. `make_pose_reference` uses the same pose/body and target yaw, the preset's default pitch, zero roll and orthographic projection. The “level” reference therefore does not force pitch to zero. The optional grid PNG is for human inspection only.

Verbatim sketch and reference creation:

```python
    camera = resolve_camera(pose, s, camera, viewer, viewer_distance, viewer_yaw, eye_height)
    reference_path = out.with_name(out.stem+'-pose-ref.png') if 'distance_cm' in camera and not pose_reference else None
    outputs = [out, meta]+([grid_path] if grid else [])+([reference_path] if reference_path else [])
    if any(p.exists() or p.is_symlink() for p in outputs): raise FileExistsError(f'Output or metadata exists: {out}')
    image, info = render_pose(pose, s, camera, viewer, grid, light)
    out.parent.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        with out.open('xb') as f:
            created.append(out)
            image.save(f, format='PNG')
        extra = {k: v for k, v in info.items() if k not in ('grid_image', 'pelvis', 'roots', 'foot_geometry', 'pelvis_forward', 'ground_cm', 'seat_height_cm', 'scale_px_per_cm', 'figure_box_px')}
        if reference_path:
            pose_reference = make_pose_reference(pose, s, reference_path, camera['yaw'])
```

[`jobs.py`](../scripts/character_image/jobs.py), `prepare`, checks preset identity and sketch SHA-256, then verifies the pose reference PNG and hash before appending it. The reference roles are:

| Stage | Ordered images |
|---|---|
| `pose` | 1: clean perspective sketch; 2: same-side orthographic pose reference |
| `fuse` | 1: generated pose card; 2: body card; 3: pose reference |
| `final` | 1: fused card (or a pose card already matching the body); 2: clothing card; 3: face card; 4: pose reference |

For fuse/final, pass the original sketch through `--camera-sketch` and use the same `--pose-preset`. It supplies metadata; it is not added as another image. Image 1 controls camera and perspective in each stage. The reference only checks pose, balance, head angle and limb identity.

Verbatim prompt assembly after the perspective branch has been selected:

```python
        if 'pose_reference' in sketch:
            reference=sketch['pose_reference']
            if not isinstance(reference,dict) or not {'path','sha256'}<=reference.keys():
                raise ValueError('Invalid pose_reference; redraw it with pose-sketch')
            image=inspect_image(reference['path'])
            if image['format']!='PNG': raise ValueError('Pose reference must be a PNG')
            if image['sha256']!=reference['sha256']: raise ValueError('Pose reference changed since it was drawn; redraw it with pose-sketch')
            images.append({'index':len(images)+1,'role':'pose_reference_view',**image})
            prompt += f'\n圖 {len(images)} 是同一姿勢、同一方向但不加透視的平視參考圖，只用來核對姿勢、重心、頭部角度與左右手腳的位置，不決定機位、服裝或臉部；機位與透視以圖 1 為準。'
            prompt += '\n姿勢真值：'+pose_description(pose,True)
            if sketch.get('foot_text'): prompt += '\n'+sketch['foot_text']
        prompt += '\n'+sketch['camera_text']
        if stage=='final' and sketch.get('light_text'): prompt += '\n'+sketch['light_text']
```

The appended order is reference instructions → filtered pose truth → foot text (when present) → camera text → light text (final only, when present). Legacy perspective metadata without a pose reference does not get the pose-truth/foot block. The job records the resolved camera, source sketch, text and appended reference; `render` sends ordered images with the prepared prompt and aspect ratio. The sketch provides no face or clothing identity: those come from the separate cards in the final stage.

## Same pose, only the camera moves

The scene geometry and joint angles stay fixed while yaw or pitch changes. This makes it possible to distinguish a camera change from a new pose. Generated mannequin cards and finals can still drift from that fixed geometry.

![The same pose seen by orbiting the camera](images/3d-orbit.jpg)

## Several people in one scene

`group.render_group` builds every person with `pose_scene`, turns each body around its pelvis with `ry(turn)` and moves it to `(x, y, z)`, where `y` is the height of a step. One camera aims at the average of the chosen targets, and all surfaces go through the same depth buffer, so people cover each other correctly. `--shot medium` and `--shot close` fit the frame to the points above each person's mid-thigh or chest; the rest runs off the bottom edge. `group.face_direction` turns each measured head direction into a sentence, because models tend to turn a three-quarter head into a profile. The sketch is refused when a head is covered: `head_visibility` samples each head and checks for that person's own colour. Above 255 parts, `merge_meshes` joins the parts of one limb, because the rasterizer has 255 labels.

## Lessons from live tests

| Observed problem | Fix or mitigation in this pipeline |
|---|---|
| Models flatten pitch beyond about 60° | Carry camera text and the original sketch metadata through each stage, compare with the sketch, and prefer absolute pitch at or below about 60° for dependable results. Text does not guarantee a steep view. |
| Screen up/down gaze words made the model tilt the head | Use world-frame face elevation for tilt, with only left/right screen direction and a clause that gaze follows the head. |
| A front-view reference mirrored left and right in back views | Generate a same-side orthographic reference for each distinct yaw and add the measured left/right limb clause when roots separate reliably. |
| Feet became hidden or huge in steep views | Add geometry-derived foot contact, heel lift and ankle spacing text, plus the reminder for absolute pitch ≥30°. |
| Each view placed its own sun behind the subject | Fix one light in world space and derive source visibility, lit side and shadow direction per camera; append the light text only for final. |

The [12-view example](../README.md#example-one-pose-from-12-viewpoints) records the remaining drift: requested pitch 75° looks about 55° in the final, that mannequin bows slightly, and the -50° mannequin raises its head a little. The raised heel also becomes hard to see under block-heeled boots. These are visual observations, not measured camera recovery or a guarantee that the fixes eliminate drift.

## Limits

There are no fingers, hair, clothes or muscles in the geometric model. The rendered suit colours are labels, not cloth simulation. The foot's heel/toe shape is only two balls with an ankle connector, so footwear and toe details must come from prompts and cards. There are no collision checks, inverse-kinematics contact constraints or balance simulation. Presets are hand-tuned; all parameter ranges are illustrative validation bounds rather than anatomical guarantees.

## How to change it

- **Add a joint parameter:** define its range in `common.POSE_RANGES`; apply it in `skeleton.pose_scene` and any required frame composition; update affected `references/poses/*.json`. `poses.validate_pose` already reads the arm/leg groups for both sides. Check omitted defaults and invalid values in `PosePresetTests.test_invalid_presets`, then render every preset and review contact/side behaviour.
- **Add a camera preset:** add a named view to `camera.POSE_VIEWS`, or set the optional camera fields in a pose JSON. `sketches.make_pose_views` interprets named-view yaw relative to preset yaw and contains the floor-level adaptation/near-plane retreat. Update `PerspectiveCameraTests.test_pose_views_files_sheet_and_no_overwrite`, `test_pose_views_steps_out_for_near_clip` and `test_cli_camera_viewer_prepare_and_views`; update documentation that promises four views if that count changes.
- **Add a text clause:** calculate any new measurement in `render.render_perspective` or `skeleton.foot_measurements`, format it in `describe.py`, and check `jobs.prepare` if the clause needs a new place in the prompt. Update the relevant `FootPositionTests` or `PerspectiveCameraTests` threshold tests, `test_foot_metadata_and_prepare_order_for_both_projections`, and `test_prepare_fuse_final_camera_sketch` when prompt order or propagation changes.

These test classes are in [`tests/test_character_assets.py`](../tests/test_character_assets.py); fixed light is covered by `FixedLightTests` in [`tests/test_light.py`](../tests/test_light.py). Run the offline suite from the repository root:

```bash
.venv/bin/python -m unittest discover -s tests -q
```
