import math
import re
from pathlib import Path
from .body import validate_spec
from .camera import preset_camera
from .common import POSE_RANGES, ROOT, SIDES, load_json, pose_numbers, pose_text
from .skeleton import pose_scene

POSE_ASPECTS = {'2:3': (1024, 1536), '3:2': (1536, 1024)}

POSE_CATEGORIES = ('standing', 'walking', 'sitting', 'kneeling', 'prone', 'lying', 'sports', 'sports-props',
    'fashion', 'daily', 'office', 'interaction', 'dance', 'idol-gesture', 'idol-stage', 'idol-photo', 'idol-offstage')

POSE_SUPPORTS = ('none', 'seat', 'wall', 'mat')

POSE_ID_RE = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')

POSE_FIELDS = {'label', 'category', 'aspect', 'camera', 'body', 'joints', 'support', 'props', 'description'}

PROP_SHAPES = {
    'sphere': {'radius_cm': (2, 40)},
    'rod': {'length_cm': (5, 150), 'radius_cm': (0.5, 6), 'end_radius_cm': (0, 30)},
    'box': {'width_cm': (2, 80), 'height_cm': (0.5, 80), 'depth_cm': (0.5, 60)},
}

def validate_prop(pid, prop):
    if not isinstance(prop, dict): raise ValueError(f'{pid}.props must be a JSON object')
    shape = prop.get('shape')
    if shape not in PROP_SHAPES: raise ValueError(f'{pid}.props.shape must be one of {sorted(PROP_SHAPES)}')
    named = {'description', 'shape', 'hand', 'axis'} if shape == 'rod' else {'description', 'shape', 'hand'}
    out = {'description': pose_text(prop.get('description'), f'{pid}.props.description'), 'shape': shape, 'hand': prop.get('hand')}
    if out['hand'] not in ('left', 'right', 'both'): raise ValueError(f'{pid}.props.hand must be left, right, or both')
    if shape == 'rod':
        out['axis'] = prop.get('axis', 'along')
        if out['axis'] not in ('along', 'across'): raise ValueError(f'{pid}.props.axis must be along or across')
    out.update(pose_numbers({k: v for k, v in prop.items() if k not in named}, PROP_SHAPES[shape], f'{pid}.props'))
    return out

def validate_pose(pid, p):
    if not isinstance(pid, str) or not POSE_ID_RE.fullmatch(pid): raise ValueError(f'Invalid pose ID: {pid!r}')
    if not isinstance(p, dict): raise ValueError(f'Pose {pid} must be a JSON object')
    unknown = set(p) - POSE_FIELDS
    if unknown: raise ValueError(f'Unknown fields in pose {pid}: {sorted(unknown)}')
    if p.get('category') not in POSE_CATEGORIES: raise ValueError(f'{pid}.category must be one of {", ".join(POSE_CATEGORIES)}')
    if p.get('aspect') not in POSE_ASPECTS: raise ValueError(f'{pid}.aspect must be 2:3 or 3:2')
    support = p.get('support', 'none')
    if support not in POSE_SUPPORTS: raise ValueError(f'{pid}.support must be one of {", ".join(POSE_SUPPORTS)}')
    joints = p.get('joints', {})
    if not isinstance(joints, dict): raise ValueError(f'{pid}.joints must be a JSON object')
    limbs = [f'{side}_{limb}' for limb in ('arm', 'leg') for side, _ in SIDES]
    unknown = set(joints) - {'spine', 'head', *limbs}
    if unknown: raise ValueError(f'Unknown {pid}.joints fields: {sorted(unknown)}')
    j = {k: pose_numbers(joints.get(k), POSE_RANGES[k], f'{pid}.{k}') for k in ('spine', 'head')}
    j.update({k: pose_numbers(joints.get(k), POSE_RANGES[k.split('_')[1]], f'{pid}.{k}') for k in limbs})
    return {'id': pid, 'label': pose_text(p.get('label'), f'{pid}.label'), 'category': p['category'],
        'aspect': p['aspect'], 'camera': preset_camera(p.get('camera'), f'{pid}.camera'),
        'body': pose_numbers(p.get('body'), POSE_RANGES['body'], f'{pid}.body'), 'joints': j, 'support': support,
        'props': validate_prop(pid, p['props']) if 'props' in p else None,
        'description': pose_text(p.get('description'), f'{pid}.description')}

def load_poses(path=None):
    path = Path(path) if path is not None else ROOT / 'references' / 'poses'
    directory = path.is_dir()
    files = sorted(path.glob('*.json')) if directory else [path]
    poses, sources = {}, {}
    for file in files:
        try:
            if directory and file.stem not in POSE_CATEGORIES:
                raise ValueError('File name must match a pose category')
            data = load_json(file)
            if not isinstance(data, dict):
                raise ValueError('Pose presets must be a JSON object keyed by pose ID')
            for pid, raw_pose in data.items():
                if pid in sources:
                    raise ValueError(f'Duplicate pose ID {pid!r}; first defined in {sources[pid]}')
                pose = validate_pose(pid, raw_pose)
                if directory and pose['category'] != file.stem:
                    raise ValueError(f"Pose {pid!r} category {pose['category']!r} does not match file category {file.stem!r}")
                poses[pid] = pose
                sources[pid] = file
        except ValueError as exc:
            raise ValueError(f'{file}: {exc}') from exc
    return poses

def select_poses(categories=None, presets=None):
    poses = load_poses()
    for pid in presets or ():
        if pid not in poses:
            raise ValueError(f'Unknown pose preset {pid!r}; run the poses command to list presets')
    selected = (pose for pid, pose in poses.items()
        if (not presets or pid in presets) and (not categories or pose['category'] in categories))
    return sorted(selected, key=lambda pose: POSE_CATEGORIES.index(pose['category']))

def get_pose(pid):
    return select_poses(presets=(pid,))[0]

def list_poses(categories=None, contacts=False, *, presets=None, spec=None):
    s = validate_spec({} if spec is None else spec) if contacts else None
    rows = []
    for p in select_poses(categories, presets):
        props = 'props' if p['props'] else '-'
        row = f"{p['id']}\t{p['category']}\t{p['aspect']}\t{p['support']}\t{props}\t{p['label']}"
        if contacts:
            row += '\t' + pose_contacts(p, s)
        rows.append(row)
    return '\n'.join(rows)

def pose_contacts(pose, spec):
    parts, _, info = pose_scene(pose, spec)
    groups = {}
    for pt in parts:
        key = pt['chain'] or pt['group']
        if key == 'face':
            key = 'head'
        lowest = min(p[1] - radius for p, radius in pt['balls'])
        groups[key] = min(groups.get(key, math.inf), lowest)
    if info['seat_height_cm'] is not None:
        groups['seat'] = info['seat_height_cm']
    order = ('left_arm', 'right_arm', 'left_leg', 'right_leg', 'torso', 'head', 'prop', 'seat')
    return ' '.join(f'{key}={groups[key]:.1f}' for key in order if key in groups)
