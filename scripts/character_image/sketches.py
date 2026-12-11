import math
from itertools import groupby
from pathlib import Path
from string import ascii_lowercase, digits
from textwrap import wrap
from PIL import Image, ImageDraw, ImageFont
from .body import EDGE, SUIT, validate_spec
from .camera import NEAR_CM, POSE_VIEWS, camera_basis, camera_targets, parse_light, resolve_camera, validate_camera
from .common import load_json, sha, write_json
from .poses import POSE_ASPECTS, get_pose, select_poses
from .render import render_pose
from .skeleton import add, dot, mul, pose_scene

def make_pose_reference(pose, spec, path, yaw=None):
    camera = {'yaw': pose['camera']['yaw'] if yaw is None else yaw, 'pitch': pose['camera']['pitch']}
    image, _ = render_pose({**pose, 'camera': camera}, spec)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with path.open('xb') as f:
            created = True
            image.save(f, format='PNG')
        return {'path': str(path.resolve()), 'sha256': sha(path)}
    except Exception:
        if created: path.unlink(missing_ok=True)
        raise

def make_pose_sketch(preset, out, spec=None, camera=None, viewer=None, viewer_distance=None, viewer_yaw=None, eye_height=None, grid=False, view_info=None, pose_reference=None, light=None):
    pose, s, out = get_pose(preset), validate_spec(spec or {}), Path(out)
    if out.suffix.lower() != '.png': raise ValueError('Pose sketch output must be .png')
    meta = out.with_suffix('.json')
    grid_path = out.with_name(out.stem+'-grid.png')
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
            created.append(reference_path)
        if pose_reference and 'distance_cm' in camera: extra['pose_reference'] = pose_reference
        if grid:
            with grid_path.open('xb') as f:
                created.append(grid_path)
                info['grid_image'].save(f, format='PNG')
            extra['grid_preview'] = {'path': str(grid_path.resolve()), 'sha256': sha(grid_path), 'spacing_cm': 25, 'human_only': True}
        if view_info: extra.update(view_info)
        write_json(meta, {'type': 'pose_sketch', 'preset': pose['id'], 'label': pose['label'],
            'category': pose['category'], 'aspect_ratio': pose['aspect'], 'canvas_px': list(image.size),
            'camera': camera if camera != resolve_camera(pose, s) else pose['camera'], 'body': pose['body'], 'joints': pose['joints'], 'support': pose['support'],
            'props': pose['props'], 'description': pose['description'],
            'scale_px_per_cm': round(info['scale_px_per_cm'], 4), 'figure_box_px': info['figure_box_px'],
            'seat_height_cm': None if info['seat_height_cm'] is None else round(info['seat_height_cm'], 2),
            'spec': s, 'sha256': sha(out), **extra})
    except Exception:
        for path in created: path.unlink(missing_ok=True)
        raise
    return out

