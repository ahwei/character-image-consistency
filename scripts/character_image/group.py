import colorsys
import math
import re
from pathlib import Path
from PIL import Image, ImageColor
from .body import CLAY, MARK, SUIT, validate_spec
from .camera import NEAR_CM, camera_basis, camera_targets, parse_camera, validate_camera
from .common import ID_RE, ROOT, inspect_image, load_json, sha, write_json
from .mesh import raster_surfaces, surface_mesh
from .poses import get_pose
from .skeleton import add, ball_center, dot, mat, mul, pose_scene, ry, vec, vector_angle

GROUP_STAGES = ('group', 'group-final')

GROUP_SIZE = (2, 16)

PASS_SIZE = 4

ROW_GAP_CM = 35

GROUP_ASPECTS = {'3:2': (1536, 1024), '16:9': (1536, 864), '1:1': (1024, 1024), '2:3': (1024, 1536)}

GROUP_CAMERA = {'yaw': 0, 'pitch': 4, 'roll': 0, 'distance_cm': 420, 'lens_mm': 50, 'target': 'chest'}

GROUP_FRAMING = {'full': '每個人都全身入鏡。', 'medium': '取景是中景，從大腿中段到頭頂，圖 1 畫面外的腿和腳不要補畫。',
    'close': '取景是近景，從胸口到頭頂，圖 1 畫面外的身體不要補畫。'}

TINTS = (('藍灰色', '#9FB4D6', '#8299BE'), ('橙褐色', '#DDB08A', '#C0946F'), ('綠灰色', '#A9C7A0', '#8CAC83'), ('紫灰色', '#C3ABD4', '#A68DB9'),
    ('粉紅色', '#F2A7BE', '#D98BA3'), ('檸檬黃', '#F0DE7A', '#D4C160'), ('青綠色', '#7FD0C4', '#64B3A7'), ('磚紅色', '#C9695B', '#AB5246'),
    ('天藍色', '#6FBFEF', '#55A3D3'), ('深紫色', '#7D5BA6', '#66478C'), ('草綠色', '#7DB545', '#659A31'), ('鮮橘色', '#F28C38', '#D27325'),
    ('深藍色', '#3F63B5', '#304F97'), ('桃紅色', '#C4247C', '#A01A64'), ('墨綠色', '#2F7D5B', '#236648'), ('咖啡色', '#8A5F3C', '#714C2E'))

PERSON_RANGES = {'x': (-600, 600), 'y': (0, 150), 'z': (-600, 600), 'turn': (-180, 180)}

HEAD_OVERLAP_LIMIT = .25

HEAD_VISIBLE_LIMIT = .7

CHECK_WIDTH, TINT_DISTANCE, TINT_LEFT, TINT_LOST, PERSON_CHANGE, DONE_CHANGE = 256, .09, .5, .4, 30, 45

VIEW_CLAUSE_RE = re.compile(r'鏡頭|朝鏡|畫面|[俯仰側抓微低高斜]拍|拍攝|[俯仰平]視|取景|角度|視角|^從.*看$|^[左右正側斜後前]\S{0,3}[方面側](略|微|接近|近|稍|偏|$)|^(頭|眼|視線|臉|下巴).*前方')

def body_description(pose):
    sentences = []
    for sentence in pose['description'].split('。'):
        clauses = [c for c in sentence.split('，') if c and not VIEW_CLAUSE_RE.search(c)]
        if clauses: sentences.append('，'.join(clauses)+'。')
    return ''.join(sentences)

def parse_person(value):
    out = {}
    for item in value.split(','):
        key, sep, val = item.strip().partition('=')
        if not sep or key not in ('id', 'preset', 'spec', *PERSON_RANGES): raise ValueError(f'Unknown person key or invalid key=value: {item!r}')
        if key in out: raise ValueError(f'Duplicate person key: {key}')
        out[key] = val.strip()
    for key in ('id', 'preset', 'x'):
        if not out.get(key): raise ValueError(f'--person requires {key}')
    if not ID_RE.fullmatch(out['id']): raise ValueError(f'Invalid person id: {out["id"]!r}')
    pose = get_pose(out['preset'])
    person = {'id': out['id'], 'preset': pose['id'], 'spec': validate_spec(load_json(out['spec']) if out.get('spec') else {})}
    for key, (low, high) in PERSON_RANGES.items():
        try: number = float(out.get(key, pose['camera']['yaw'] if key == 'turn' else 0))
        except ValueError: raise ValueError(f'person.{key} must be a number') from None
        if not low <= number <= high: raise ValueError(f'person.{key} must be from {low} to {high}')
        person[key] = number
    return person

