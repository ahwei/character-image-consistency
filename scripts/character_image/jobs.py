import shutil
from pathlib import Path
from .camera import camera_differs
from .common import ID_RE, ROOT, inspect_image, load_json, sha, write_json
from .describe import pose_description, pose_hint
from .group import GROUP_STAGES, check_pass, group_job_roles
from .poses import get_pose

KINDS = ('face', 'clothing', 'body', 'pose', 'fused', 'group', 'final')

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

STAGE_KIND = {**{k: k for k in ROLES}, 'fuse': 'fused', 'group': 'group', 'group-final': 'final'}

def init_workspace(path):
    root=Path(path).expanduser().resolve()
    for k in KINDS: (root/'assets'/k).mkdir(parents=True,exist_ok=True)
    for k in ('jobs','sources','blueprints','outputs'): (root/k).mkdir(parents=True,exist_ok=True)
    return root

POSE_STAGES = ('pose','fuse','final')

SHOTS = {'full': '全身圖', 'medium': '中景圖', 'close': '近景圖'}

FULL_BODY_RULE = '全身入鏡，臉部與鞋履清楚可辨。'

CROPPED_RULE = '臉部五官與髮型細節清楚，與人臉卡是同一個人。'

def aspect_value(aspect):
    w,h=map(int,aspect.split(':')); return w/h

def pose_sketch_meta(path):
    meta=Path(path).with_suffix('.json')
    if not meta.is_file(): return None
    try: data=load_json(meta)
    except ValueError: return None
    return data if isinstance(data,dict) and data.get('type')=='pose_sketch' else None

def prepare(stage,refs,out,body_label='',outfit_details='',face_details='',scene='',props='',style=None,hair='',aspect=None,pose_preset='',camera_sketch=None,shot=None):
    if style is None: style='photoreal' if stage=='final' else 'keep'
    if style not in ('keep','photoreal'): raise ValueError('style must be keep or photoreal')
    if aspect is not None:
        if stage!='final': raise ValueError('--aspect is only supported for the final stage')
        if aspect not in FINAL_ASPECTS: raise ValueError('aspect must be 2:3, 3:2, 16:9, or 1:1')
    if shot is not None and stage!='final': raise ValueError('--shot is only supported for the final stage')
    if shot is not None and shot not in SHOTS: raise ValueError('shot must be full, medium, or close')
    cropped=shot in ('medium','close')
    if cropped and camera_sketch: raise ValueError('--shot medium or close cannot be combined with --camera-sketch')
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
    prompts=load_json(ROOT/'references'/'prompts.json')
    prompt=prompts[template].format(
        aspect_ratio=aspect_ratio,orientation=FINAL_ASPECTS[aspect_ratio],
        pose_hint=pose_hint(pose,stage,bool(sketch and camera_differs(pose,sketch['camera'],sketch.get('viewer')))),
        figure_scale='' if landscape or cropped else '人物在畫面中的大小及',
        framing=prompts['shot_'+shot] if cropped else '保持圖 1 的人物姿勢、相機位置與角度及接觸位置，向兩側擴展畫面以呈現更多場景，不拉伸人物或改變身材比例。' if landscape else '',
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
        if stage=='final' and sketch.get('light_text'): prompt += '\n'+sketch['light_text']
    if cropped: prompt=prompt.replace('人物全身圖','人物'+SHOTS[shot]).replace(FULL_BODY_RULE,CROPPED_RULE)
    job={'schema_version':1,'stage':stage,'output_kind':STAGE_KIND[stage],'aspect_ratio':aspect_ratio,
         'references':images,'prompt':prompt,'props':props,'style':style,'hair':hair,
         'pose_preset':pose['id'] if pose else '','status':'prepared_not_generated'}
    if stage=='final': job['shot']=shot or 'full'
    if sketch:
        job['camera']={'projection':sketch.get('projection','orthographic'),'resolved':sketch['camera'],
            'sketch':camera_source,'camera_text':sketch.get('camera_text',''),'foot_text':sketch.get('foot_text','')}
        for key in ('eye_world_cm','target_world_cm','viewer','head_to_far_foot_ratio','face_visibility'):
            if key in sketch: job['camera'][key]=sketch[key]
        if stage=='final' and sketch.get('light_text'):
            job['camera'].update(light=sketch['light'],light_text=sketch['light_text'])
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
        if not isinstance(stage,str) or stage not in STAGE_KIND:
            raise ValueError(f'Unknown job stage: {stage!r}')
        output_kind=job.get('output_kind')
        if output_kind!=STAGE_KIND[stage]:
            raise ValueError(f'Job output kind for stage {stage!r} must be {STAGE_KIND[stage]!r}, got {output_kind!r}')
        if output_kind!=kind: raise ValueError('Job output kind does not match asset kind')
        roles=group_job_roles(job) if stage in GROUP_STAGES else ROLES[stage]
        refs=job.get('references')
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
        if stage=='group-final': check_pass(job,data['path'])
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
