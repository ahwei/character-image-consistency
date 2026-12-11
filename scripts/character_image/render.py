import math
from PIL import Image, ImageDraw
from .body import CLAY, EDGE, FAR_CLAY, FAR_SUIT, SUIT, Sketch
from .camera import NEAR_CM, camera_basis, camera_targets, parse_light, resolve_camera
from .common import SIDES
from .describe import camera_description, foot_description, light_description
from .mesh import clip_depth, clip_screen, hull, raster_surfaces, surface_mesh
from .poses import POSE_ASPECTS
from .skeleton import add, ball_center, dot, foot_measurements, mul, pose_scene, vector_angle

def render_perspective(pose, s, camera, viewer=None, grid=False, light=None):
    parts, back, info = pose_scene(pose, s)
    collar = [p for p in parts if p['group'] == 'torso' and p['fill'] == SUIT][-1]['balls']
    collar = collar[len(collar)//2:]
    neck = ball_center(collar)
    connector = next(p for p in parts if p['group'] == 'torso' and p['fill'] == CLAY)
    connector['balls'] = [(add(neck, mul(add(p, mul(neck, -1)), .9)), 0) for p, _ in collar]+connector['balls'][-1:]
    target = camera_targets(parts, info)[camera['target']]
    right, up, forward = camera_basis(camera)
    eye = add(target, mul(forward, -camera['distance_cm']))
    def view(p):
        rel = add(p, mul(eye, -1))
        return dot(rel, right), dot(rel, up), dot(rel, forward)
    minimum = min(view(p)[2]-radius for part in parts for p, radius in part['balls'])
    required = max(40, (math.floor((camera['distance_cm']+NEAR_CM-minimum)*10)+1)/10)
    if minimum <= NEAR_CM:
        raise ValueError(f'Body crosses the {NEAR_CM} cm near clip; minimum workable distance_cm is {required:g} cm')
    focal = camera['lens_mm']
    def project(p): return (focal*p[0]/p[2], focal*p[1]/p[2])
    pelvis_depth = view(info['pelvis'])[2]
    far = {k for k, p in info['roots'].items() if view(p)[2] > pelvis_depth+2}
    colors = {('limb', False): CLAY, ('limb', True): FAR_CLAY, ('shorts', False): SUIT, ('shorts', True): FAR_SUIT}
    meshes, bounds = [], []
    for part in back+parts:
        if part['group'] == 'shadow': continue
        points, faces = surface_mesh(part['balls'])
        vertices, triangles = [], []
        for face in faces:
            clipped = clip_depth([view(points[i]) for i in face])
            start = len(vertices)
            vertices.extend((*project(p), 1/p[2]) for p in clipped)
            triangles.extend((start, start+i, start+i+1) for i in range(1, len(clipped)-1))
        if triangles:
            meshes.append((vertices, triangles, colors.get((part['fill'], part['chain'] in far), part['fill'])))
            if part['group'] != 'support': bounds.extend(vertices)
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
    def extent(part):
        points, _ = surface_mesh(part['balls'])
        projected = [screen(project(view(p))) for p in points]
        return max(max(p[i] for p in projected)-min(p[i] for p in projected) for i in (0, 1))
    head = next(p for p in parts if p['group'] == 'head')
    feet = [next(p for p in reversed(parts) if p['chain'] == side+'_leg') for side, _ in SIDES]
    foot = max(feet, key=lambda p: view(ball_center(p['balls']))[2])
    groups = {}
    for part in parts:
        if part['group'] not in ('torso', 'head', 'arm', 'leg'): continue
        groups.setdefault(part['chain'] or part['group'], []).append(view(ball_center(part['balls']))[2])
    mark = next(p for p in parts if p['group'] == 'face')['balls']
    face_dir = add(mark[0][0], mul(ball_center(mark[1:3]), -1))
    to_eye = add(eye, mul(ball_center(head['balls']), -1))
    face_angle = vector_angle(face_dir, to_eye)
    torso_up = add(neck, mul(info['pelvis'], -1))
    torso_to_eye = add(eye, mul(add(neck, info['pelvis']), -.5))
    measurements = {'feet': foot_measurements(info), 'head_to_far_foot_ratio': extent(head)/extent(foot),
        'far_foot_chain': foot['chain'], 'body_groups': {k: sum(v)/len(v) for k, v in groups.items()},
        'depth_only_magnification_ratio': view(ball_center(foot['balls']))[2]/view(ball_center(head['balls']))[2],
        'body_axis_angle_deg': vector_angle(torso_up, torso_to_eye),
        'face_elevation_deg': math.degrees(math.atan2(face_dir[1], math.hypot(face_dir[0], face_dir[2]))),
        'face_direction_camera': [dot(face_dir, axis) for axis in (right, up, forward)],
        'limb_screen_gaps': {label: (project(view(info['roots']['right_'+limb]))[0]-project(view(info['roots']['left_'+limb]))[0])/(max(xs)-min(xs))
            for limb, label in (('arm', 'shoulders'), ('leg', 'hips'))},
        'face_angle_deg': face_angle, 'face_visibility': 'visible' if face_angle < 70 else 'profile' if face_angle < 115 else 'hidden'}
    extra = {'projection': 'perspective', 'camera': camera, 'eye_world_cm': eye, 'target_world_cm': target,
        'face_visibility': measurements['face_visibility'],
        'viewer': viewer, 'near_clip_cm': NEAR_CM, 'minimum_body_depth_cm': minimum,
        'sensor_height_mm': 24, 'vertical_fov_deg': math.degrees(2*math.atan(12/focal)),
        'measurements': measurements, 'head_to_far_foot_ratio': measurements['head_to_far_foot_ratio'],
        'camera_text': camera_description(pose, camera, measurements, viewer),
        'foot_text': foot_description(pose, s, parts, measurements['feet'], camera),
        'scale_px_per_cm': scale*focal/camera['distance_cm'], 'figure_box_px': list(layer.getchannel('A').getbbox())}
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
    if grid:
        extra['grid_image'], extra['horizon_visible'] = floor_grid(layer, info, view, project, screen, (right, up, forward), focal*scale, (ox, oy))
    return canvas, {**info, **extra}

def floor_grid(layer, info, view, project, screen, basis, focal_scale, origin):
    w, h = layer.size
    sketch = Sketch(w, h)
    cx, cz = (round(info['pelvis'][i]/25)*25 for i in (0, 2))
    def line(a, b):
        a, b = view(a), view(b)
        if focal_scale:
            if max(a[2], b[2]) < NEAR_CM: return
            if min(a[2], b[2]) < NEAR_CM:
                t = (NEAR_CM-a[2])/(b[2]-a[2])
                cut = tuple(x+t*(y-x) for x, y in zip(a, b))
                if a[2] < NEAR_CM: a = cut
                else: b = cut
        clipped = clip_screen(screen(project(a)), screen(project(b)), w, h)
        if clipped: sketch.line(clipped, '#CBD6DF', 1.2)
    for offset in range(-150, 151, 25):
        line((cx+offset, 0, cz-150), (cx+offset, 0, cz+150))
        line((cx-150, 0, cz+offset), (cx+150, 0, cz+offset))
    horizon = False
    if focal_scale:
        right, up, forward = basis
        ox, oy = origin
        a, b = right[1], -up[1]
        c = forward[1]*focal_scale-right[1]*ox+up[1]*oy
        points = []
        if abs(b) > 1e-12: points.extend((x, -(a*x+c)/b) for x in (0, w-1))
        if abs(a) > 1e-12: points.extend((-(b*y+c)/a, y) for y in (0, h-1))
        points = [p for p in points if 0 <= p[0] < w and 0 <= p[1] < h]
        if len(points) >= 2: sketch.line(points[:2], '#A7B6C4', 2); horizon = True
    canvas = Image.new('RGB', (w, h), 'white')
    floor = sketch.finish()
    canvas.paste(floor, (0, 0), floor.getchannel('A'))
    canvas.paste(layer, (0, 0), layer.getchannel('A'))
    ImageDraw.Draw(canvas).text((18, 18), 'HUMAN PREVIEW ONLY / FLOOR GRID: 25 cm', fill=EDGE)
    return canvas, horizon

def render_pose(pose, s, camera=None, viewer=None, grid=False, light=None):
    camera = resolve_camera(pose, s, camera)
    light = parse_light(light)
    if 'distance_cm' in camera: return render_perspective(pose, s, camera, viewer, grid, light)
    if light is not None: raise ValueError('--light requires a perspective sketch (camera distance or --viewer)')
    pose = {**pose, 'camera': camera}
    parts, back, info = pose_scene(pose, s)
    t, f = math.radians(pose['camera']['yaw']), math.radians(pose['camera']['pitch'])
    view = (-math.sin(t)*math.cos(f), math.sin(f), math.cos(t)*math.cos(f))
    right = (math.cos(t), 0, math.sin(t))
    up = (math.sin(f)*math.sin(t), math.cos(f), -math.sin(f)*math.cos(t))
    if camera['roll']: right, up, _ = camera_basis(camera)
    pelvis_depth = dot(info['pelvis'], view)
    far = {k for k, p in info['roots'].items() if dot(p, view) < pelvis_depth-2}
    colors = {('limb', False): CLAY, ('limb', True): FAR_CLAY, ('shorts', False): SUIT, ('shorts', True): FAR_SUIT}
    items = []
    for layer, group in enumerate((back, parts)):
        for pt in group:
            pts = []
            for p, r in pt['balls']:
                x, z = dot(p, right), dot(p, up)
                pts += [(x+r*math.cos(2*math.pi*i/24), z+r*math.sin(2*math.pi*i/24)) for i in range(24)] if r > 0 else [(x, z)]
            depth = sum(dot(p, view) for p, _ in pt['balls'])/len(pt['balls']) - (2 if pt['group'] == 'torso' else 0)
            if pt['group'] in ('support', 'shadow'): depth = -1e9 if pt['group'] == 'shadow' else depth - 1e6
            fill = colors.get((pt['fill'], pt['chain'] in far), pt['fill'])
            items.append((layer, depth, hull(pts), fill, None if pt['group'] == 'shadow' else EDGE))
    xs = [x for it in items for x, _ in it[2]]; zs = [z for it in items for _, z in it[2]]
    w, h = POSE_ASPECTS[pose['aspect']]
    scale = min(w*.84/(max(xs)-min(xs)), h*.84/(max(zs)-min(zs)))
    ox = (w-(max(xs)-min(xs))*scale)/2 - min(xs)*scale
    oy = (h-(max(zs)-min(zs))*scale)/2 + max(zs)*scale
    sketch = Sketch(w, h)
    for _, _, pts, fill, outline in sorted(items, key=lambda it: (it[0], it[1])):
        if len(pts) >= 3: sketch.poly([(ox+x*scale, oy-z*scale) for x, z in pts], fill, outline)
    canvas = Image.new('RGB', (w, h), 'white')
    layer = sketch.finish()
    canvas.paste(layer, (0, 0), layer.getchannel('A'))
    box_px = list(layer.getchannel('A').getbbox())
    feet = foot_measurements(info)
    extra = {'projection': 'orthographic', 'scale_px_per_cm': scale, 'figure_box_px': box_px,
        'measurements': {'feet': feet}, 'foot_text': foot_description(pose, s, parts, feet, camera)}
    if grid:
        extra['grid_image'], extra['horizon_visible'] = floor_grid(layer, info,
            lambda p: (dot(p, right), dot(p, up), dot(p, view)), lambda p: p[:2],
            lambda p: (ox+p[0]*scale, oy-p[1]*scale), None, 0, (ox, oy))
    return canvas, {**info, **extra}