def group_size(count):
    if not GROUP_SIZE[0] <= count <= GROUP_SIZE[1]: raise ValueError(f'A group needs {GROUP_SIZE[0]} to {GROUP_SIZE[1]} people')

def place_person(person):
    parts, back, info = pose_scene(get_pose(person['preset']), person['spec'])
    turn = mat(ry(person['turn']))
    pivot, offset = (info['pelvis'][0], 0, info['pelvis'][2]), (person['x'], person['y'], person['z'])
    def move(p): return add(vec(turn, add(p, mul(pivot, -1))), offset)
    placed = [{**pt, 'balls': [(move(p), r) for p, r in pt['balls']]} for pt in parts+[b for b in back if b['group'] != 'shadow']]
    return placed, {**info, 'pelvis': move(info['pelvis']), 'roots': {k: move(p) for k, p in info['roots'].items()}}

def cut_height(parts, info, height, shot):
    if shot == 'medium': return info['pelvis'][1]-.12*height
    if shot == 'close': return camera_targets(parts, info)['chest'][1]-.06*height
    return -math.inf

def merge_meshes(meshes):
    merged = {}
    for vertices, faces, fill, key in meshes:
        points, triangles, _, _ = merged.setdefault(key, ([], [], fill, key))
        start = len(points)
        points.extend(vertices); triangles.extend(tuple(i+start for i in face) for face in faces)
    return list(merged.values())

def head_visibility(canvas, box, colours):
    allowed = {ImageColor.getrgb(c) for c in colours}
    cx, cy, rx, ry_ = (box[0]+box[2])/2, (box[1]+box[3])/2, (box[2]-box[0])*.36, (box[3]-box[1])*.36
    points = [(cx+rx*u*math.cos(a), cy+ry_*u*math.sin(a)) for u in (0, .35, .7, 1) for a in (math.pi*k/8 for k in range(16))]
    inside = [(x, y) for x, y in points if 0 <= x < canvas.width and 0 <= y < canvas.height]
    def matches(pixel): return any(max(abs(p-c) for p, c in zip(pixel, colour)) <= 5 for colour in allowed)
    return sum(matches(canvas.getpixel((int(x), int(y)))) for x, y in inside)/len(points)

def assign_rows(facts):
    order, row = sorted(facts, key=lambda f: f['depth_cm']), 1
    for before, fact in zip([None, *order], order):
        if before and fact['depth_cm']-before['depth_cm'] > ROW_GAP_CM: row += 1
        fact['row'] = row
    for fact in facts: fact['row_from_left'] = 1+sum(f['row'] == fact['row'] and f['screen_x'] < fact['screen_x'] for f in facts)

