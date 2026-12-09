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
from pathlib import Path
from PIL import Image, ImageDraw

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
    def __init__(self):
        self.im = Image.new('RGBA',(W*AA,H*AA),(0,0,0,0))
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
    def finish(self): return self.im.resize((W,H),Image.Resampling.LANCZOS)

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

def init_workspace(path):
    root=Path(path).expanduser().resolve()
    for k in KINDS: (root/'assets'/k).mkdir(parents=True,exist_ok=True)
    for k in ('jobs','sources','blueprints','outputs'): (root/k).mkdir(parents=True,exist_ok=True)
    return root

def prepare(stage,refs,out,body_label='',outfit_details='',face_details='',scene='',props='',style=None,hair='',aspect=None):
    if style is None: style='photoreal' if stage=='final' else 'keep'
    if style not in ('keep','photoreal'): raise ValueError('style must be keep or photoreal')
    if aspect is not None:
        if stage!='final': raise ValueError('--aspect is only supported for the final stage')
        if aspect not in FINAL_ASPECTS: raise ValueError('aspect must be 2:3, 3:2, 16:9, or 1:1')
    aspect_ratio=ASPECT[stage] if aspect is None else aspect
    landscape=aspect_ratio in ('3:2','16:9')
    roles=ROLES[stage]
    if len(refs)!=len(roles): raise ValueError(f'{stage} requires {len(roles)} ordered images: {", ".join(roles)}')
    images=[{'index':i+1,'role':r,**inspect_image(p)} for i,(r,p) in enumerate(zip(roles,refs))]
    if len({x['sha256'] for x in images})!=len(images): raise ValueError('Duplicate input images; use distinct reference cards')
    props=props.strip(); hair=hair.strip()
    template='final_keep' if stage=='final' and style=='keep' else stage
    prompt=load_json(ROOT/'references'/'prompts.json')[template].format(
        aspect_ratio=aspect_ratio,orientation=FINAL_ASPECTS[aspect_ratio],
        figure_scale='' if landscape else '人物在畫面中的大小及',
        framing='保持圖 1 的人物姿勢、相機位置與角度及接觸位置，向兩側擴展畫面以呈現更多場景，不拉伸人物或改變身材比例。' if landscape else '',
        body_label=body_label or '以指定身材參考圖為準',outfit_details=outfit_details or '以服裝卡可見單品為準',
        face_details=face_details or '以人臉卡為準',scene=scene or '純白攝影棚、柔光、全身可見',
        props=props or '未指定道具，維持圖 1 的手勢與接觸位置，不另外加入手持道具',
        style='' if style=='keep' else '將圖 1 的人物呈現為寫實成年真人，即使來源是動漫、像素畫、插畫或其他風格化圖像，也要使用真實人體結構、自然皮膚紋理與攝影光線，移除線稿、像素化與風格化陰影。保留身份特徵、眼型、妝容與髮色。',
        hair=f'髮色；將來源髮型替換為「{hair}」' if hair else '自然髮型與髮色',
        accessories='移除原圖環境、眼鏡及非必要飾品；帽子與髮飾只有在髮型描述明確指定時才保留。' if hair else '移除原圖環境、帽子、眼鏡及非必要飾品。')
    job={'schema_version':1,'stage':stage,'output_kind':STAGE_KIND[stage],'aspect_ratio':aspect_ratio,
         'references':images,'prompt':prompt,'props':props,'style':style,'hair':hair,'status':'prepared_not_generated'}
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
    q.add_argument('--aspect',choices=FINAL_ASPECTS,help='Final output aspect ratio (default: 2:3); only supported for the final stage')
    q=sub.add_parser('register',help='Archive model output as a new versioned asset ID'); q.add_argument('--workspace',required=True); q.add_argument('--kind',choices=KINDS,required=True); q.add_argument('--id',required=True); q.add_argument('--file',required=True); q.add_argument('--job')
    a=p.parse_args(argv)
    try:
        if a.command=='init': result=init_workspace(a.workspace)
        elif a.command=='blueprint': result=make_blueprint(load_json(a.spec),a.out)
        elif a.command=='prepare':
            prepare(a.stage,a.image,a.out,a.body_label,a.outfit_details,a.face_details,a.scene,a.props,a.style,a.hair,a.aspect); result=Path(a.out)
        else: result=register(a.workspace,a.kind,a.id,a.file,a.job)
        print(result)
    except (OSError,ValueError,TypeError,KeyError,ZeroDivisionError) as exc:
        print(f'Error: {exc}',file=sys.stderr); return 2
    return 0

if __name__=='__main__': raise SystemExit(main())
