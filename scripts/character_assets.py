#!/usr/bin/env python3
"""Portable character image workflow: geometry, ordered image jobs, and asset archive.
Python 3.10+ / Pillow. Does not call a remote image model.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import re
import shutil
import sys
from array import array
from itertools import groupby
from pathlib import Path
from string import ascii_lowercase, digits
from textwrap import wrap
from PIL import Image, ImageChops, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
W = H = 1254
FLOOR_Y, PX, AA = 1192, 6.15, 3
KINDS = ('face', 'clothing', 'body', 'pose', 'fused', 'final')
ROLES = {
    'face': ('face_source',),
    'clothing': ('outfit_source',),
    'body': ('geometry_blueprint',),
    'pose': ('pose_source',),
    'fuse': ('pose_reference', 'body_reference'),
    'final': ('fused_pose_reference', 'outfit_reference', 'face_reference'),
}
ASPECT = {'face': '2:3', 'clothing': '1:1', 'body': '1:1', 'pose': '2:3', 'fuse': '2:3', 'final': '2:3'}
FINAL_ASPECTS = {'2:3': '直幅', '3:2': '橫幅', '16:9': '橫幅', '1:1': '方形'}
STAGE_KIND = {**{k: k for k in ROLES}, 'fuse': 'fused'}
DEFAULT = dict(height_cm=164., head_h_cm=23.1, head_w_cm=15.1, head_d_cm=18.3,
    neck_w=9.4, neck_d=10., shoulder_w=37.2, shoulder_d=17., chest_w=29., chest_d=23.,
    waist_w=22.8, waist_d=19., hip_w=33.4, hip_d=24., upper_arm_w=9.4,
    forearm_w=7.2, wrist_w=5.2, hand_w=7.2, thigh_w=16.4, thigh_d=20.,
    knee_w=10.2, knee_d=12., calf_w=10.6, calf_d=13., ankle_w=6.6,
    ankle_d=8., foot_length=23., foot_w=9., waist_pct=.630, hip_pct=.518,
    crotch_pct=.468, knee_pct=.264)
ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}\Z')

def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive create: never silently overwrite a job or archive record.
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

def validate_spec(values):
    if not isinstance(values, dict):
        raise ValueError('Body spec must be a JSON object')
    unknown = set(values) - DEFAULT.keys()
    if unknown:
        raise ValueError(f'Unknown body fields: {sorted(unknown)}')
    s = {**DEFAULT, **values}
    for k, v in s.items():
        if isinstance(v, bool) or not isinstance(v, (int,float)) or not math.isfinite(v) or v <= 0:
            raise ValueError(f'{k} must be a finite positive number')
    h = s['height_cm']
    if not 100 <= h <= (FLOOR_Y-16)/PX:
        raise ValueError('height_cm must fit the fixed scale (100 to about 191 cm)')
    if not 4.5 <= h/s['head_h_cm'] <= 10:
        raise ValueError('head height is inconsistent with total height')
    if not 0.75 > s['waist_pct'] > s['hip_pct'] > s['crotch_pct'] > s['knee_pct'] > .10:
        raise ValueError('Landmark percentages must descend: waist > hip > crotch > knee')
    if h-1.48*s['head_h_cm'] <= .725*h:
        raise ValueError('Shoulder must sit above chest; revise head height')
    if .725 <= s['waist_pct'] or h*s['knee_pct'] <= 7.5:
        raise ValueError('Waist or knee landmark invalid')
    return s

def y(cm): return FLOOR_Y - cm * PX

class Sketch:
    """Coordinates are in output pixels; AA drawing is supersampled."""
    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.im = Image.new('RGBA',(w*AA,h*AA),(0,0,0,0))
        self.d = ImageDraw.Draw(self.im)
    def poly(self, pts, fill, outline=None):
        p = [(round(x*AA),round(z*AA)) for x,z in pts]
        self.d.polygon(p,fill=fill)
        if outline:
            self.d.line(p+[p[0]],fill=outline,width=AA,joint='curve')
    def ellipse(self, box, fill, outline=None):
        self.d.ellipse(tuple(round(v*AA) for v in box),fill=fill,outline=outline,width=AA)
    def line(self, pts, fill, width=1):
        self.d.line([(round(x*AA),round(z*AA)) for x,z in pts],fill=fill,width=max(1,round(width*AA)),joint='curve')
    def band(self, rows, fill, outline=None):
        # Rows: center_x, y, left half-width in cm, right half-width in cm.
        self.poly([(cx-l*PX,z) for cx,z,l,r in rows]+[(cx+r*PX,z) for cx,z,l,r in reversed(rows)],fill,outline)
    def symmetric(self, rows, fill, outline=None):
        self.band([(cx,z,width/2,width/2) for cx,z,width in rows],fill,outline)
    def finish(self): return self.im.resize((self.w,self.h),Image.Resampling.LANCZOS)

CLAY, SHADOW, SUIT, EDGE, JOINT = '#A4AFBD','#84919E','#485360','#616E7B','#657282'

def geometry(s):
    h, hh = s['height_cm'], s['head_h_cm']
    return dict(top=y(h), chin=y(h-hh), neck=y(h-hh*1.28), shoulder=y(h-hh*1.48),
        chest=y(h*.725), waist=y(h*s['waist_pct']), hip=y(h*s['hip_pct']),
        crotch=y(h*s['crotch_pct']), knee=y(h*s['knee_pct']), ankle=y(7.5), floor=FLOOR_Y)

def front_back(cx,s,g,back=False):
    a=Sketch(); f=FLOOR_Y
    # Separate limbs and a neutral straight stance; dimensions are schematic widths.
    leg_center=s['hip_w']*PX*.245
    for sign in (-1,1):
        lx=cx+sign*leg_center
        a.symmetric([(lx,g['hip']+8,s['thigh_w']), (lx,g['crotch']+5,s['thigh_w']),
            (lx,g['knee'],s['knee_w']),(lx,g['knee']+12*PX,s['calf_w']),
            (lx,g['ankle'],s['ankle_w']),(lx,f-3*PX,s['ankle_w']*.94)],CLAY,EDGE)
        a.ellipse((lx-s['foot_w']*PX/2,f-5*PX,lx+s['foot_w']*PX/2,f),CLAY,EDGE)
        a.line([(lx-s['knee_w']*PX*.36,g['knee']),(lx+s['knee_w']*PX*.36,g['knee'])],JOINT)
    for sign in (-1,1):
        sx=cx+sign*s['shoulder_w']*PX*.5
        ex=cx+sign*max(s['shoulder_w']*.5+1.5,s['waist_w']*.5+s['forearm_w']*.5+2)*PX
        wx=cx+sign*max(s['shoulder_w']*.5+1.8,s['hip_w']*.5+s['hand_w']*.5+1.5)*PX
        ez=g['waist']+2*PX; wz=g['crotch']+2*PX
        a.symmetric([(sx,g['shoulder'],s['upper_arm_w']*.82),(sx,g['shoulder']+5*PX,s['upper_arm_w']),
            (ex,ez,s['forearm_w']*.88),(ex,ez+4*PX,s['forearm_w']),(wx,wz,s['wrist_w'])],CLAY,EDGE)
        a.ellipse((wx-s['hand_w']*PX/2,wz-1*PX,wx+s['hand_w']*PX/2,wz+8*PX),CLAY,EDGE)
        a.line([(ex-s['forearm_w']*PX*.32,ez),(ex+s['forearm_w']*PX*.32,ez)],JOINT)
    a.symmetric([(cx,g['chin']-2,s['neck_w']*.88),(cx,g['neck']+5,s['neck_w'])],CLAY,EDGE)
    a.symmetric([(cx,g['neck'],s['neck_w']), (cx,g['shoulder'],s['shoulder_w']),
        (cx,g['chest'],s['chest_w']),(cx,g['waist'],s['waist_w']),
        (cx,g['hip'],s['hip_w']),(cx,g['crotch']+4,s['hip_w']*.82)],SUIT,EDGE)
    for sign in (-1,1):
        lx=cx+sign*leg_center
        a.symmetric([(lx,g['crotch']-4,s['thigh_w']),(lx,g['crotch']+6*PX,s['thigh_w']*.94)],SUIT,EDGE)
    a.ellipse((cx-s['head_w_cm']*PX/2,g['top'],cx+s['head_w_cm']*PX/2,g['chin']),CLAY,EDGE)
    if back:
        a.line([(cx,g['neck']+5),(cx,g['waist']-4)],'#697583',.9)
        for sign in (-1,1):
            a.line([(cx+sign*2*PX,g['shoulder']+3*PX),(cx+sign*s['chest_w']*.27*PX,g['chest']-4*PX)],'#697583',.9)
    else:
        for sign in (-1,1):
            a.line([(cx+sign*s['neck_w']*.35*PX,g['neck']+3),(cx+sign*s['shoulder_w']*.34*PX,g['shoulder']+3)],'#697583',.9)
    return a.finish()

def side(cx,s,g):
    a=Sketch(); f=FLOOR_Y
    # Right-facing profile, independent anteroposterior measurements (not front widths).
    a.symmetric([(cx,g['hip']+5,s['thigh_d']),(cx,g['crotch'],s['thigh_d']),
        (cx+1*PX,g['knee'],s['knee_d']),(cx-1*PX,g['knee']+12*PX,s['calf_d']),
        (cx,g['ankle'],s['ankle_d']),(cx,f-3*PX,s['ankle_d']*.8)],CLAY,EDGE)
    a.poly([(cx-s['ankle_d']*.55*PX,f-5*PX),(cx+s['ankle_d']*.35*PX,f-5*PX),
        (cx+(s['foot_length']-s['ankle_d']*.55)*PX,f-2*PX),
        (cx+(s['foot_length']-s['ankle_d']*.55)*PX,f),(cx-s['ankle_d']*.55*PX,f)],CLAY,EDGE)
    a.symmetric([(cx,g['chin']-3,s['neck_d']*.85),(cx,g['neck']+4,s['neck_d'])],CLAY,EDGE)
    a.band([(cx,g['neck'],s['neck_d']/2,s['neck_d']/2),
        (cx,g['shoulder'],s['shoulder_d']/2,s['shoulder_d']/2),
        (cx,g['chest'],s['chest_d']*.42,s['chest_d']*.58),
        (cx,g['waist'],s['waist_d']*.5,s['waist_d']*.5),
        (cx,g['hip'],s['hip_d']*.60,s['hip_d']*.40),
        (cx,g['crotch']+3,s['thigh_d']/2,s['thigh_d']/2),
        (cx,g['crotch']+6*PX,s['thigh_d']*.46,s['thigh_d']*.46)],SUIT,EDGE)
    # Near arm overlays the torso as it should in a lateral view.
    ez=g['waist']+2*PX; wz=g['crotch']+2*PX
    a.symmetric([(cx,g['shoulder'],s['upper_arm_w']*.9),(cx,g['shoulder']+5*PX,s['upper_arm_w']),
        (cx+1*PX,ez,s['forearm_w']*.86),(cx+1*PX,ez+4*PX,s['forearm_w']),
        (cx+2*PX,wz,s['wrist_w'])],SHADOW,EDGE)
    a.ellipse((cx+(2-s['hand_w']*.32)*PX,wz-1*PX,cx+(2+s['hand_w']*.32)*PX,wz+8*PX),SHADOW,EDGE)
    a.ellipse((cx-s['head_d_cm']*PX/2,g['top'],cx+s['head_d_cm']*PX/2,g['chin']),CLAY,EDGE)
    a.line([(cx-s['knee_d']*.35*PX,g['knee']),(cx+s['knee_d']*.35*PX,g['knee'])],JOINT)
    return a.finish()

def make_blueprint(spec,out):
    s=validate_spec(spec); g=geometry(s); out=Path(out)
    if out.suffix.lower()!='.png': raise ValueError('Blueprint output must be .png')
    meta=out.with_suffix('.json')
    if out.exists() or meta.exists(): raise FileExistsError(f'Output or metadata exists: {out}')
    canvas=Image.new('RGB',(W,H),'white'); boxes={}
    centers=(W/6,W/2,W*5/6)
    for i,(name,layer) in enumerate(zip(('front','side','back'),(front_back(centers[0],s,g),side(centers[1],s,g),front_back(centers[2],s,g,True)))):
        b=layer.getchannel('A').getbbox()
        if not b or b[0] < i*W/3+4 or b[2] > (i+1)*W/3-4 or b[1]<0 or b[3]>H:
            raise ValueError(f'{name} silhouette exceeds its slot; revise body dimensions')
        boxes[name]=list(b)
        canvas.paste(layer,(0,0),layer.getchannel('A'))
    out.parent.mkdir(parents=True,exist_ok=True)
    with out.open('xb') as f: canvas.save(f,format='PNG')
    try:
        write_json(meta,{'type':'schematic_orthographic_blueprint','scale_px_per_cm':PX,'canvas_px':[W,H],
            'floor_y_px':FLOOR_Y,'head_to_body_ratio':round(s['height_cm']/s['head_h_cm'],4),
            'height_px':s['height_cm']*PX,'landmarks_y_px':g,'silhouette_boxes_px':boxes,
            'view_order':['front','right-facing side','back'],'spec':s,'sha256':sha(out)})
    except Exception:
        out.unlink(missing_ok=True)
        raise
    return out

POSE_ASPECTS = {'2:3': (1024, 1536), '3:2': (1536, 1024)}
POSE_CATEGORIES = ('standing', 'walking', 'sitting', 'kneeling', 'prone', 'lying', 'sports', 'sports-props',
    'fashion', 'daily', 'dance', 'idol-gesture', 'idol-stage', 'idol-photo', 'idol-offstage')
POSE_SUPPORTS = ('none', 'seat', 'wall', 'mat')
POSE_ID_RE = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')
POSE_FIELDS = {'label', 'category', 'aspect', 'camera', 'body', 'joints', 'support', 'props', 'description'}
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
PROP_SHAPES = {
    'sphere': {'radius_cm': (2, 40)},
    'rod': {'length_cm': (5, 150), 'radius_cm': (0.5, 6), 'end_radius_cm': (0, 30)},
    'box': {'width_cm': (2, 80), 'height_cm': (0.5, 80), 'depth_cm': (0.5, 60)},
}
FAR_CLAY, FAR_SUIT, MARK, FLOOR, SUPPORT, PROP = '#8A97A5', '#3A434D', '#4F5A67', '#E4E8EC', '#CDD3DA', '#BAC2CC'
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

def ball_center(balls):
    return tuple(sum(p[i] for p, _ in balls)/len(balls) for i in range(3))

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

def rx(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return ((1, 0, 0), (0, c, -s), (0, s, c))

def ry(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return ((c, 0, s), (0, 1, 0), (-s, 0, c))

def rz(a):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return ((c, -s, 0), (s, c, 0), (0, 0, 1))

def mat(*ms):
    out = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    for m in ms:
        out = tuple(tuple(sum(out[i][k]*m[k][j] for k in range(3)) for j in range(3)) for i in range(3))
    return out

def vec(m, v): return tuple(sum(m[i][k]*v[k] for k in range(3)) for i in range(3))
def add(*vs): return tuple(sum(c) for c in zip(*vs))
def mul(v, k): return tuple(c*k for c in v)
def dot(a, b): return sum(x*y for x, y in zip(a, b))

def swing(side, lift, direction, twist):
    return mat(ry(side*direction), rx(-lift), ry(-side*direction), ry(side*twist))

def pose_body(s):
    h, hh = s['height_cm'], s['head_h_cm']
    crotch, hip = h*s['crotch_pct'], h*s['hip_pct']
    hj = crotch + .6*(hip-crotch)
    return dict(hj=hj, crotch=crotch, hip=hip, waist=h*s['waist_pct'], chest=h*.725, shoulder=h-hh*1.48,
        neck=h-hh*1.28, chin=h-hh, top=h, thigh=hj-h*s['knee_pct'], shank=h*s['knee_pct']-7.5,
        upper_arm=h*.186, forearm=h*.146, hand=h*.108)

def ring(frame, center, w, d, n=20):
    return [(add(center, vec(frame, (w/2*math.cos(2*math.pi*i/n), 0, d/2*math.sin(2*math.pi*i/n)))), 0) for i in range(n)]

def ellipsoid(frame, center, a, b, c):
    pts = [(add(center, vec(frame, (0, sign*b, 0))), 0) for sign in (-1, 1)]
    for i in range(1, 8):
        phi = math.pi*i/8
        for k in range(16):
            th = 2*math.pi*k/16
            pts.append((add(center, vec(frame, (a*math.sin(phi)*math.cos(th), b*math.cos(phi), c*math.sin(phi)*math.sin(th)))), 0))
    return pts

def box(frame, base, hx, hz, height, y0=0):
    return [(add(base, vec(frame, (x, 0, z)), (0, y, 0)), 0) for x in (-hx, hx) for z in (-hz, hz) for y in (y0, y0+height)]

def part(balls, fill, group, chain='', seat=False):
    return {'balls': balls, 'fill': fill, 'group': group, 'chain': chain, 'seat': seat}

def pose_scene(pose, s):
    d, j, b = pose_body(s), pose['joints'], pose['body']
    hj = d['hj']
    r0 = mat(ry(b['yaw']), rx(b['pitch']), rz(b['roll']))
    sp = j['spine']
    half = mat(ry(sp['twist']/2), rx(sp['flex']/2), rz(sp['side']/2))
    r1 = mat(r0, half); r2 = mat(r1, half)
    lower = vec(r0, (0, d['hip']-hj, 0))
    waist = add(lower, vec(r1, (0, d['waist']-d['hip'], 0)))
    def upper(height, x=0): return add(waist, vec(r2, (x, height-d['waist'], 0)))
    sections = [ring(r0, vec(r0, (0, d['crotch']-hj, 0)), s['hip_w']*.82, s['thigh_d']),
        ring(r0, lower, s['hip_w'], s['hip_d']), ring(r1, waist, s['waist_w'], s['waist_d']),
        ring(r2, upper(d['chest']), s['chest_w'], s['chest_d']),
        ring(r2, upper(d['shoulder']), s['shoulder_w']*.94, s['shoulder_d'])]
    neck = upper(d['neck'])
    parts = [part(lo+hi, SUIT, 'torso', seat=i < 2) for i, (lo, hi) in enumerate(zip(sections, sections[1:]))]
    parts.append(part(sections[-1]+ring(r2, neck, s['neck_w']*1.15, s['neck_d']), SUIT, 'torso'))
    rh = mat(r2, ry(j['head']['yaw']), rx(j['head']['pitch']), rz(j['head']['roll']))
    head = add(neck, vec(rh, (0, (d['top']+d['chin'])/2-d['neck'], s['head_d_cm']*.06)))
    parts.append(part([(upper(d['shoulder']-2), s['neck_w']/2), (add(neck, vec(rh, (0, d['chin']-d['neck']+2, 0))), s['neck_w']*.45)], CLAY, 'torso'))
    parts.append(part(ellipsoid(rh, head, s['head_w_cm']/2, s['head_h_cm']/2, s['head_d_cm']/2), CLAY, 'head'))
    fwd, lat, down = vec(rh, (0, 0, 1)), vec(rh, (1, 0, 0)), vec(rh, (0, -1, 0))
    nose = add(head, mul(down, s['head_h_cm']*.06))
    base = add(nose, mul(fwd, s['head_d_cm']/2-1))
    parts.append(part([(add(nose, mul(fwd, s['head_d_cm']/2+4)), 0), (add(base, mul(lat, 3.2)), 0),
        (add(base, mul(lat, -3.2)), 0), (add(base, mul(down, 3.5)), 0)], MARK, 'face'))
    roots, hands, feet = {}, {}, {}
    for name, sgn in SIDES:
        a, chain = j[f'{name}_arm'], f'{name}_arm'
        shoulder = upper(d['shoulder']-s['upper_arm_w']*.3, sgn*(s['shoulder_w']/2-s['upper_arm_w']*.35))
        ru = mat(r2, swing(sgn, a['raise'], a['dir'], a['twist']))
        elbow = add(shoulder, vec(ru, (0, -d['upper_arm'], 0)))
        rf = mat(ru, rx(-a['elbow']))
        wrist = add(elbow, vec(rf, (0, -d['forearm'], 0)))
        rw = mat(rf, rx(-a['wrist']))
        palm = add(wrist, vec(rw, (0, -d['hand']*.45, 0)))
        tip = add(wrist, vec(rw, (0, -d['hand'], 0)))
        roots[chain] = shoulder; hands[name] = (wrist, palm, tip, rw)
        parts += [part([(shoulder, s['upper_arm_w']/2), (elbow, s['forearm_w']*.52)], 'limb', 'arm', chain),
            part([(elbow, s['forearm_w']*.5), (wrist, s['wrist_w']/2)], 'limb', 'arm', chain),
            part([(wrist, s['wrist_w']*.5), (palm, s['hand_w']*.42), (tip, s['hand_w']*.22)], 'limb', 'arm', chain)]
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
            'rotation': ra, 'sole_normal': vec(ra, (0, -1, 0))}
        thigh_r = (s['thigh_w']+s['thigh_d'])/4
        roots[chain] = hip
        parts += [part([(hip, thigh_r), (knee, (s['knee_w']+s['knee_d'])/4)], 'limb', 'leg', chain),
            part([(hip, thigh_r*1.05), (add(hip, vec(rt, (0, -d['thigh']*.3, 0))), thigh_r*1.03)], 'shorts', 'leg', chain, seat=True),
            part([(knee, (s['knee_w']+s['knee_d'])/4), (calf, (s['calf_w']+s['calf_d'])/4), (ankle, (s['ankle_w']+s['ankle_d'])/4)], 'limb', 'leg', chain),
            {**part([(ankle, (s['ankle_w']+s['ankle_d'])/4), (heel, fr), (toe, fr*.75)], 'limb', 'leg', chain), 'foot': name}]
    prop = pose['props']
    if prop:
        held = [hands[k] for k in (('left', 'right') if prop['hand'] == 'both' else (prop['hand'],))]
        palm = mul(add(*[h[1] for h in held]), 1/len(held))
        _, _, _, rw = held[0]
        if prop['shape'] == 'sphere':
            center = add(mul(add(*[h[2] for h in held]), 1/len(held)), mul(vec(rw, (0, 0, 1)), prop['radius_cm']*.7))
            parts.append(part([(center, prop['radius_cm'])], PROP, 'prop'))
        elif prop['shape'] == 'box':
            rw = held[-1][3]
            width, height, depth = (prop[f'{axis}_cm'] / 2 for axis in ('width', 'height', 'depth'))
            corners = [(add(palm, vec(rw, (x, y, z))), 0)
                for x in (-width, width) for y in (-height, height) for z in (-depth, depth)]
            parts.append(part(corners, PROP, 'prop'))
        else:
            axis = vec(rw, (0, -1, 0) if prop['axis'] == 'along' else (1, 0, 0))
            start = palm if prop['axis'] == 'along' else add(palm, mul(axis, -prop['length_cm']/2))
            end = add(start, mul(axis, prop['length_cm']))
            parts.append(part([(start, prop['radius_cm']), (end, prop['radius_cm'])], PROP, 'prop'))
            if prop['end_radius_cm']:
                for point in ((end,) if prop['axis'] == 'along' else (start, end)):
                    parts.append(part([(point, prop['end_radius_cm'])], PROP, 'prop'))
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
    yaw = ry(b['yaw'])
    back, seat_height = [], None
    if pose['support'] == 'seat':
        seat_height = min(p[1]-r for pt in parts if pt['seat'] for p, r in pt['balls'])
        center = add(pelvis, vec(yaw, (0, 0, 4)))
        back.append(part(box(yaw, (center[0], 0, center[2]), 22, 20, seat_height), SUPPORT, 'support'))
    elif pose['support'] == 'wall':
        zf = vec(yaw, (0, 0, 1))
        rear = min(dot(add(p, mul(pelvis, -1)), zf)-r for pt in parts if pt['group'] in ('torso', 'head') for p, r in pt['balls'])
        top = max(p[1]+r for pt in parts for p, r in pt['balls']) + 25
        center = add(pelvis, mul(zf, rear-1))
        back.append(part(box(yaw, (center[0], 0, center[2]), 80, 1, top), SUPPORT, 'support'))
    elif pose['support'] == 'mat':
        local = [vec(mat(ry(-b['yaw'])), add(p, mul(pelvis, -1))) for pt in parts for p, _ in pt['balls']]
        xs, zs = [p[0] for p in local], [p[2] for p in local]
        mid = vec(yaw, ((min(xs)+max(xs))/2, 0, (min(zs)+max(zs))/2))
        ex, ez = max(xs)-min(xs), max(zs)-min(zs)
        hx, hz = (31, max(90, ez/2+12)) if ez >= ex else (max(90, ex/2+12), 31)
        back.append(part(box(yaw, (pelvis[0]+mid[0], 0, pelvis[2]+mid[2]), hx, hz, 1), SUPPORT, 'support'))
    contact = [p for pt in parts for p, r in pt['balls'] if p[1]-r < 3] or [p for pt in parts for p, _ in pt['balls']]
    xs, zs = [p[0] for p in contact], [p[2] for p in contact]
    cx, cz, ax, az = (min(xs)+max(xs))/2, (min(zs)+max(zs))/2, (max(xs)-min(xs))/2+10, (max(zs)-min(zs))/2+10
    shadow = part([((cx+ax*math.cos(2*math.pi*i/32), 0, cz+az*math.sin(2*math.pi*i/32)), 0) for i in range(32)], FLOOR, 'shadow')
    return parts, [shadow, *back], {'pelvis': pelvis, 'roots': roots, 'seat_height_cm': seat_height,
        'foot_geometry': feet, 'pelvis_forward': vec(r0, (0, 0, 1)),
        'ground_cm': min(p[1]-r for pt in parts for p, r in pt['balls'])}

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
    return feet

def foot_description(pose, s, parts, feet, camera=None):
    if not pose['body']['airborne_cm'] and any(min(p[1]-r for p, r in pt['balls']) <= 3
            for pt in parts if not pt.get('foot') and pt['group'] not in ('prop', 'support')): return ''
    def number(value): return max(1, round(value))
    clauses = []
    if all(feet[side]['state'] == 'off' for side, _ in SIDES):
        height = min(feet[side][end+'_cm'] for side, _ in SIDES for end in ('heel', 'toe'))
        clauses.append(f'雙腳都離地騰空，較低的腳離地約 {number(height)} 公分')
    else:
        for side, label in (('left', '左'), ('right', '右')):
            foot = feet[side]
            if foot['state'] != 'off' and foot['sole_down'] < .5: continue
            text = {'flat': f'{label}腳整個腳底踩在地上',
                'toe': f'{label}腳腳跟抬起約 {number(foot["heel_cm"])} 公分，只用前腳掌點地',
                'heel': f'{label}腳只有腳跟著地，腳尖翹起約 {number(foot["toe_cm"])} 公分',
                'off': f'{label}腳整隻離地約 {number(min(foot["heel_cm"], foot["toe_cm"]))} 公分'}[foot['state']]
            if foot['state'] != 'off' and abs(foot['toe_out_deg']) >= 20:
                text += f'，腳尖朝{"外" if foot["toe_out_deg"] > 0 else "內"}約 {number(abs(foot["toe_out_deg"]))}°'
            clauses.append(text)
        if not clauses: return ''
        if feet['weight']: clauses.append(f'重心在{"左" if feet["weight"] == "left" else "右"}腳')
        if all(feet[side]['state'] != 'off' for side, _ in SIDES):
            width = feet['stance_cm']
            relation = '比肩窄' if width < s['shoulder_w']*.85 else '比肩寬' if width > s['shoulder_w']*1.15 else '約與肩同寬'
            clauses.append(f'兩腳腳踝相距約 {number(width)} 公分，{relation}')
    text = '腳的位置：'+'；'.join(clauses)+'。'
    if camera and 'distance_cm' in camera and abs(camera['pitch']) >= 30:
        text += '鏡頭的俯仰會讓腳看起來縮短或張開，腳的著地方式與兩腳間距以上面的描述為準。'
    return text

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

def hull(points):
    pts = sorted(set(points))
    if len(pts) < 3: return pts
    def cross(o, a, b): return (a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0])
    lower, upper_ = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0: lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper_) >= 2 and cross(upper_[-2], upper_[-1], p) <= 0: upper_.pop()
        upper_.append(p)
    return lower[:-1] + upper_[:-1]

def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])

def surface_mesh(balls):
    points = list(dict.fromkeys(q for p, radius in balls for q in
        ([p] if not radius else [add(p, v) for v, _ in ellipsoid(((1, 0, 0), (0, 1, 0), (0, 0, 1)),
            (0, 0, 0), radius, radius, radius)])))
    a = 0
    b = max(range(len(points)), key=lambda i: dot(add(points[i], mul(points[a], -1)), add(points[i], mul(points[a], -1))))
    axis = add(points[b], mul(points[a], -1))
    c = max(range(len(points)), key=lambda i: dot(cross(axis, add(points[i], mul(points[a], -1))), cross(axis, add(points[i], mul(points[a], -1)))))
    normal = cross(axis, add(points[c], mul(points[a], -1)))
    d = max(range(len(points)), key=lambda i: abs(dot(normal, add(points[i], mul(points[a], -1)))))
    if abs(dot(normal, add(points[d], mul(points[a], -1)))) < 1e-8: return points, []
    inside = mul(add(*(points[i] for i in (a, b, c, d))), .25)
    def face(a, b, c):
        n = cross(add(points[b], mul(points[a], -1)), add(points[c], mul(points[a], -1)))
        return (a, c, b) if dot(n, add(inside, mul(points[a], -1))) > 0 else (a, b, c)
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

def raster_surfaces(surfaces, width, height):
    depths, labels = array('f', [0])*(width*height), bytearray(width*height)
    palette = [0, 0, 0]
    for label, (points, faces, fill) in enumerate(surfaces, 1):
        palette.extend(Image.new('RGB', (1, 1), fill).getpixel((0, 0)))
        for face in faces:
            triangle = [points[i] for i in face]
            for y in range(max(0, math.ceil(min(p[1] for p in triangle)-.5)), min(height, math.ceil(max(p[1] for p in triangle)-.5))):
                ends = []
                for a, b in zip(triangle, triangle[1:]+triangle[:1]):
                    if min(a[1], b[1]) <= y+.5 < max(a[1], b[1]):
                        t = (y+.5-a[1])/(b[1]-a[1])
                        ends.append((a[0]+t*(b[0]-a[0]), a[2]+t*(b[2]-a[2])))
                if len(ends) != 2: continue
                (left, z0), (right, z1) = sorted(ends)
                if right-left < 1e-9: continue
                start, stop = max(0, math.ceil(left-.5)), min(width, math.ceil(right-.5))
                dz = (z1-z0)/(right-left)
                z = z0+(start+.5-left)*dz
                for index in range(y*width+start, y*width+stop):
                    if z > depths[index]*(1+1e-5)+1e-10: depths[index], labels[index] = z, label
                    z += dz
    ids = Image.frombytes('L', (width, height), bytes(labels))
    image = ids.copy(); image.putpalette(palette+[0]*(768-len(palette)))
    image = image.convert('RGBA'); image.putalpha(ids.point(lambda v: 255 if v else 0))
    edges = Image.new('L', (width, height))
    for offset in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        edges = ImageChops.lighter(edges, ImageChops.difference(ids, ImageChops.offset(ids, *offset)))
    edges = ImageChops.multiply(edges.point(lambda v: 255 if v else 0), image.getchannel('A'))
    image.paste(EDGE, (0, 0, width, height), edges)
    return image

def clip_depth(points):
    out = []
    for a, b in zip(points, points[1:]+points[:1]):
        if a[2] >= NEAR_CM: out.append(a)
        if (a[2] < NEAR_CM) != (b[2] < NEAR_CM):
            t = (NEAR_CM-a[2])/(b[2]-a[2])
            out.append(tuple(x+t*(y-x) for x, y in zip(a, b)))
    return out

def camera_differs(pose, camera, viewer=None):
    yaw_gap = abs((camera['yaw']-pose['camera']['yaw']+180)%360-180)
    return bool(viewer) or yaw_gap > 30 or abs(camera['pitch']-pose['camera']['pitch']) > 20

def vector_angle(a, b):
    cosine = dot(a, b)/math.sqrt(dot(a, a)*dot(b, b))
    return math.degrees(math.acos(max(-1, min(1, cosine))))

def camera_description(pose, camera, measurements, viewer=None):
    pitch = camera['pitch']
    vertical = '高角度俯拍、往下看' if pitch >= 35 else '略高於目標、往下看' if pitch >= 10 else '接近平視' if pitch > -10 else '低角度仰拍、往上看'
    b, sp = pose['body'], pose['joints']['spine']
    half = mat(ry(sp['twist']/2), rx(sp['flex']/2), rz(sp['side']/2))
    facing = vec(mat(ry(b['yaw']), rx(b['pitch']), rz(b['roll']), half, half), (0, 0, 1))
    direction = mul(camera_basis(camera)[2], -1)
    flat_f, flat_d = (facing[0], 0, facing[2]), (direction[0], 0, direction[2])
    if abs(facing[1]) < .7 and dot(flat_d, flat_d) > 1e-9:
        cosine = dot(flat_f, flat_d)/math.sqrt(dot(flat_f, flat_f)*dot(flat_d, flat_d))
    else:
        cosine = dot(facing, direction)
    angle = math.degrees(math.acos(max(-1, min(1, cosine))))
    side = ('正面', '正面四分之三側', '側面', '背面四分之三側', '背面')[sum(angle > v for v in (22.5, 67.5, 112.5, 157.5))]
    if abs(pitch) >= 70: side = '正上方' if pitch > 0 else '正下方'
    lens, distance = camera['lens_mm'], camera['distance_cm']
    framing = ('近距離廣角' if distance <= 180 else '廣角') if lens <= 28 else '望遠' if lens >= 70 else '標準焦段'
    subject = '玩家'+VIEWERS[viewer][2]+'的第一人稱視角，' if viewer else ''
    target = {'head': '頭部', 'chest': '胸口', 'pelvis': '骨盆'}[camera['target']]
    text = f'這是{subject}從人物{side}的{vertical}，相機距離{target}約 {distance:.0f} 公分、{lens:g}mm {framing}'
    groups = measurements['body_groups']
    near, far = min(groups.values()), max(groups.values())
    if far/near >= 1.2:
        names = {'head': '頭部', 'torso': '軀幹', 'left_arm': '左臂與手', 'right_arm': '右臂與手', 'left_leg': '左腿與腳', 'right_leg': '右腿與腳'}
        front = '、'.join(names[k] for k, v in groups.items() if v <= near*1.08)
        rear = '、'.join(names[k] for k, v in groups.items() if v >= far/1.08)
        text += f'，{front}靠近鏡頭而明顯放大，{rear}離鏡頭最遠而明顯縮小、向遠處收束'
    axis_angle = measurements.get('body_axis_angle_deg', 90)
    if axis_angle <= 40:
        text += '；直立的身體軸線幾乎直指鏡頭，身體呈強烈透視縮短，主要看見頭頂、肩膀與手臂，雙腳只從下方露出一小部分，人物沒有彎腰前傾、傾身或抬頭看鏡頭'
    elif axis_angle > 140:
        text += '；身體軸線朝遠離鏡頭的方向向上延伸，雙腳最近、頭部最遠，人物沒有後仰或低頭看鏡頭'
    face = measurements.get('face_visibility')
    if face == 'hidden': text += '；人物的臉朝向遠離鏡頭的方向，畫面中看不到臉，只看到後腦勺與頭髮，不要把頭或臉轉向鏡頭'
    elif face and pitch >= 60: text += '；鏡頭從上方往下看，臉部因俯角明顯縮短，主要看到頭頂與額頭，不要把臉抬起來正對鏡頭'
    elif face and pitch <= -60: text += '；鏡頭從下方往上看，臉部因仰角縮短，看得到下巴底面，不要把臉低下來正對鏡頭'
    elif face == 'profile': text += '；鏡頭只拍到臉的側面輪廓，不要把臉轉成正面'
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
    if camera_differs(pose, camera, viewer):
        text += '；姿勢描述裡提到的「鏡頭」是指預設機位，這張以這裡的相機位置為準，頭部與身體維持骨架上的轉向、俯仰與重心，不要為了看鏡頭而抬頭、低頭、轉頭或前傾'
    text += '；請保留此機位、角度與透視'
    if abs(pitch) >= 10: text += '，不要拉平成平視'
    if side != '側面': text += '，不要改成一般側面構圖'
    return text+'。'

def render_perspective(pose, s, camera, viewer=None, grid=False):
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
    if grid:
        extra['grid_image'], extra['horizon_visible'] = floor_grid(layer, info, view, project, screen, (right, up, forward), focal*scale, (ox, oy))
    return canvas, {**info, **extra}

def clip_screen(a, b, width, height):
    dx, dy = b[0]-a[0], b[1]-a[1]
    low, high = 0., 1.
    for p, q in ((-dx, a[0]), (dx, width-1-a[0]), (-dy, a[1]), (dy, height-1-a[1])):
        if abs(p) < 1e-12:
            if q < 0: return None
        elif p < 0: low = max(low, q/p)
        else: high = min(high, q/p)
        if low > high: return None
    return [(a[0]+t*dx, a[1]+t*dy) for t in (low, high)]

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

def render_pose(pose, s, camera=None, viewer=None, grid=False):
    camera = resolve_camera(pose, s, camera)
    if 'distance_cm' in camera: return render_perspective(pose, s, camera, viewer, grid)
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

def make_pose_sketch(preset, out, spec=None, camera=None, viewer=None, viewer_distance=None, viewer_yaw=None, eye_height=None, grid=False, view_info=None, pose_reference=None):
    pose, s, out = get_pose(preset), validate_spec(spec or {}), Path(out)
    if out.suffix.lower() != '.png': raise ValueError('Pose sketch output must be .png')
    meta = out.with_suffix('.json')
    grid_path = out.with_name(out.stem+'-grid.png')
    camera = resolve_camera(pose, s, camera, viewer, viewer_distance, viewer_yaw, eye_height)
    reference_path = out.with_name(out.stem+'-pose-ref.png') if 'distance_cm' in camera and not pose_reference else None
    outputs = [out, meta]+([grid_path] if grid else [])+([reference_path] if reference_path else [])
    if any(p.exists() or p.is_symlink() for p in outputs): raise FileExistsError(f'Output or metadata exists: {out}')
    image, info = render_pose(pose, s, camera, viewer, grid)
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

def make_pose_views(preset, out_dir, spec=None, views=None):
    pose, s, out_dir = get_pose(preset), validate_spec(spec or {}), Path(out_dir)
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
                view_info={'view': name, 'requested_distance_cm': requested, 'distance_adjustment_cm': camera['distance_cm']-requested})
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

def init_workspace(path):
    root=Path(path).expanduser().resolve()
    for k in KINDS: (root/'assets'/k).mkdir(parents=True,exist_ok=True)
    for k in ('jobs','sources','blueprints','outputs'): (root/k).mkdir(parents=True,exist_ok=True)
    return root

POSE_STAGES = ('pose','fuse','final')
SUPPORT_TEXT = {
    'seat': ('支撐物以素灰色無扶手方凳表示，保留凳面高度與臀部接觸面。','將圖 1 的灰色方凳依場景畫成實物座椅，保持座面高度與臀部接觸面。'),
    'wall': ('身後以素灰色平面表示牆面，保留身體與牆面的接觸位置。','將圖 1 的灰色平面依場景畫成實物牆面，保持身體與牆面的接觸位置。'),
    'mat': ('地面以素灰色薄墊表示，保留身體與墊子的接觸位置。','將圖 1 的灰色薄墊依場景畫成瑜伽墊或運動墊，保持身體與墊子的接觸位置。'),
}

def aspect_value(aspect):
    w,h=map(int,aspect.split(':')); return w/h

def pose_sketch_meta(path):
    meta=Path(path).with_suffix('.json')
    if not meta.is_file(): return None
    try: data=load_json(meta)
    except ValueError: return None
    return data if isinstance(data,dict) and data.get('type')=='pose_sketch' else None

def pose_description(pose,filter_camera=False):
    if not filter_camera: return pose['description']
    clauses = [part.strip() for part in re.split('[，；。]', pose['description']) if part.strip() and '鏡頭' not in part]
    return '，'.join(clauses)+'。' if clauses else ''

def pose_hint(pose,stage,filter_camera=False):
    if not pose: return ''
    return f'姿勢為「{pose["label"]}」：{pose_description(pose,filter_camera)}'+SUPPORT_TEXT.get(pose['support'],('',''))[stage=='final']

def prepare(stage,refs,out,body_label='',outfit_details='',face_details='',scene='',props='',style=None,hair='',aspect=None,pose_preset='',camera_sketch=None):
    if style is None: style='photoreal' if stage=='final' else 'keep'
    if style not in ('keep','photoreal'): raise ValueError('style must be keep or photoreal')
    if aspect is not None:
        if stage!='final': raise ValueError('--aspect is only supported for the final stage')
        if aspect not in FINAL_ASPECTS: raise ValueError('aspect must be 2:3, 3:2, 16:9, or 1:1')
    pose=None
    if pose_preset:
        if stage not in POSE_STAGES: raise ValueError('--pose-preset is only supported for the pose, fuse, and final stages')
        pose=get_pose(pose_preset)
    if camera_sketch and (stage not in ('fuse','final') or not pose):
        raise ValueError('--camera-sketch requires --pose-preset and the fuse or final stage')
    base_aspect=pose['aspect'] if pose else ASPECT[stage]
    aspect_ratio=aspect or base_aspect
    landscape=aspect_ratio in ('3:2','16:9') and aspect_value(aspect_ratio)>aspect_value(base_aspect)
    roles=ROLES[stage]
    if len(refs)!=len(roles): raise ValueError(f'{stage} requires {len(roles)} ordered images: {", ".join(roles)}')
    images=[{'index':i+1,'role':r,**inspect_image(p)} for i,(r,p) in enumerate(zip(roles,refs))]
    if len({x['sha256'] for x in images})!=len(images): raise ValueError('Duplicate input images; use distinct reference cards')
    sketch=pose_sketch_meta(images[0]['path']) if stage=='pose' else None
    camera_source=inspect_image(camera_sketch) if camera_sketch else images[0] if sketch else None
    if camera_sketch:
        sketch=pose_sketch_meta(camera_sketch)
        if not sketch or camera_source['format']!='PNG': raise ValueError('--camera-sketch must be a pose sketch PNG with metadata')
    if sketch:
        if not pose: raise ValueError(f"Image 1 is a pose sketch for {sketch.get('preset')!r}; pass --pose-preset {sketch.get('preset')}")
        if sketch.get('preset')!=pose['id']: raise ValueError(f"Pose sketch preset {sketch.get('preset')!r} does not match --pose-preset {pose['id']!r}")
        if sketch.get('sha256')!=camera_source['sha256']: raise ValueError('Pose sketch changed since it was drawn; redraw it with pose-sketch')
    props=props.strip() or (pose['props']['description'] if pose and pose['props'] else ''); hair=hair.strip()
    template='pose_sketch' if sketch and stage=='pose' else 'final_keep' if stage=='final' and style=='keep' else stage
    prompt=load_json(ROOT/'references'/'prompts.json')[template].format(
        aspect_ratio=aspect_ratio,orientation=FINAL_ASPECTS[aspect_ratio],
        pose_hint=pose_hint(pose,stage,bool(sketch and camera_differs(pose,sketch['camera'],sketch.get('viewer')))),
        figure_scale='' if landscape else '人物在畫面中的大小及',
        framing='保持圖 1 的人物姿勢、相機位置與角度及接觸位置，向兩側擴展畫面以呈現更多場景，不拉伸人物或改變身材比例。' if landscape else '',
        body_label=body_label or '以指定身材參考圖為準',outfit_details=outfit_details or '以服裝卡可見單品為準',
        face_details=face_details or '以人臉卡為準',scene=scene or '純白攝影棚、柔光、全身可見',
        props=props or '未指定道具，維持圖 1 的手勢與接觸位置，不另外加入手持道具',
        style='' if style=='keep' else '將圖 1 的人物呈現為寫實成年真人，即使來源是動漫、像素畫、插畫或其他風格化圖像，也要使用真實人體結構、自然皮膚紋理與攝影光線，移除線稿、像素化與風格化陰影。保留身份特徵、眼型、妝容與髮色。',
        hair=f'髮色；將來源髮型替換為「{hair}」' if hair else '自然髮型與髮色',
        accessories='移除原圖環境、眼鏡及非必要飾品；帽子與髮飾只有在髮型描述明確指定時才保留。' if hair else '移除原圖環境、帽子、眼鏡及非必要飾品。')
    if sketch and sketch.get('projection')=='perspective':
        if not isinstance(sketch.get('camera_text'),str) or not sketch['camera_text'].strip():
            raise ValueError('Perspective sketch is missing camera_text; redraw it with pose-sketch')
        face_rule={'hidden':'全身入鏡，鞋履清楚可辨；依圖 1 的機位，臉部背對鏡頭而不入鏡，不要把臉轉向鏡頭。',
            'profile':'全身入鏡，鞋履清楚可辨；依圖 1 的機位，臉部只呈現側面輪廓。'}.get(sketch.get('face_visibility'))
        if face_rule: prompt=prompt.replace('全身入鏡，臉部與鞋履清楚可辨。',face_rule)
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
    job={'schema_version':1,'stage':stage,'output_kind':STAGE_KIND[stage],'aspect_ratio':aspect_ratio,
         'references':images,'prompt':prompt,'props':props,'style':style,'hair':hair,
         'pose_preset':pose['id'] if pose else '','status':'prepared_not_generated'}
    if sketch:
        job['camera']={'projection':sketch.get('projection','orthographic'),'resolved':sketch['camera'],
            'sketch':camera_source,'camera_text':sketch.get('camera_text',''),'foot_text':sketch.get('foot_text','')}
        for key in ('eye_world_cm','target_world_cm','viewer','head_to_far_foot_ratio','face_visibility'):
            if key in sketch: job['camera'][key]=sketch[key]
        if images[-1]['role']=='pose_reference_view': job['camera']['pose_reference']=images[-1]
    write_json(out,job); return job

def register(workspace,kind,asset_id,source,job_path=None):
    if not ID_RE.fullmatch(asset_id) or asset_id in ('.','..'):
        raise ValueError('Invalid asset ID; use ASCII letters, digits, dot, underscore, hyphen')
    data=inspect_image(source); job=None
    if job_path:
        job=load_json(job_path)
        if not isinstance(job,dict): raise ValueError('Job must be a JSON object')
        stage=job.get('stage')
        if not isinstance(stage,str) or stage not in ROLES:
            raise ValueError(f'Unknown job stage: {stage!r}')
        output_kind=job.get('output_kind')
        if output_kind!=STAGE_KIND[stage]:
            raise ValueError(f'Job output kind for stage {stage!r} must be {STAGE_KIND[stage]!r}, got {output_kind!r}')
        if output_kind!=kind: raise ValueError('Job output kind does not match asset kind')
        roles=ROLES[stage]; refs=job.get('references')
        camera=job.get('camera')
        reference=camera.get('pose_reference') if isinstance(camera,dict) else None
        if reference is not None:
            if stage not in POSE_STAGES or camera.get('projection')!='perspective':
                raise ValueError('Pose reference requires a perspective pose, fuse, or final job')
            roles+=('pose_reference_view',)
        if not isinstance(refs,list) or len(refs)!=len(roles):
            raise ValueError(f'Job stage {stage!r} requires {len(roles)} ordered references')
        for index,(ref,role) in enumerate(zip(refs,roles),1):
            if not isinstance(ref,dict):
                raise ValueError(f'Job reference {index} must be a JSON object')
            ref_index=ref.get('index')
            if type(ref_index) is not int or ref_index!=index:
                raise ValueError(f'Job reference {index} must have index {index}, got {ref_index!r}')
            if ref.get('role')!=role:
                raise ValueError(f'Job reference {index} must have role {role!r}, got {ref.get("role")!r}')
        if reference is not None and reference!=refs[-1]: raise ValueError('Job camera pose_reference must match the last reference')
        for ref in refs:
            if sha(ref['path'])!=ref['sha256']: raise ValueError(f'Reference changed since preparation: {ref["path"]}')
        # Provider may round its output size, so allow a small aspect-ratio tolerance.
        aspect_ratio=job['aspect_ratio']
        aw,ah=map(int,aspect_ratio.split(':'))
        width,height=data['width'],data['height']
        deviation=abs(width*ah-height*aw)/abs(height*aw)
        if deviation>.05:
            raise ValueError(f'Expected aspect ratio {aspect_ratio}, got {width} x {height} px '
                f'({deviation:.2%} deviation, maximum 5%)')
    root=init_workspace(workspace); dest=root/'assets'/kind/asset_id
    dest.mkdir(exist_ok=False)
    ext={'PNG':'.png','JPEG':'.jpg','WEBP':'.webp'}[data['format']]
    try:
        target=dest/('image'+ext); shutil.copyfile(data['path'],target)
        if sha(target)!=data['sha256']: raise ValueError('Copied file checksum differs')
        write_json(dest/'asset.json',{'schema_version':1,'kind':kind,'id':asset_id,
            'image':{**data,'path':target.name},'generation_job':job,
            'review_status':'pending_visual_review'})
    except Exception:
        shutil.rmtree(dest); raise
    return target

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    q=sub.add_parser('init',help='Create project directories'); q.add_argument('workspace')
    q=sub.add_parser('blueprint',help='Generate schematic front/side/back PNG + metadata'); q.add_argument('--spec',required=True); q.add_argument('--out',required=True)
    q=sub.add_parser('prepare',help='Build ordered model-agnostic image-generation job JSON'); q.add_argument('--stage',choices=ROLES,required=True); q.add_argument('--image',action='append',required=True); q.add_argument('--out',required=True)
    for opt in ('body-label','outfit-details','face-details','scene'): q.add_argument('--'+opt,default='')
    q.add_argument('--props',default='',help='Describe props, the holding hand, height, and contact for pose, fuse, or final')
    q.add_argument('--style',choices=('keep','photoreal'),help='Face or final style: follow the face source or face card, or render photoreal (default: face keep, final photoreal)')
    q.add_argument('--hair',default='',help='Replace the face hairstyle; keep hair color and only explicitly named hair accessories')
    q.add_argument('--aspect',choices=FINAL_ASPECTS,help='Final output aspect ratio (default: the pose preset aspect or 2:3); only supported for the final stage')
    q.add_argument('--pose-preset',default='',help='Built-in pose ID for pose, fuse, or final; use the same ID in all three stages')
    q.add_argument('--camera-sketch',help='Original pose sketch PNG carrying the camera for fuse or final; requires --pose-preset')
    q=sub.add_parser('render',help='Optionally render a prepared job with an API or CLI backend'); q.add_argument('--job',required=True); q.add_argument('--out',required=True); q.add_argument('--backend',choices=('openrouter','openai','gemini','codex','agy'),required=True)
    q.add_argument('--model'); q.add_argument('--env-file'); q.add_argument('--timeout',type=float,help='Request timeout in seconds (API: 300, CLI: 900)')
    q = sub.add_parser('poses', help='List built-in pose presets')
    q.add_argument('--category', action='append', choices=POSE_CATEGORIES, help='Filter by category (repeatable)')
    q.add_argument('--contacts', action='store_true', help='Show the lowest point of each body group in cm')
    q=sub.add_parser('pose-sketch',help='Draw a built-in pose as a skeleton sketch PNG + metadata'); q.add_argument('--preset',required=True); q.add_argument('--spec'); q.add_argument('--out',required=True)
    q.add_argument('--camera',help='Comma-separated yaw,pitch,roll,distance,lens,target key=value overrides; distance enables perspective')
    q.add_argument('--viewer',choices=VIEWERS,help='Player viewpoint derived from eye height and horizontal target distance')
    q.add_argument('--viewer-distance',type=float,help='Horizontal distance from the target in cm')
    q.add_argument('--viewer-yaw',type=float,help='Viewer yaw in degrees (default: preset yaw)')
    q.add_argument('--eye-height',type=float,help='Override viewer eye height in cm above the floor')
    q.add_argument('--grid',action='store_true',help='Also write a human-only floor-grid preview')
    q=sub.add_parser('pose-views',help='Render perspective views and a labelled contact sheet')
    q.add_argument('--preset',required=True); q.add_argument('--spec'); q.add_argument('--out-dir',required=True)
    q.add_argument('--view',action='append',choices=POSE_VIEWS,help='Select a view (repeatable; default: all four)')
    q = sub.add_parser('pose-sheet', help='Render a labelled catalogue of built-in poses')
    q.add_argument('--category', action='append', choices=POSE_CATEGORIES, help='Filter by category (repeatable)')
    q.add_argument('--preset', action='append', help='Filter by pose ID (repeatable)')
    q.add_argument('--spec', help='Body spec JSON')
    q.add_argument('--out', required=True, help='New PNG or JPEG output path')
    q=sub.add_parser('register',help='Archive model output as a new versioned asset ID'); q.add_argument('--workspace',required=True); q.add_argument('--kind',choices=KINDS,required=True); q.add_argument('--id',required=True); q.add_argument('--file',required=True); q.add_argument('--job')
    a=p.parse_args(argv)
    try:
        if a.command=='init': result=init_workspace(a.workspace)
        elif a.command=='blueprint': result=make_blueprint(load_json(a.spec),a.out)
        elif a.command=='prepare':
            prepare(a.stage,a.image,a.out,a.body_label,a.outfit_details,a.face_details,a.scene,a.props,a.style,a.hair,a.aspect,a.pose_preset,a.camera_sketch); result=Path(a.out)
        elif a.command=='render': from image_backends import render; return render(a)
        elif a.command == 'poses': result = list_poses(a.category, a.contacts)
        elif a.command=='pose-sketch':
            result=make_pose_sketch(a.preset,a.out,load_json(a.spec) if a.spec else None,a.camera,a.viewer,a.viewer_distance,a.viewer_yaw,a.eye_height,a.grid)
        elif a.command=='pose-views': result=make_pose_views(a.preset,a.out_dir,load_json(a.spec) if a.spec else None,a.view)
        elif a.command == 'pose-sheet':
            result = make_pose_sheet(a.out, a.category, a.preset, load_json(a.spec) if a.spec else None)
        else: result=register(a.workspace,a.kind,a.id,a.file,a.job)
        print(result)
    except (OSError,ValueError,TypeError,KeyError,ZeroDivisionError) as exc:
        print(f'Error: {exc}',file=sys.stderr); return 2
    return 0

if __name__=='__main__': raise SystemExit(main())