def render_group(people, camera, aspect, shot):
    scenes = [place_person(person) for person in people]
    for i, (_, a) in enumerate(scenes):
        for j, (_, b) in enumerate(scenes[:i]):
            if math.hypot(a['pelvis'][0]-b['pelvis'][0], a['pelvis'][2]-b['pelvis'][2]) < 30:
                raise ValueError(f'{people[j]["id"]} and {people[i]["id"]} stand less than 30 cm apart; change x or z')
    targets = [camera_targets(parts, info)[camera['target']] for parts, info in scenes]
    target = mul(add(*targets), 1/len(targets))
    right, up, forward = camera_basis(camera)
    eye = add(target, mul(forward, -camera['distance_cm']))
    def view(p):
        rel = add(p, mul(eye, -1))
        return dot(rel, right), dot(rel, up), dot(rel, forward)
    def project(p): return camera['lens_mm']*p[0]/p[2], camera['lens_mm']*p[1]/p[2]
    nearest = min(view(p)[2]-r for parts, _ in scenes for pt in parts for p, r in pt['balls'])
    if nearest <= NEAR_CM: raise ValueError(f'A person crosses the {NEAR_CM} cm near clip; increase camera distance')
    meshes, bounds, heads, facts = [], [], [], []
    for person, (parts, info), (_, clay, far_clay) in zip(people, scenes, TINTS):
        depth = view(info['pelvis'])[2]
        far = {k for k, p in info['roots'].items() if view(p)[2] > depth+2}
        cut = cut_height(parts, info, person['spec']['height_cm'], shot)
        for part in parts:
            points, faces = surface_mesh(part['balls'])
            vertices = [(*project(q), 1/q[2]) for q in map(view, points)]
            fill = (far_clay if part['chain'] in far else clay) if part['fill'] in ('limb', CLAY) else SUIT if part['fill'] == 'shorts' else part['fill']
            meshes.append((vertices, faces, fill, (person['id'], part['chain'] or part['group'], fill)))
            if part['group'] != 'support': bounds.extend(v for v, p in zip(vertices, points) if p[1] >= cut)
            if part['group'] == 'head': heads.append(vertices)
        mark = next(p for p in parts if p['group'] == 'face')['balls']
        face = add(mark[0][0], mul(ball_center(mark[1:3]), -1))
        head = ball_center(next(p for p in parts if p['group'] == 'head')['balls'])
        facts.append({'depth_cm': depth, 'screen_x': project(view(info['pelvis']))[0], 'face_angle_deg': vector_angle(face, add(eye, mul(head, -1))),
            'face_direction_camera': [dot(face, axis) for axis in (right, up, forward)]})
    xs, ys = [p[0] for p in bounds], [p[1] for p in bounds]
    w, h = GROUP_ASPECTS[aspect]
    top, room = (.08, .84) if shot == 'full' else (.07, .93)
    width, height = max(xs)-min(xs), max(ys)-min(ys)
    scale = min(w*.9/width, h*room/height)
    ox = (w-width*scale)/2-min(xs)*scale
    oy = h*top+(h*room-height*scale)/2+max(ys)*scale
    if len(meshes) > 255: meshes = merge_meshes(meshes)
    surfaces = [([((ox+x*scale)*2, (oy-y*scale)*2, z) for x, y, z in vertices], faces, fill) for vertices, faces, fill, _ in meshes]
    layer = raster_surfaces(surfaces, w*2, h*2).resize((w, h), Image.Resampling.LANCZOS)
    canvas = Image.new('RGB', (w, h), 'white')
    canvas.paste(layer, (0, 0), layer.getchannel('A'))
    boxes = [[ox+min(v[0] for v in vs)*scale, oy-max(v[1] for v in vs)*scale, ox+max(v[0] for v in vs)*scale, oy-min(v[1] for v in vs)*scale] for vs in heads]
    for fact, box in zip(facts, boxes): fact['head_box_px'] = [round(v, 1) for v in box]
    for i, a in enumerate(boxes):
        for j, b in enumerate(boxes[:i]):
            shared = max(0, min(a[2], b[2])-max(a[0], b[0]))*max(0, min(a[3], b[3])-max(a[1], b[1]))
            if shared > HEAD_OVERLAP_LIMIT*min((c[2]-c[0])*(c[3]-c[1]) for c in (a, b)):
                raise ValueError(f'The heads of {people[j]["id"]} and {people[i]["id"]} overlap in the picture; change x, z or the camera')
    for person, box, (_, *colours) in zip(people, boxes, TINTS):
        if head_visibility(canvas, box, (*colours, MARK)) < HEAD_VISIBLE_LIMIT:
            raise ValueError(f'The head of {person["id"]} is hidden by someone in front or runs out of the picture; change x, y, z or the camera')
    return canvas, facts

def face_direction(fact):
    side, _, away = fact['face_direction_camera']
    angle, where = math.degrees(math.atan2(abs(side), -away)), '左' if side < 0 else '右'
    if angle < 15: return '臉正對鏡頭，兩隻眼睛都看得到'
    if angle < 60: return f'臉轉向畫面{where}側約 {round(angle/5)*5} 度，是四分之三側臉，兩隻眼睛都看得到，不要畫成正側面'
    if angle < 105: return f'臉朝畫面{where}側，是正側面，只看得到一隻眼睛'
    if angle < 165: return f'臉背向鏡頭並偏向畫面{where}側，看不到眼睛'
    return '臉背對鏡頭，只看得到後腦'

