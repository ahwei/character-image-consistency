import math
import re
from .camera import VIEWERS, camera_basis, camera_differs
from .common import SIDES
from .skeleton import dot, mat, mul, rx, ry, rz, vec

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

SUPPORT_TEXT = {
    'seat': ('支撐物以素灰色無扶手方凳表示，保留凳面高度與臀部接觸面。','將圖 1 的灰色方凳依場景畫成實物座椅，保持座面高度與臀部接觸面。'),
    'wall': ('身後以素灰色平面表示牆面，保留身體與牆面的接觸位置。','將圖 1 的灰色平面依場景畫成實物牆面，保持身體與牆面的接觸位置。'),
    'mat': ('地面以素灰色薄墊表示，保留身體與墊子的接觸位置。','將圖 1 的灰色薄墊依場景畫成瑜伽墊或運動墊，保持身體與墊子的接觸位置。'),
}

def pose_description(pose,filter_camera=False):
    if not filter_camera: return pose['description']
    clauses = [part.strip() for part in re.split('[，；。]', pose['description']) if part.strip() and '鏡頭' not in part]
    return '，'.join(clauses)+'。' if clauses else ''

def pose_hint(pose,stage,filter_camera=False):
    if not pose: return ''
    return f'姿勢為「{pose["label"]}」：{pose_description(pose,filter_camera)}'+SUPPORT_TEXT.get(pose['support'],('',''))[stage=='final']