def make_pose_views(preset, out_dir, spec=None, views=None, light=None):
    pose, s, out_dir = get_pose(preset), validate_spec(spec or {}), Path(out_dir)
    light = parse_light(light)
    views = list(POSE_VIEWS) if views is None else list(views)
    if not views or len(set(views)) != len(views): raise ValueError('Select distinct non-empty views')
    if any(v not in POSE_VIEWS for v in views): raise ValueError(f'Unknown view; choose from {", ".join(POSE_VIEWS)}')
    sheet = out_dir/f'{preset}-views.png'
    paths = [out_dir/f'{preset}-{v}.png' for v in views]
    parts, _, info = pose_scene(pose, s)
    cameras = {}
    for name in views:
        yaw, pitch, roll, distance, target = POSE_VIEWS[name]
        requested = distance
        if name == 'floor-level' and pose['category'] != 'prone':
            yaw = 0 if pose['category'] == 'lying' else -15
            target_height = camera_targets(parts, info)[target][1]
            pitch = math.degrees(math.atan2(20-target_height, 140))
            distance = math.hypot(140, target_height-20)
            requested = distance
        camera = resolve_camera(pose, s, {'yaw': (pose['camera']['yaw']+yaw+180)%360-180,
            'pitch': pitch, 'roll': roll, 'distance_cm': distance, 'lens_mm': 24, 'target': target})
        target_point = camera_targets(parts, info)[target]
        forward = camera_basis(camera)[2]
        while min(distance+dot(add(p, mul(target_point, -1)), forward)-r for pt in parts for p, r in pt['balls']) <= NEAR_CM:
            distance += 10
        camera['distance_cm'] = distance
        cameras[name] = (validate_camera(camera), requested)
    reference_paths = {camera['yaw']: out_dir/f'{preset}-pose-ref-yaw{str(round(camera["yaw"])).replace("-", "m")}.png'
        for camera, _ in cameras.values()}
    if len(set(reference_paths.values())) != len(reference_paths): raise ValueError('Distinct camera yaws round to the same reference filename')
    outputs = [sheet, *reference_paths.values(), *paths, *(p.with_suffix('.json') for p in paths)]
    if any(p.exists() or p.is_symlink() for p in outputs): raise FileExistsError(f'Output or metadata exists in {out_dir}')
    created, references = [], {}
    try:
        for yaw, path in reference_paths.items():
            references[yaw] = make_pose_reference(pose, s, path, yaw)
            created.append(path)
        for name, path in zip(views, paths):
            camera, requested = cameras[name]
            make_pose_sketch(preset, path, s, camera=camera, pose_reference=references[camera['yaw']],
                view_info={'view': name, 'requested_distance_cm': requested, 'distance_adjustment_cm': camera['distance_cm']-requested}, light=light)
            created.extend((path, path.with_suffix('.json')))
        tile_w = 480
        tile_h = round((tile_w-24)*POSE_ASPECTS[pose['aspect']][1]/POSE_ASPECTS[pose['aspect']][0])+76
        canvas = Image.new('RGB', (tile_w*min(2, len(views)), tile_h*math.ceil(len(views)/2)), '#F1F3F5')
        draw = ImageDraw.Draw(canvas)
        try: fonts = [ImageFont.load_default(size=n) for n in (15, 14)]
        except TypeError: fonts = [ImageFont.load_default()]*2
        for i, (name, path) in enumerate(zip(views, paths)):
            x, y = (i%2)*tile_w, (i//2)*tile_h
            with Image.open(path) as image:
                image.thumbnail((tile_w-24, tile_h-76))
                canvas.paste(image, (x+(tile_w-image.width)//2, y+12))
            metadata = load_json(path.with_suffix('.json'))
            c = metadata['camera']
            draw.text((x+12, y+tile_h-56), f'{preset} / {name}', fill=EDGE, font=fonts[0])
            draw.text((x+12, y+tile_h-32), f'yaw {c["yaw"]:g} / pitch {c["pitch"]:.1f} / {c["distance_cm"]:.1f} cm / 24mm', fill=EDGE, font=fonts[1])
        with sheet.open('xb') as f:
            created.append(sheet)
            canvas.save(f, format='PNG')
    except Exception:
        for path in created: path.unlink(missing_ok=True)
        raise
    return sheet

def make_pose_sheet(out, categories=None, presets=None, spec=None):
    out = Path(out)
    formats = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG'}
    suffix = out.suffix.lower()
    if suffix not in formats:
        raise ValueError('Pose sheet output must be .png, .jpg, or .jpeg')
    if out.exists():
        raise FileExistsError(f'Output exists: {out}')
    poses = select_poses(categories, presets)
    if not poses:
        raise ValueError('No pose presets match the selection')
    s = validate_spec({} if spec is None else spec)
    padding, image_height, heading_height, max_width = 12, 400, 28, 2400
    font = ImageFont.load_default()
    glyph_width = max(font.getlength(char) for char in ascii_lowercase + digits + '-')
    y, sheet_width = padding, 0
    headings, tiles = [], []
    for category, group in groupby(poses, key=lambda pose: pose['category']):
        headings.append((category, y))
        y += heading_height + padding
        x, caption_height = padding, 0
        for pose in group:
            w, h = POSE_ASPECTS[pose['aspect']]
            width = round(w * image_height / h)
            if x + width + padding > max_width:
                y += image_height + caption_height + padding
                x, caption_height = padding, 0
            lines = wrap(pose['id'], width=int((width - 2 * padding) // glyph_width))
            caption_height = max(caption_height, 2 * padding + 16 * len(lines))
            tiles.append((pose, x, y, width, lines))
            x += width + padding
            sheet_width = max(sheet_width, x)
        y += image_height + caption_height + padding

    canvas = Image.new('RGB', (sheet_width, y), '#f1f3f5')
    draw = ImageDraw.Draw(canvas)
    for category, y in headings:
        draw.rectangle((padding, y, sheet_width - padding - 1, y + heading_height - 1), fill=SUIT)
        draw.text((2 * padding, y + 7), category, fill='white', font=font)
    for pose, x, y, width, lines in tiles:
        image, _ = render_pose(pose, s)
        canvas.paste(image.resize((width, image_height), Image.Resampling.LANCZOS), (x, y))
        for i, line in enumerate(lines):
            draw.text((x + padding, y + image_height + padding + 16 * i), line, fill=SUIT, font=font)

    out.parent.mkdir(parents=True, exist_ok=True)
    file = out.open('xb')
    try:
        with file:
            canvas.save(file, format=formats[suffix])
    except Exception:
        out.unlink()
        raise
    return out
