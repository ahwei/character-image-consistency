import math
from pathlib import Path
from PIL import Image, ImageDraw
from .common import sha, write_json

W = H = 1254

FLOOR_Y, PX, AA = 1192, 6.15, 3

DEFAULT = dict(height_cm=164., head_h_cm=23.1, head_w_cm=15.1, head_d_cm=18.3,
    neck_w=9.4, neck_d=10., shoulder_w=37.2, shoulder_d=17., chest_w=29., chest_d=23.,
    waist_w=22.8, waist_d=19., hip_w=33.4, hip_d=24., upper_arm_w=9.4,
    forearm_w=7.2, wrist_w=5.2, hand_w=7.2, thigh_w=16.4, thigh_d=20.,
    knee_w=10.2, knee_d=12., calf_w=10.6, calf_d=13., ankle_w=6.6,
    ankle_d=8., foot_length=23., foot_w=9., waist_pct=.630, hip_pct=.518,
    crotch_pct=.468, knee_pct=.264)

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

FAR_CLAY, FAR_SUIT, MARK, FLOOR, SUPPORT, PROP = '#8A97A5', '#3A434D', '#4F5A67', '#E4E8EC', '#CDD3DA', '#BAC2CC'
