import math
from .body import CLAY, FLOOR, MARK, PROP, SUIT, SUPPORT
from .common import SIDES

def ball_center(balls):
    return tuple(sum(p[i] for p, _ in balls)/len(balls) for i in range(3))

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

def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])

def vector_angle(a, b):
    cosine = dot(a, b)/math.sqrt(dot(a, a)*dot(b, b))
    return math.degrees(math.acos(max(-1, min(1, cosine))))
