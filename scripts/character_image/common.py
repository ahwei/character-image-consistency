import hashlib
import json
import math
import re
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]

ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z')

def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write('\n')

def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()

def inspect_image(path):
    p = Path(path).expanduser().resolve(strict=True)
    with Image.open(p) as im:
        fmt, size = im.format, im.size
        im.verify()
    if fmt not in ('PNG','JPEG','WEBP'):
        raise ValueError(f'Only PNG/JPEG/WEBP images supported: {p}')
    return {'path': str(p), 'format': fmt, 'width': size[0], 'height': size[1], 'sha256': sha(p)}

SIDES = (('left', 1), ('right', -1))

LIMB = {'raise': (0, 180), 'dir': (-180, 180), 'twist': (-180, 180)}

POSE_RANGES = {
    'camera': {'yaw': (-180, 180), 'pitch': (-85, 85)},
    'body': {'yaw': (-180, 180), 'pitch': (-180, 180), 'roll': (-90, 90), 'airborne_cm': (0, 80)},
    'spine': {'flex': (-60, 110), 'twist': (-60, 60), 'side': (-45, 45)},
    'head': {'yaw': (-90, 90), 'pitch': (-60, 60), 'roll': (-40, 40)},
    'arm': {**LIMB, 'elbow': (0, 160), 'wrist': (-80, 80)},
    'leg': {**LIMB, 'knee': (0, 165), 'ankle': (-40, 80)},
}

def pose_numbers(values, ranges, where):
    values = {} if values is None else values
    if not isinstance(values, dict): raise ValueError(f'{where} must be a JSON object')
    unknown = set(values) - ranges.keys()
    if unknown: raise ValueError(f'Unknown {where} fields: {sorted(unknown)}')
    out = {}
    for key, (lo, hi) in ranges.items():
        v = values.get(key, 0)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError(f'{where}.{key} must be a number from {lo} to {hi}')
        out[key] = float(v)
    return out

def pose_text(value, where):
    if not isinstance(value, str) or not value.strip(): raise ValueError(f'{where} must be a non-empty string')
    return value.strip()