def make_group_sketch(people, out, aspect='3:2', shot='full', camera=None):
    people, out = [parse_person(p) if isinstance(p, str) else p for p in people], Path(out)
    group_size(len(people))
    if len({p['id'] for p in people}) != len(people): raise ValueError('Person ids must be distinct')
    if out.suffix.lower() != '.png': raise ValueError('Group sketch output must be .png')
    if aspect not in GROUP_ASPECTS: raise ValueError('aspect must be 2:3, 3:2, 16:9, or 1:1')
    if shot not in GROUP_FRAMING: raise ValueError('shot must be full, medium, or close')
    meta = out.with_suffix('.json')
    if any(p.exists() or p.is_symlink() for p in (out, meta)): raise FileExistsError(f'Output or metadata exists: {out}')
    camera = validate_camera({**GROUP_CAMERA, **parse_camera(camera)})
    image, facts = render_group(people, camera, aspect, shot)
    assign_rows(facts)
    order = sorted(range(len(people)), key=lambda i: facts[i]['screen_x'])
    depth = sorted(range(len(people)), key=lambda i: facts[i]['depth_cm'])
    records = [{**person, **fact, 'colour': TINTS[i][0], 'from_left': order.index(i)+1, 'from_camera': depth.index(i)+1,
        'face_text': face_direction(fact)} for i, (person, fact) in enumerate(zip(people, facts))]
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with out.open('xb') as f: image.save(f, format='PNG')
        write_json(meta, {'type': 'group_sketch', 'aspect_ratio': aspect, 'canvas_px': list(image.size), 'shot': shot,
            'camera': camera, 'people': records, 'sha256': sha(out)})
    except Exception:
        out.unlink(missing_ok=True)
        raise
    return out

def load_group_sketch(path):
    source = inspect_image(path)
    meta = Path(source['path']).with_suffix('.json')
    data = load_json(meta) if meta.is_file() else None
    if source['format'] != 'PNG' or not isinstance(data, dict) or data.get('type') != 'group_sketch':
        raise ValueError('Expected a group sketch PNG with its metadata; draw it with group-sketch')
    if data.get('sha256') != source['sha256']: raise ValueError('Group sketch changed since it was drawn; redraw it with group-sketch')
    return source, data

def group_roles(stage, count):
    if stage == 'group': return ('group_layout', *(f'person_{i}_fused_reference' for i in range(1, count+1)))
    return ('group_reference', *(f'person_{i}_dressed_reference' for i in range(1, count+1)))

def group_job_roles(job):
    data = job.get('group')
    people = data.get('people') if isinstance(data, dict) else None
    if not isinstance(people, list) or not isinstance(data.get('references_for'), list): raise ValueError('Group job is missing its people')
    group_size(len(people))
    if not set(data['references_for']) <= {p['id'] for p in people}: raise ValueError('Group job references an unknown person')
    return group_roles(job['stage'], len(data['references_for']))

def split_ids(value, people, option):
    ids = [v.strip() for v in value.split(',') if v.strip()] if value else []
    unknown = set(ids)-{p['id'] for p in people}
    if unknown: raise ValueError(f'{option} names unknown people: {", ".join(sorted(unknown))}')
    if len(set(ids)) != len(ids): raise ValueError(f'{option} repeats a person')
    return ids

def parse_notes(values, people):
    notes = {}
    for value in values or ():
        key, sep, text = value.partition('=')
        key, text = key.strip(), text.strip()
        if not sep or not text: raise ValueError(f'--person-notes must be id=text: {value!r}')
        if key not in {p['id'] for p in people}: raise ValueError(f'--person-notes names an unknown person: {key}')
        if key in notes: raise ValueError(f'Duplicate --person-notes for {key}')
        notes[key] = text
    return notes

