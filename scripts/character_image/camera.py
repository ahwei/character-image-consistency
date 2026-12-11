import math
from .common import POSE_RANGES, pose_numbers
from .skeleton import add, ball_center, mul, pose_scene

CAMERA_RANGES = {**POSE_RANGES['camera'], 'roll': (-45, 45), 'distance_cm': (40, 2000), 'lens_mm': (14, 200)}

CAMERA_KEYS = {'yaw': 'yaw', 'pitch': 'pitch', 'roll': 'roll', 'distance': 'distance_cm', 'lens': 'lens_mm', 'target': 'target'}

VIEWERS = {'standing': (160, 100, '站立'), 'sitting': (115, 100, '坐著'), 'kneeling': (80, 90, '跪著'), 'lying': (20, 75, '趴在地上')}

POSE_VIEWS = {'three-quarter-high': (0, 28, -8, 110, 'chest'),
    'standing-down': (-25, 60, 0, 140, 'chest'), 'floor-level': (-35, -15, 0, 75, 'head'),
    'side-level': (40, 6, 0, 120, 'chest')}

NEAR_CM = 10

def validate_camera(values, where='camera'):
    if not isinstance(values, dict): raise ValueError(f'{where} must be a JSON object')
    unknown = values.keys() - {*CAMERA_RANGES, 'target'}
    if unknown: raise ValueError(f'Unknown {where} fields: {sorted(unknown)}')
    out = pose_numbers({k: v for k, v in values.items() if k != 'target'},
        {k: v for k, v in CAMERA_RANGES.items() if k in values}, where)
    if 'target' in values:
        if values['target'] not in ('head', 'chest', 'pelvis'): raise ValueError(f'{where}.target must be head, chest, or pelvis')
        out['target'] = values['target']
    return out

def preset_camera(values, where):
    if values is None: values = {}
    if not isinstance(values, dict): raise ValueError(f'{where} must be a JSON object')
    return validate_camera({'yaw': 0, 'pitch': 0, **values}, where)

def parse_camera(value):
    if value is None: return {}
    if isinstance(value, dict): return validate_camera(value)
    out = {}
    for item in value.split(','):
        key, sep, val = item.strip().partition('=')
        if not sep or key not in CAMERA_KEYS: raise ValueError(f'Unknown camera key or invalid key=value: {item!r}')
        name = CAMERA_KEYS[key]
        if name in out: raise ValueError(f'Duplicate camera key: {key}')
        try: out[name] = val.strip() if name == 'target' else float(val)
        except ValueError: raise ValueError(f'camera.{key} must be a number') from None
    return validate_camera(out)

def parse_light(value):
    if value is None: return None
    ranges = {'yaw': (-180, 180), 'elevation': (1, 90)}
    if isinstance(value, dict): out = value
    else:
        out = {}
        for item in value.split(','):
            key, sep, val = item.strip().partition('=')
            if not sep or key not in ranges: raise ValueError(f'Unknown light key or invalid key=value: {item!r}')
            if key in out: raise ValueError(f'Duplicate light key: {key}')
            try: out[key] = float(val)
            except ValueError: raise ValueError(f'light.{key} must be a number') from None
    unknown = out.keys()-ranges.keys()
    if unknown: raise ValueError(f'Unknown light fields: {sorted(unknown)}')
    missing = ranges.keys()-out.keys()
    if missing: raise ValueError(f'Missing light fields: {sorted(missing)}')
    return pose_numbers(out, ranges, 'light')

def camera_targets(parts, info):
    chest = [p for p in parts if p['group'] == 'torso'][2]['balls']
    return {'head': ball_center(next(p['balls'] for p in parts if p['group'] == 'head')),
        'chest': ball_center(chest[len(chest)//2:]), 'pelvis': info['pelvis']}

def resolve_camera(pose, spec, camera=None, viewer=None, viewer_distance=None, viewer_yaw=None, eye_height=None):
    overrides = parse_camera(camera)
    resolved = {'yaw': 0, 'pitch': 0, 'roll': 0, 'lens_mm': 35, 'target': 'chest', **pose['camera'], **overrides}
    if viewer is None:
        if any(v is not None for v in (viewer_distance, viewer_yaw, eye_height)):
            raise ValueError('--viewer-distance, --viewer-yaw and --eye-height require --viewer')
    else:
        if viewer not in VIEWERS: raise ValueError(f'Unknown viewer: {viewer}')
        conflicts = overrides.keys() - {'roll', 'lens_mm', 'target'}
        if conflicts: raise ValueError(f'--viewer conflicts with --camera keys: {sorted(conflicts)}')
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

def camera_basis(camera):
    yaw, pitch, roll = (math.radians(camera[k]) for k in ('yaw', 'pitch', 'roll'))
    right = (math.cos(yaw), 0, math.sin(yaw))
    up = (math.sin(pitch)*math.sin(yaw), math.cos(pitch), -math.sin(pitch)*math.cos(yaw))
    forward = (math.sin(yaw)*math.cos(pitch), -math.sin(pitch), -math.cos(yaw)*math.cos(pitch))
    return (add(mul(right, math.cos(roll)), mul(up, math.sin(roll))),
        add(mul(right, -math.sin(roll)), mul(up, math.cos(roll))), forward)

def camera_differs(pose, camera, viewer=None):
    yaw_gap = abs((camera['yaw']-pose['camera']['yaw']+180)%360-180)
    return bool(viewer) or yaw_gap > 30 or abs(camera['pitch']-pose['camera']['pitch']) > 20