def person_place(person, people):
    count, rows = len(people), max((p or {}).get('row', 1) for p in people)
    if count > PASS_SIZE and rows > 1:
        name = {1: '最前排（畫面最下方、離鏡頭最近）', rows: '最後排（畫面最上方、離鏡頭最遠）'}.get(person['row'], '中排' if rows == 3 else f'由前往後第 {person["row"]} 排')
        width, height = person['canvas_px']; left, top, right, bottom = person['head_box_px']
        return f'{person["colour"]}人台，{name}左起第 {person["row_from_left"]} 位，頭部約在畫面橫向 {round((left+right)/2/width*100)}%、縱向 {round((top+bottom)/2/height*100)}%'
    depth = {1: '離鏡頭最近', count: '離鏡頭最遠'}.get(person['from_camera'], f'由近到遠第 {person["from_camera"]} 位')
    return f'左起第 {person["from_left"]} 位、{person["colour"]}人台、{depth}'

def prepare_group(stage, refs, out, sketch_path=None, notes=None, scene='', style=None, dress='', done='', group_image=None):
    if stage not in GROUP_STAGES: raise ValueError(f'Unknown group stage: {stage}')
    if style is None: style = 'photoreal' if stage == 'group-final' else 'keep'
    if style not in ('keep', 'photoreal'): raise ValueError('style must be keep or photoreal')
    if stage == 'group' and sketch_path: raise ValueError('The group stage takes the group sketch as image 1; --group-sketch is only for group-final')
    if stage == 'group' and (dress or done): raise ValueError('--dress and --done are only for group-final')
    if stage == 'group-final' and not sketch_path: raise ValueError('group-final requires --group-sketch')
    if not refs: raise ValueError(f'{stage} requires images')
    source, sketch = load_group_sketch(sketch_path or refs[0])
    people = [{**p, 'canvas_px': sketch['canvas_px']} for p in sketch['people']]; group_size(len(people))
    by_id = {p['id']: p for p in people}
    dress, done = split_ids(dress, people, '--dress'), split_ids(done, people, '--done')
    if stage == 'group': ids = [] if len(refs) == 1 else list(by_id)
    else:
        ids = dress or [p for p in by_id if p not in done]
        if set(ids) & set(done): raise ValueError('--dress and --done must name different people')
    if len(ids) > PASS_SIZE:
        raise ValueError(f'One picture takes at most {PASS_SIZE} people cards; '+('pass only the sketch' if stage == 'group' else 'name up to four people with --dress and repeat with --done'))
    roles = group_roles(stage, len(ids))
    if len(refs) != len(roles): raise ValueError(f'{stage} requires {len(roles)} ordered images: {", ".join(roles)} (people: {", ".join(ids)})')
    images = [{'index': i, 'role': role, **inspect_image(path)} for i, (role, path) in enumerate(zip(roles, refs), 1)]
    if len({x['sha256'] for x in images}) != len(images): raise ValueError('Duplicate input images; use distinct reference cards')
    notes, lines = parse_notes(notes, people), []
    for person in people if stage == 'group' else [by_id[k] for k in ids]:
        pose, place = get_pose(person['preset']), person_place(person, people)
        image = ids.index(person['id'])+2 if person['id'] in ids else None
        if stage == 'group': line = f'{person["id"]}：{place}'+(f'，參考圖 {image}' if image else '')+f'。{person["face_text"]}。{body_description(pose)}'
        else: line = f'{person["id"]}：{place}。臉、髮型、髮飾、眼鏡和服裝只看圖 {image}。{person["face_text"]}。'
        if pose['props']: line += f'道具：{pose["props"]["description"]}'
        elif stage == 'group-final': line += '手上不拿東西。'
        if person['id'] in notes: line += f'補充：{notes[person["id"]]}'
        lines.append(line)
    if done and not group_image: raise ValueError('--done requires --group-image, the group mannequin picture of the first pass')
    if group_image and not done: raise ValueError('--group-image is only for later passes with --done')
    mannequin = inspect_image(group_image) if group_image else images[0] if stage == 'group-final' else None
    waiting = [p for p in people if stage == 'group-final' and p['id'] not in (*ids, *done)]
    prompts = load_json(ROOT/'references'/'prompts.json')
    aspect, count = sketch['aspect_ratio'], len(people)
    template = stage.replace('-', '_')+('_next' if done else '')
    prompt = prompts[template].format(aspect_ratio=aspect, orientation={'2:3': '直幅', '1:1': '方形'}.get(aspect, '橫幅'),
        count=count, dressing=len(ids), framing=GROUP_FRAMING[sketch['shot']], people='\n'.join(lines), scene=scene.strip() or '純白攝影棚、柔光',
        cards=prompts['group_cards'] if ids else '每個人：', style=prompts['group_style_'+style],
        waiting=prompts['group_waiting'].format(people='；'.join(person_place(p, people) for p in waiting)) if waiting else '')
    job = {'schema_version': 1, 'stage': stage, 'output_kind': 'group' if stage == 'group' else 'final', 'aspect_ratio': aspect,
        'references': images, 'prompt': prompt, 'style': style, 'status': 'prepared_not_generated',
        'group': {'sketch': source, 'shot': sketch['shot'], 'camera': sketch['camera'], 'notes': notes, 'references_for': ids, 'done': done, 'mannequin': mannequin and {k: mannequin[k] for k in ('path', 'sha256')},
            'waiting': [p['id'] for p in waiting], 'people': [{k: p[k] for k in ('id', 'preset', 'colour', 'from_left', 'from_camera', 'row', 'row_from_left', 'face_text', 'head_box_px', 'canvas_px')} for p in people]}}
    write_json(out, job)
    return job

def hsv(pixel): return colorsys.rgb_to_hsv(*(v/255 for v in pixel))

def small_image(path, size=None):
    with Image.open(path) as image: return image.convert('RGB').resize(size or (CHECK_WIDTH, round(CHECK_WIDTH*image.height/image.width)), Image.Resampling.BOX)

def nearest_tint(pixel, tints):
    if not tints: return None
    h, s, v = hsv(pixel)
    def distance(colour): return (4*min(abs(h-colour[0]), 1-abs(h-colour[0])))**2+(s-colour[1])**2+(.8*(v-colour[2]))**2
    name, best = min(((name, distance(colour)) for name, colour in tints), key=lambda t: t[1])
    return name if best < TINT_DISTANCE else None

def measure_pass(job, output):
    data = job['group']
    if not data.get('mannequin'): raise ValueError('Group job is missing its mannequin picture')
    if sha(data['mannequin']['path']) != data['mannequin']['sha256']: raise ValueError('The group mannequin picture changed since preparation')
    colours = {name: hsv(ImageColor.getrgb(clay)) for name, clay, _ in TINTS}
    tints = [(p['id'], colours[p['colour']]) for p in data['people']]
    base = small_image(data['mannequin']['path'])
    after, before = (small_image(path, base.size) for path in (output, job['references'][0]['path']))
    width, height = base.size
    columns = {}
    for p in data['people']:
        left, _, right, _ = (v*width/p['canvas_px'][0] for v in p['head_box_px'])
        columns[p['id']] = (left-2*(right-left), right+2*(right-left))
    blurred = [image.resize((width//2, height//2), Image.Resampling.BOX).load() for image in (after, before)]
    masks, pixels, new = {p['id']: [] for p in data['people']}, base.load(), after.load()
    for y in range(height):
        for x in range(width):
            name = nearest_tint(pixels[x, y], [t for t in tints if columns[t[0]][0] <= x <= columns[t[0]][1]])
            if name: masks[name].append((x, y))
    out = {}
    for name, mask in masks.items():
        if not mask: raise ValueError(f'{name} is missing from the group mannequin picture')
        cells = [(min(x//2, width//2-1), min(y//2, height//2-1)) for x, y in mask]
        out[name] = (sum(nearest_tint(new[p], tints) == name for p in mask)/len(mask),
            sum(abs(a-b) for c in cells for a, b in zip(blurred[0][c], blurred[1][c]))/len(cells)/3)
    return out

def check_pass(job, output):
    data, problems = job['group'], []
    for name, (left, change) in measure_pass(job, output).items():
        if name in data['references_for']: bad = 'was not dressed' if change < PERSON_CHANGE or left > TINT_LEFT else None
        elif name in data['waiting']: bad = 'was dressed too early' if change > PERSON_CHANGE and left < TINT_LOST else None
        else: bad = 'was finished but drawn again differently' if change > DONE_CHANGE else None
        if bad: problems.append(f'{name} {bad} (change {change:.0f}, mannequin colour left {left:.0%})')
    if problems: raise ValueError('Dressing pass failed: '+'; '.join(problems)+'. Draw this pass again')
