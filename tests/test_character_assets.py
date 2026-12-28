import hashlib
import sys
import json
import math
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageChops, ImageColor

P=Path(__file__).resolve().parents[1]/'scripts'/'character_assets.py'
sys.path.insert(0, str(P.parent))
import character_assets as cli
from character_image import body, common, describe, jobs, mesh, poses, skeleton
from character_image import camera as camera_module, render as render_module, sketches as sketches_module

def pixel_sha(path):
    with Image.open(path) as image: return hashlib.sha256(f'{image.mode}{image.size}'.encode()+image.tobytes()).hexdigest()
POSE_DIRECTORY = P.parents[1] / 'references' / 'poses'

def raw_presets():
    return {pid: pose for file in sorted(POSE_DIRECTORY.glob('*.json'))
            for pid, pose in common.load_json(file).items()}

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def img(self,name,color,size=(200,300)):
        p=self.p/name; Image.new('RGB',size,color).save(p); return p
    def test_blueprint(self):
        for height in (158,164,175,188):
            p=self.p/f'b{height}.png'; body.make_blueprint({'height_cm':height},p)
            j=common.load_json(p.with_suffix('.json'))
            with Image.open(p) as im: self.assertEqual(im.size,(1254,1254))
            self.assertAlmostEqual(j['height_px'],height*6.15)
            self.assertAlmostEqual(j['landmarks_y_px']['top'],1192-height*6.15)
            boxes=j['silhouette_boxes_px']; self.assertEqual(set(boxes),{'front','side','back'})
            self.assertLessEqual(max(b[1] for b in boxes.values())-min(b[1] for b in boxes.values()),1)
            self.assertLessEqual(max(b[3] for b in boxes.values())-min(b[3] for b in boxes.values()),1)
            self.assertEqual(common.sha(p),j['sha256'])
            with self.assertRaises(FileExistsError): body.make_blueprint({'height_cm':height},p)
    def test_invalid_spec(self):
        for s in ({'height_cm':200},{'waist_w':-1},{'head_h_cm':True},{'unknown':1},{'waist_pct':.3}):
            with self.assertRaises(ValueError): body.validate_spec(s)
    def test_order_and_prompts(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        for stage, roles in jobs.ROLES.items():
            out=self.p/f'{stage}.json'
            job=jobs.prepare(stage,paths[:len(roles)],out,body_label='164cm',outfit_details='裙子')
            self.assertEqual(tuple(x['role'] for x in job['references']),roles)
            self.assertEqual([x['index'] for x in job['references']],list(range(1,len(roles)+1)))
            self.assertEqual(job['status'],'prepared_not_generated')
            self.assertEqual(job,common.load_json(out))
        self.assertEqual(jobs.ROLES['final'],('fused_pose_reference','outfit_reference','face_reference'))
    def test_wrong_count_and_duplicate(self):
        p=self.img('a.png','red')
        with self.assertRaises(ValueError): jobs.prepare('final',[p],self.p/'wrong.json')
        with self.assertRaises(ValueError): jobs.prepare('fuse',[p,p],self.p/'duplicate.json')
    def test_face_defaults(self):
        p=self.img('source.png','red')
        expected='生成 2:3 直幅人物身份參考卡。圖 1 是唯一身份來源。保留可見五官、面部輪廓、自然髮型與髮色；正面平視、自然表情、素色白 T 恤、均勻柔光及純白背景。移除原圖環境、帽子、眼鏡及非必要飾品。不美化到改變身份特徵，不擅自補造不可見細節。無字、無浮水印。'
        for name,options in (('default',{}),('keep',{'style':'keep','hair':' '})):
            with self.subTest(name=name):
                out=self.p/f'{name}.json'
                job=jobs.prepare('face',[p],out,**options)
                self.assertEqual(job['style'],'keep')
                self.assertEqual(job['hair'],'')
                self.assertEqual(job['prompt'],expected)
                self.assertEqual(job,common.load_json(out))
    def test_face_photoreal(self):
        p=self.img('source.png','red')
        out=self.p/'face.json'
        job=jobs.prepare('face',[p],out,style='photoreal')
        self.assertEqual(job['style'],'photoreal')
        self.assertEqual(job['hair'],'')
        for phrase in ('寫實成年真人','動漫、像素畫、插畫','真實人體結構','自然皮膚紋理','攝影光線',
                '移除線稿、像素化與風格化陰影','保留身份特徵、眼型、妝容與髮色','自然髮型與髮色'):
            self.assertIn(phrase,job['prompt'])
        self.assertEqual(job,common.load_json(out))
    def test_face_hair_override(self):
        p=self.img('source.png','red')
        for style in ('keep','photoreal'):
            for index,hair in enumerate(('a shoulder-length layered bob','a loose bun with a red ribbon')):
                with self.subTest(style=style,hair=hair):
                    out=self.p/f'{style}-{index}.json'
                    job=jobs.prepare('face',[p],out,style=style,hair=f' {hair} ')
                    self.assertEqual(job['hair'],hair)
                    self.assertEqual(job['style'],style)
                    self.assertIn(f'保留可見五官、面部輪廓、髮色；將來源髮型替換為「{hair}」',job['prompt'])
                    self.assertIn('帽子與髮飾只有在髮型描述明確指定時才保留',job['prompt'])
                    self.assertNotIn('自然髮型與髮色',job['prompt'])
                    self.assertEqual(job,common.load_json(out))
    def test_face_cli_options(self):
        p=self.img('source.png','red'); hair='a shoulder-length layered bob'
        cases=(('default',[],'keep',''),('keep',['--style','keep'],'keep',''),
            ('style',['--style','photoreal'],'photoreal',''),('hair',['--hair',hair],'keep',hair),
            ('both',['--style','photoreal','--hair',hair],'photoreal',hair))
        for name,options,style,expected_hair in cases:
            with self.subTest(name=name):
                out=self.p/f'{name}.json'
                with redirect_stdout(StringIO()):
                    result=cli.main(['prepare','--stage','face','--image',str(p),'--out',str(out),*options])
                self.assertEqual(result,0)
                job=common.load_json(out)
                self.assertEqual(job['style'],style)
                self.assertEqual(job['hair'],expected_hair)
                self.assertEqual('寫實成年真人' in job['prompt'],style=='photoreal')
                if expected_hair: self.assertIn(expected_hair,job['prompt'])
                else: self.assertIn('自然髮型與髮色',job['prompt'])
    def test_invalid_face_style(self):
        p=self.img('source.png','red'); out=self.p/'invalid.json'
        for style in ('invalid','Photoreal',''):
            with self.subTest(style=style):
                with self.assertRaisesRegex(ValueError,'style must be keep or photoreal'):
                    jobs.prepare('face',[p],out,style=style)
                error=StringIO()
                with redirect_stderr(error),self.assertRaises(SystemExit) as exc:
                    cli.main(['prepare','--stage','face','--image',str(p),'--out',str(out),'--style',style])
                self.assertEqual(exc.exception.code,2)
                self.assertIn('invalid choice',error.getvalue())
                self.assertFalse(out.exists())
    def test_final_defaults(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        expected='生成 2:3 直幅真實人物全身圖。圖 1（融合白模）決定姿態、頭部轉向、俯仰、視線方向、相機位置與角度、透視、腳掌落點、身材比例、人物在畫面中的大小及接觸位置。目標體型為「以指定身材參考圖為準」。圖 2（服裝卡）提供衣服、鞋包、飾品、材質和印花。服裝細節為「以服裝卡可見單品為準」。圖 3（人臉卡）只提供可見的臉部特徵和髮型。臉部細節為「以人臉卡為準」。以自然膚質取代灰模材質，移除灰模的關節線與內搭。穿搭須完整，布料依實際材質自然垂墜。若有指定道具，依描述畫出實物，取代白模上的灰色替代物。維持指定的持物手、高度、握法和接觸面，讓手指自然接觸道具並避免穿模。道具與接觸設定為「未指定道具，維持圖 1 的手勢與接觸位置，不另外加入手持道具」。場景為「純白攝影棚、柔光、全身可見」。全身入鏡，臉部與鞋履清楚可辨。無文字、無浮水印。'
        cases=(('default',{}),('photoreal',{'style':'photoreal','aspect':'2:3'}))
        for name,options in cases:
            with self.subTest(name=name):
                out=self.p/f'{name}.json'
                job=jobs.prepare('final',paths,out,**options)
                self.assertEqual(job['style'],'photoreal')
                self.assertEqual(job['aspect_ratio'],'2:3')
                self.assertEqual(job['prompt'],expected)
                self.assertEqual(job,common.load_json(out))
    def test_final_keep(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        out=self.p/'final.json'
        job=jobs.prepare('final',paths,out,style='keep')
        self.assertEqual(job['style'],'keep')
        self.assertTrue(job['prompt'].startswith('生成 2:3 直幅人物全身圖。'))
        for phrase in ('遵循圖 3（人臉卡）的美術風格','插畫、動漫、像素畫或照片','皮膚、頭髮、布料與道具',
                '取代灰模材質','移除灰模的關節線與內搭','取代白模上的灰色替代物'):
            self.assertIn(phrase,job['prompt'])
        for phrase in ('真實人物','自然膚質','布料依實際材質自然垂墜','只提供可見的臉部特徵和髮型'):
            self.assertNotIn(phrase,job['prompt'])
        self.assertEqual(job,common.load_json(out))
    def test_final_shots(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        images=[arg for path in paths for arg in ('--image',str(path))]
        plain=jobs.prepare('final',paths,self.p/'plain.json',aspect='3:2')
        full=jobs.prepare('final',paths,self.p/'full.json',aspect='3:2',shot='full')
        self.assertEqual(plain,full)
        for style in ('keep','photoreal'):
            for shot in ('medium','close'):
                with self.subTest(style=style,shot=shot):
                    out=self.p/f'{style}-{shot}.json'
                    with redirect_stdout(StringIO()):
                        self.assertEqual(cli.main(['prepare','--stage','final',*images,'--out',str(out),'--style',style,'--shot',shot,'--aspect','3:2']),0)
                    job=common.load_json(out)
                    self.assertEqual(job['shot'],shot)
                    self.assertIn(f'人物{jobs.SHOTS[shot]}。',job['prompt'])
                    self.assertIn(jobs.CROPPED_RULE,job['prompt'])
                    for phrase in ('全身圖','全身入鏡','向兩側擴展畫面'): self.assertNotIn(phrase,job['prompt'])
    def test_invalid_shots(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        out=self.p/'invalid.json'
        with self.assertRaisesRegex(ValueError,'only supported for the final stage'): jobs.prepare('face',paths[:1],out,shot='medium')
        with self.assertRaisesRegex(ValueError,'shot must be'): jobs.prepare('final',paths,out,shot='wide')
        with self.assertRaisesRegex(ValueError,'--camera-sketch'):
            jobs.prepare('final',paths,out,shot='close',pose_preset='phone-call',camera_sketch=paths[0])
        self.assertFalse(out.exists())
    def test_final_cli_options(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        images=[arg for path in paths for arg in ('--image',str(path))]
        for style in (None,'photoreal','keep'):
            for aspect,orientation in (('2:3','直幅'),('3:2','橫幅'),('16:9','橫幅'),('1:1','方形')):
                with self.subTest(style=style,aspect=aspect):
                    out=self.p/f'{style}-{aspect.replace(":","-")}.json'
                    options=['--style',style] if style else []
                    with redirect_stdout(StringIO()):
                        result=cli.main(['prepare','--stage','final',*images,'--out',str(out),'--aspect',aspect,*options])
                    self.assertEqual(result,0)
                    job=common.load_json(out)
                    self.assertEqual(job['style'],style or 'photoreal')
                    self.assertEqual(job['aspect_ratio'],aspect)
                    subject='人物' if style=='keep' else '真實人物'
                    self.assertTrue(job['prompt'].startswith(f'生成 {aspect} {orientation}{subject}全身圖。'))
                    if orientation=='橫幅':
                        for phrase in ('保持圖 1 的人物姿勢、相機位置與角度及接觸位置','向兩側擴展畫面以呈現更多場景','不拉伸人物'):
                            self.assertIn(phrase,job['prompt'])
                        self.assertNotIn('人物在畫面中的大小',job['prompt'])
                    if style=='keep':
                        self.assertIn('遵循圖 3（人臉卡）的美術風格',job['prompt'])
                        self.assertNotIn('真實人物',job['prompt'])
                        self.assertNotIn('自然膚質',job['prompt'])
        out=self.p/'default-cli.json'
        with redirect_stdout(StringIO()):
            result=cli.main(['prepare','--stage','final',*images,'--out',str(out)])
        self.assertEqual(result,0)
        self.assertEqual(common.load_json(out)['style'],'photoreal')
        self.assertEqual(common.load_json(out)['aspect_ratio'],'2:3')
    def test_aspect_rejected_for_other_stages(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        for stage in ('face','clothing','body','pose','fuse'):
            for aspect in ('2:3','3:2','16:9','1:1'):
                with self.subTest(stage=stage,aspect=aspect):
                    out=self.p/f'{stage}.json'; refs=paths[:len(jobs.ROLES[stage])]
                    with self.assertRaisesRegex(ValueError,'--aspect is only supported for the final stage'):
                        jobs.prepare(stage,refs,out,aspect=aspect)
                    images=[arg for path in refs for arg in ('--image',str(path))]
                    error=StringIO()
                    with redirect_stderr(error),redirect_stdout(StringIO()):
                        result=cli.main(['prepare','--stage',stage,*images,'--out',str(out),'--aspect',aspect])
                    self.assertEqual(result,2)
                    self.assertEqual(error.getvalue(),'Error: --aspect is only supported for the final stage\n')
                    self.assertFalse(out.exists())
    def test_invalid_final_aspect(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        images=[arg for path in paths for arg in ('--image',str(path))]
        out=self.p/'invalid.json'
        for aspect in ('4:3','3/2',''):
            with self.subTest(aspect=aspect):
                with self.assertRaisesRegex(ValueError,'aspect must be 2:3, 3:2, 16:9, or 1:1'):
                    jobs.prepare('final',paths,out,aspect=aspect)
                error=StringIO()
                with redirect_stderr(error),self.assertRaises(SystemExit) as exc:
                    cli.main(['prepare','--stage','final',*images,'--out',str(out),'--aspect',aspect])
                self.assertEqual(exc.exception.code,2)
                self.assertIn('invalid choice',error.getvalue())
                self.assertFalse(out.exists())
    def test_props_in_pose_fuse_and_final(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        props='右手在下胸前握住直立的白色咖啡杯'
        for stage in ('pose','fuse','final'):
            with self.subTest(stage=stage):
                refs=paths[:len(jobs.ROLES[stage])]
                out=self.p/f'{stage}.json'
                jobs.prepare(stage,refs,out,props=props)
                job=common.load_json(out)
                self.assertEqual(job['props'],props)
                self.assertIn(props,job['prompt'])
                self.assertIn('實物' if stage=='final' else '素灰色',job['prompt'])
                default_job=jobs.prepare(stage,refs,self.p/f'{stage}-default.json',props=' ')
                self.assertEqual(default_job['props'],'')
                self.assertIn('未指定道具',default_job['prompt'])
    def test_register(self):
        p=self.img('source.png','red'); generated=self.img('generated.png','blue'); job=self.p/'job.json'
        jobs.prepare('face',[p],job)
        old_job=common.load_json(job)
        for field in ('props','style','hair'): del old_job[field]
        job.write_text(json.dumps(old_job),encoding='utf-8')
        dst=jobs.register(self.p/'workspace','face','alice-v1',generated,job)
        self.assertEqual(common.sha(generated),common.sha(dst))
        record=common.load_json(dst.parent/'asset.json'); self.assertEqual(record['review_status'],'pending_visual_review')
        self.assertEqual(record['generation_job']['stage'],'face')
        with self.assertRaises(FileExistsError): jobs.register(self.p/'workspace','face','alice-v1',generated,job)
        with self.assertRaises(ValueError): jobs.register(self.p/'workspace','face','../evil',generated,job)
        with self.assertRaisesRegex(ValueError,'Job output kind does not match asset kind'):
            jobs.register(self.p/'workspace','pose','pose-v1',generated,job)
    def test_register_rejects_invalid_job(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        generated=self.img('generated.png','yellow')
        job=jobs.prepare('final',paths,self.p/'job.json')
        first,second,third=job['references']
        cases=(
            ('stage',{'stage':'unknown'},"Unknown job stage: 'unknown'"),
            ('output-kind',{'stage':'fuse'},"Job output kind for stage 'fuse' must be 'fused'"),
            ('count',{'references':[first,second]},"Job stage 'final' requires 3 ordered references"),
            ('index',{'references':[second,first,third]},'Job reference 1 must have index 1, got 2'),
            ('role',{'references':[{**first,'role':second['role']},second,third]},
                "Job reference 1 must have role 'fused_pose_reference'"),
        )
        workspace=self.p/'workspace'
        for name,changes,message in cases:
            with self.subTest(name=name):
                out=self.p/f'{name}.json'
                common.write_json(out,{**job,**changes})
                with self.assertRaisesRegex(ValueError,message):
                    jobs.register(workspace,'final','invalid',generated,out)
                self.assertFalse(workspace.exists())
    def test_reference_change_and_aspect(self):
        p=self.img('source.png','red'); job=self.p/'job.json'; jobs.prepare('face',[p],job)
        wrong=self.img('wrong.png','blue',(200,200)); good=self.img('good.png','blue')
        with self.assertRaisesRegex(ValueError,r'Expected aspect ratio 2:3, got 200 x 200 px \(50\.00% deviation, maximum 5%\)'):
            jobs.register(self.p/'workspace','face','wrong-aspect',wrong,job)
        self.assertTrue(wrong.is_file())
        self.assertFalse((self.p/'workspace').exists())
        tolerated=self.img('tolerated.png','blue',(210,300))
        jobs.register(self.p/'workspace','face','tolerated',tolerated,job)
        self.img('source.png','green')
        with self.assertRaises(ValueError): jobs.register(self.p/'workspace','face','changed',good,job)
    def test_register_landscape_aspects(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        for aspect,size,tolerated_size,too_wide_size in (
                ('3:2',(1536,1024),(1612,1024),(1613,1024)),
                ('16:9',(1536,864),(1612,864),(1613,864))):
            with self.subTest(aspect=aspect):
                name=aspect.replace(':','-'); job_path=self.p/f'{name}.json'
                jobs.prepare('final',paths,job_path,style='keep',aspect=aspect)
                workspace=self.p/name
                portrait=self.img(f'{name}-portrait.png','yellow',size[::-1])
                with self.assertRaisesRegex(ValueError,f'Expected aspect ratio {aspect}, got {size[1]} x {size[0]} px'):
                    jobs.register(workspace,'final','portrait',portrait,job_path)
                self.assertFalse(workspace.exists())
                too_wide=self.img(f'{name}-too-wide.png','yellow',too_wide_size)
                with self.assertRaisesRegex(ValueError,f'Expected aspect ratio {aspect}'):
                    jobs.register(workspace,'final','too-wide',too_wide,job_path)
                self.assertFalse(workspace.exists())
                for asset_id,dimensions in (('exact',size),('tolerated',tolerated_size)):
                    output=self.img(f'{name}-{asset_id}.png','yellow',dimensions)
                    dst=jobs.register(workspace,'final',asset_id,output,job_path)
                    self.assertEqual(common.sha(output),common.sha(dst))
                    record=common.load_json(dst.parent/'asset.json')
                    self.assertEqual(record['generation_job']['aspect_ratio'],aspect)

class PosePresetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)

    def image(self, name, color, size=(200, 300)):
        path = self.p / name
        Image.new('RGB', size, color).save(path)
        return path

    def references(self):
        return [self.image(f'{color}.png', color) for color in ('red', 'green', 'blue')]

    def test_crossing_surfaces_use_local_depth(self):
        surfaces = [([(5, 5, 1/20), (95, 5, 1/100), (5, 95, 1/100)], [(0, 1, 2)], 'red'),
                    ([(5, 5, 1/40), (95, 5, 1/40), (5, 95, 1/40)], [(0, 1, 2)], 'blue')]
        image = mesh.raster_surfaces(surfaces, 100, 100)
        self.assertEqual(image.getpixel((15, 15))[:3], (255, 0, 0))
        self.assertEqual(image.getpixel((75, 15))[:3], (0, 0, 255))

    def test_coincident_surfaces_keep_stable_depth(self):
        points = [(5, 5, .03), (95, 5, .03), (5, 95, .03)]
        image = mesh.raster_surfaces([(points, [(0, 1, 2)], 'red'), (points, [(0, 1, 2)], 'blue')], 100, 100)
        self.assertEqual(image.getpixel((15, 15))[:3], (255, 0, 0))

    def test_all_presets_validate_and_render(self):
        presets = raw_presets()
        dimensions = {'2:3': (1024, 1536), '3:2': (1536, 1024)}
        spec = body.validate_spec({})
        file_ids = []
        for category in poses.POSE_CATEGORIES:
            category_presets = common.load_json(POSE_DIRECTORY / f'{category}.json')
            self.assertTrue(category_presets, f'No presets in {category}.json')
            file_ids.extend(category_presets)
        unique_ids = set(file_ids)
        self.assertGreaterEqual(len(presets), 200)
        self.assertEqual(len(file_ids), len(unique_ids), 'Duplicate pose IDs across category files')
        self.assertEqual(set(poses.load_poses()), unique_ids)
        for preset, data in presets.items():
            with self.subTest(preset=preset):
                pose = poses.validate_pose(preset, data)
                _, _, scene = skeleton.pose_scene(pose, spec)
                self.assertAlmostEqual(scene['ground_cm'], data.get('body', {}).get('airborne_cm', 0))
                path = self.p / f'{preset}.png'
                self.assertEqual(sketches_module.make_pose_sketch(preset, path), path)
                sidecar = common.load_json(path.with_suffix('.json'))
                width, height = dimensions[data['aspect']]
                with Image.open(path) as image:
                    self.assertEqual(image.size, (width, height))
                    image.verify()
                self.assertEqual(sidecar['canvas_px'], [width, height])
                self.assertEqual(sidecar['type'], 'pose_sketch')
                self.assertEqual(sidecar['preset'], preset)
                left, top, right, bottom = sidecar['figure_box_px']
                self.assertTrue(0 < left < right < width)
                self.assertTrue(0 < top < bottom < height)
                self.assertEqual(sidecar['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
                with self.assertRaises(FileExistsError):
                    sketches_module.make_pose_sketch(preset, path)

    def test_pose_scales_with_body_spec(self):
        pose = poses.get_pose('sit-chair')
        short, tall = [skeleton.pose_scene(pose, body.validate_spec({'height_cm': height}))
                       for height in (164, 175)]
        for chain in ('left_arm', 'right_arm', 'left_leg', 'right_leg'):
            with self.subTest(chain=chain):
                lengths = []
                for parts, _, _ in (short, tall):
                    segment = next(part['balls'] for part in parts if part['chain'] == chain)
                    lengths.append(math.dist(segment[0][0], segment[1][0]))
                self.assertGreater(lengths[1], lengths[0])
        self.assertGreater(tall[2]['seat_height_cm'], short[2]['seat_height_cm'])

    def test_seat_height_follows_pelvis_above_sloping_thigh(self):
        pose = poses.validate_pose('test-sloping-seat', {
            'label': 'Perched on a stool',
            'category': 'sitting',
            'aspect': '2:3',
            'support': 'seat',
            'joints': {
                'left_leg': {'raise': 48, 'knee': 48},
                'right_leg': {'raise': 90, 'knee': 125, 'ankle': -35},
            },
            'description': 'Sit on a stool with the left thigh sloping toward the floor.',
        })
        parts, _, scene = skeleton.pose_scene(pose, body.validate_spec({}))
        pelvis_bottom = min(
            point[1] - radius
            for part in parts if part['group'] == 'torso' or part['fill'] == 'shorts'
            for point, radius in part['balls']
        )
        left_thigh = next(part for part in parts if part['chain'] == 'left_leg')
        knee, knee_radius = left_thigh['balls'][-1]
        seat_height = scene['seat_height_cm']
        self.assertAlmostEqual(seat_height, pelvis_bottom, delta=2)
        self.assertGreater(seat_height, knee[1] - knee_radius + 2)

    def test_invalid_presets(self):
        valid = {'label': 'Test pose', 'category': 'standing', 'aspect': '2:3', 'description': 'Stand upright'}
        cases = (
            ('top-level field', 'test-pose', {'unexpected': 1}, 'Unknown fields'),
            ('joint', 'test-pose', {'joints': {'ankle': {}}}, r'Unknown test-pose\.joints fields'),
            ('joint field', 'test-pose', {'joints': {'left_leg': {'roll': 0}}}, r'Unknown test-pose\.left_leg fields'),
            ('knee', 'test-pose', {'joints': {'left_leg': {'knee': 166}}}, r'left_leg\.knee must be'),
            ('aspect', 'test-pose', {'aspect': '1:1'}, 'aspect must be'),
            ('support', 'test-pose', {'support': 'table'}, 'support must be'),
            ('prop shape', 'test-pose', {'props': {'shape': 'cube'}}, r'props\.shape must be'),
            ('ID', '../invalid', {}, 'Invalid pose ID'),
        )
        for name, preset, override, error in cases:
            with self.subTest(case=name):
                with self.assertRaisesRegex(ValueError, error):
                    poses.validate_pose(preset, {**valid, **override})

    def test_duplicate_pose_across_category_files(self):
        pose = raw_presets()['stand-front']
        common.write_json(self.p / 'standing.json', {'stand-front': pose})
        common.write_json(self.p / 'sitting.json', {'stand-front': {**pose, 'category': 'sitting'}})
        with self.assertRaisesRegex(ValueError, r"standing\.json: Duplicate pose ID 'stand-front'.*sitting\.json"):
            poses.load_poses(self.p)

    def test_category_file_mismatch_and_single_file_loading(self):
        pose = raw_presets()['stand-front']
        file = self.p / 'sitting.json'
        common.write_json(file, {'stand-front': pose})
        self.assertEqual(poses.load_poses(file)['stand-front']['category'], 'standing')
        with self.assertRaisesRegex(ValueError, r"sitting\.json: Pose 'stand-front' category 'standing'.*'sitting'"):
            poses.load_poses(self.p)

    def test_category_file_names_and_order(self):
        categories = ('standing', 'walking', 'sitting', 'kneeling', 'prone', 'lying', 'sports', 'sports-props',
                      'fashion', 'daily', 'office', 'interaction', 'dance', 'idol-gesture', 'idol-stage', 'idol-photo', 'idol-offstage')
        self.assertEqual(poses.POSE_CATEGORIES, categories)
        self.assertCountEqual([file.stem for file in POSE_DIRECTORY.glob('*.json')], categories)
        self.assertEqual(list(poses.load_poses()), list(raw_presets()))
        expected = [pid for category in categories for pid in common.load_json(POSE_DIRECTORY / f'{category}.json')]
        self.assertEqual([row.split('\t')[0] for row in poses.list_poses().splitlines()], expected)
        self.assertEqual(poses.get_pose('walk')['category'], 'walking')

    def test_box_prop_validates_and_renders_in_hand_frame(self):
        raw = {**raw_presets()['stand-front'], 'camera': {'yaw': 28, 'pitch': 12},
               'joints': {'left_arm': {'wrist': -30}, 'right_arm': {'wrist': 45}}}
        box = {'shape': 'box', 'description': 'A parcel', 'width_cm': 30, 'height_cm': 24, 'depth_cm': 12}
        spec = body.validate_spec({})
        expected_offsets = sorted((x, y, z) for x in (-15, 15) for y in (-12, 12) for z in (-6, 6))
        for hand in ('left', 'right', 'both'):
            with self.subTest(hand=hand):
                pose = poses.validate_pose('test-box', {**raw, 'props': {**box, 'hand': hand}})
                parts, _, _ = skeleton.pose_scene(pose, spec)
                palms = {side: next(pt['balls'][1][0] for pt in parts
                                    if pt['chain'] == f'{side}_arm' and len(pt['balls']) == 3)
                         for side in ('left', 'right')}
                center = tuple((a + b) / 2 for a, b in zip(*palms.values())) if hand == 'both' else palms[hand]
                inverse = skeleton.rx(-30 if hand == 'left' else 45)
                corners = next(pt['balls'] for pt in parts if pt['group'] == 'prop')
                offsets = sorted(tuple(round(value, 6) for value in skeleton.vec(inverse, skeleton.add(point, skeleton.mul(center, -1))))
                                 for point, _ in corners)
                self.assertEqual(offsets, expected_offsets)
                self.assertTrue(all(radius == 0 for _, radius in corners))
                image, _ = render_module.render_pose(pose, spec)
                self.assertIn(ImageColor.getrgb(body.PROP), [color for _, color in image.getcolors(1 << 16)])

    def test_box_prop_rejects_bad_dimensions(self):
        pose = raw_presets()['stand-front']
        props = {'shape': 'box', 'description': 'A book', 'hand': 'left',
                 'width_cm': 20, 'height_cm': 30, 'depth_cm': 2}
        for field, lo, hi in (('width_cm', 2, 80), ('height_cm', .5, 80), ('depth_cm', .5, 60)):
            for value in (lo - .1, hi + .1, True, '10', math.inf, None):
                with self.subTest(field=field, value=value):
                    invalid = {**props, field: value}
                    if value is None:
                        del invalid[field]
                    with self.assertRaisesRegex(ValueError, rf'props\.{field} must be'):
                        poses.validate_pose('test-box', {**pose, 'props': invalid})
            for value in (lo, hi):
                valid = poses.validate_pose('test-box', {**pose, 'props': {**props, field: value}})
                self.assertEqual(valid['props'][field], value)

    def test_prepare_pose_sketch(self):
        sketch = sketches_module.make_pose_sketch('prone-elbows', self.p / 'sketch.png')
        out = self.p / 'job.json'
        with redirect_stdout(StringIO()):
            result = cli.main(['prepare', '--stage', 'pose', '--image', str(sketch),
                             '--out', str(out), '--pose-preset', 'prone-elbows'])
        self.assertEqual(result, 0)
        job = common.load_json(out)
        self.assertIn('骨架示意', job['prompt'])
        self.assertTrue(job['prompt'].startswith('生成 3:2 橫幅'))
        self.assertEqual(job['aspect_ratio'], '3:2')
        self.assertEqual(job['pose_preset'], 'prone-elbows')

    def test_prepare_rejects_unmatched_or_changed_sketch(self):
        sketch = sketches_module.make_pose_sketch('prone-elbows', self.p / 'sketch.png')
        refs = [sketch]
        out = self.p / 'job.json'
        for preset, error in (('', 'pass --pose-preset prone-elbows'),
                              ('sit-chair', 'does not match --pose-preset')):
            with self.subTest(preset=preset):
                with self.assertRaisesRegex(ValueError, error):
                    jobs.prepare('pose', refs, out, pose_preset=preset)
                self.assertFalse(out.exists())
        with Image.open(sketch) as image:
            image.putpixel((0, 0), (0, 0, 0))
            image.save(sketch)
        with self.assertRaisesRegex(ValueError, 'Pose sketch changed'):
            jobs.prepare('pose', refs, out, pose_preset='prone-elbows')
        self.assertFalse(out.exists())

    def test_prepare_rejects_invalid_preset_option(self):
        refs = self.references()
        cases = (('face', 'stand-front', '--pose-preset is only supported'),
                 ('pose', 'missing-pose', 'Unknown pose preset'))
        for stage, preset, error in cases:
            with self.subTest(stage=stage, preset=preset):
                out = self.p / f'{stage}.json'
                with self.assertRaisesRegex(ValueError, error):
                    jobs.prepare(stage, refs[:len(jobs.ROLES[stage])], out, pose_preset=preset)
                self.assertFalse(out.exists())

    def test_prepare_preset_props(self):
        refs = self.references()
        fallback = poses.get_pose('basketball-shoot')['props']['description']
        explicit = '右手托住一顆排球'
        for stage in ('pose', 'fuse', 'final'):
            for label, props, expected in (('empty', '', fallback), ('explicit', explicit, explicit)):
                with self.subTest(stage=stage, props=label):
                    out = self.p / f'{stage}-{label}.json'
                    job = jobs.prepare(stage, refs[:len(jobs.ROLES[stage])], out, props=props,
                                    pose_preset='basketball-shoot')
                    self.assertEqual(job['props'], expected)
                    self.assertIn(expected, job['prompt'])
                    if props:
                        self.assertNotIn(fallback, job['prompt'])

    def test_prepare_preset_support_by_stage(self):
        refs = self.references()
        for stage, phrase in (('pose', '支撐物以素灰色無扶手方凳表示'),
                              ('fuse', '支撐物以素灰色無扶手方凳表示'),
                              ('final', '依場景畫成實物座椅')):
            with self.subTest(stage=stage):
                job = jobs.prepare(stage, refs[:len(jobs.ROLES[stage])], self.p / f'{stage}.json',
                                pose_preset='sit-chair')
                self.assertIn(phrase, job['prompt'])
                self.assertEqual(job['pose_preset'], 'sit-chair')

    def test_prepare_without_preset_keeps_default_prompts(self):
        refs = self.references()
        for stage in ('pose', 'fuse', 'final'):
            with self.subTest(stage=stage):
                job = jobs.prepare(stage, refs[:len(jobs.ROLES[stage])], self.p / f'{stage}.json')
                self.assertTrue(job['prompt'].startswith('生成 2:3 直幅'))
                self.assertNotIn('姿勢為', job['prompt'])

    def test_final_framing_depends_on_preset_aspect(self):
        refs = self.references()
        cases = (('prone-elbows', None, '3:2', False),
                 ('prone-elbows', '16:9', '16:9', True),
                 ('', '3:2', '3:2', True))
        for index, (preset, aspect, expected, expand) in enumerate(cases):
            with self.subTest(preset=preset, aspect=aspect):
                job = jobs.prepare('final', refs, self.p / f'final-{index}.json',
                                pose_preset=preset, aspect=aspect)
                self.assertEqual(job['aspect_ratio'], expected)
                self.assertEqual('向兩側擴展' in job['prompt'], expand)

    def test_register_landscape_pose_job(self):
        refs = [self.image('pose.png', 'red')]
        job_path = self.p / 'job.json'
        jobs.prepare('pose', refs, job_path, pose_preset='prone-elbows')
        workspace = self.p / 'workspace'
        portrait = self.image('portrait.png', 'yellow', (1024, 1536))
        with self.assertRaisesRegex(ValueError, 'Expected aspect ratio 3:2, got 1024 x 1536 px'):
            jobs.register(workspace, 'pose', 'portrait', portrait, job_path)
        self.assertFalse(workspace.exists())
        landscape = self.image('landscape.png', 'yellow', (1536, 1024))
        registered = jobs.register(workspace, 'pose', 'landscape', landscape, job_path)
        self.assertEqual(common.sha(registered), common.sha(landscape))
        job = common.load_json(registered.parent / 'asset.json')['generation_job']
        self.assertEqual(job['aspect_ratio'], '3:2')
        self.assertEqual(job['pose_preset'], 'prone-elbows')

    def test_pose_cli(self):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(['poses']), 0)
        ids = [line.split('\t')[0] for line in out.getvalue().splitlines()]
        self.assertCountEqual(ids, raw_presets().keys())
        sketch = self.p / 'cli.png'
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main(['pose-sketch', '--preset', 'stand-front', '--out', str(sketch)]), 0)
        self.assertTrue(sketch.is_file())
        self.assertEqual(common.load_json(sketch.with_suffix('.json'))['preset'], 'stand-front')
        error = StringIO()
        missing = self.p / 'missing.png'
        with redirect_stderr(error):
            self.assertEqual(cli.main(['pose-sketch', '--preset', 'missing-pose', '--out', str(missing)]), 2)
        self.assertTrue(error.getvalue().startswith('Error: Unknown pose preset'))
        self.assertFalse(missing.exists())
        self.assertFalse(missing.with_suffix('.json').exists())

    def test_poses_cli_filters_category(self):
        sitting_ids = list(common.load_json(POSE_DIRECTORY / 'sitting.json'))
        walking_ids = list(common.load_json(POSE_DIRECTORY / 'walking.json'))
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(['poses', '--category', 'sitting']), 0)
        rows = [row.split('\t') for row in out.getvalue().splitlines()]
        self.assertEqual([row[0] for row in rows], sitting_ids)
        self.assertTrue(all(row[1] == 'sitting' for row in rows))
        expected = [[pid, 'walking'] for pid in walking_ids] + [[pid, 'sitting'] for pid in sitting_ids]
        for first, second in (('walking', 'sitting'), ('sitting', 'walking')):
            with self.subTest(categories=(first, second)):
                out = StringIO()
                with redirect_stdout(out):
                    self.assertEqual(cli.main(['poses', '--category', first, '--category', second]), 0)
                rows = [row.split('\t') for row in out.getvalue().splitlines()]
                self.assertEqual([row[:2] for row in rows], expected)

    def test_poses_cli_contacts_for_every_preset(self):
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(['poses', '--contacts']), 0)
        rows = [row.split('\t') for row in out.getvalue().splitlines()]
        presets = raw_presets()
        self.assertCountEqual([row[0] for row in rows], presets)
        for pid, *_, contacts in rows:
            with self.subTest(preset=pid):
                groups = ('left_arm', 'right_arm', 'left_leg', 'right_leg', 'torso', 'head')
                expected = set(groups)
                if 'props' in presets[pid]:
                    expected.add('prop')
                if presets[pid].get('support') == 'seat':
                    expected.add('seat')
                values = dict(field.split('=') for field in contacts.split())
                self.assertEqual(set(values), expected)
                self.assertRegex(contacts, r'\btorso=-?\d+\.\d\b')
                self.assertAlmostEqual(min(float(value) for key, value in values.items() if key != 'seat'),
                                       presets[pid].get('body', {}).get('airborne_cm', 0), delta=.05)

    def test_pose_sheet_cli_category_and_no_overwrite(self):
        out = self.p / 'catalog.png'
        args = ['pose-sheet', '--out', str(out), '--category', 'sitting']
        expected_ids = list(common.load_json(POSE_DIRECTORY / 'sitting.json'))
        stdout = StringIO()
        with (patch.object(sketches_module, 'render_pose', wraps=render_module.render_pose) as render,
              patch.object(sketches_module.ImageDraw.ImageDraw, 'text', autospec=True,
                           side_effect=sketches_module.ImageDraw.ImageDraw.text) as labels,
              redirect_stdout(stdout)):
            self.assertEqual(cli.main(args), 0)
        self.assertEqual(stdout.getvalue().strip(), str(out))
        self.assertEqual([call.args[0]['id'] for call in render.call_args_list], expected_ids)
        self.assertEqual([call.args[2] for call in labels.call_args_list], ['sitting', *expected_ids])
        with Image.open(out) as image:
            self.assertEqual(image.format, 'PNG')
            self.assertLessEqual(image.width, 2400)
            image.verify()
        original = common.sha(out)
        error = StringIO()
        with patch.object(sketches_module, 'render_pose') as render, redirect_stderr(error):
            self.assertEqual(cli.main(args), 2)
        render.assert_not_called()
        self.assertIn('Output exists', error.getvalue())
        self.assertEqual(common.sha(out), original)

    def test_pose_sheet_cli_presets_categories_and_body_spec(self):
        out = self.p / 'catalog.jpeg'
        spec = self.p / 'body.json'
        common.write_json(spec, {'height_cm': 175})
        args = ['pose-sheet', '--out', str(out), '--spec', str(spec), '--category', 'sitting',
                '--category', 'standing', '--preset', 'sit-chair', '--preset', 'run',
                '--preset', 'stand-hand-hip', '--preset', 'stand-front']
        with patch.object(sketches_module, 'render_pose', wraps=render_module.render_pose) as render, redirect_stdout(StringIO()):
            self.assertEqual(cli.main(args), 0)
        self.assertEqual([call.args[0]['id'] for call in render.call_args_list],
                         ['stand-front', 'stand-hand-hip', 'sit-chair'])
        self.assertTrue(all(call.args[1]['height_cm'] == 175 for call in render.call_args_list))
        with Image.open(out) as image:
            self.assertEqual(image.format, 'JPEG')
            image.verify()

class FootPositionTests(unittest.TestCase):
    def setUp(self):
        self.spec = body.validate_spec({})

    def feet(self, preset, camera=None):
        pose = poses.get_pose(preset)
        parts, _, info = skeleton.pose_scene(pose, self.spec)
        feet = skeleton.foot_measurements(info)
        return feet, describe.foot_description(pose, self.spec, parts, feet, camera)

    def test_hand_on_hip_exact_foot_sentence(self):
        feet, text = self.feet('stand-hand-hip')
        self.assertEqual(feet['left']['state'], 'flat')
        self.assertEqual(feet['right']['state'], 'toe')
        self.assertAlmostEqual(feet['left']['heel_cm'], .9, delta=.1)
        self.assertAlmostEqual(feet['right']['heel_cm'], 2.9, delta=.1)
        self.assertLessEqual(feet['right']['toe_cm'], 1.5)
        self.assertLess(abs(feet['left']['toe_out_deg']), 20)
        self.assertLess(abs(feet['right']['toe_out_deg']), 20)
        self.assertAlmostEqual(feet['stance_cm'], 24, delta=.5)
        self.assertEqual(feet['weight'], 'left')
        self.assertEqual(text, '腳的位置：左腳整個腳底踩在地上；右腳腳跟抬起約 3 公分，只用前腳掌點地；重心在左腳；兩腳腳踝相距約 24 公分，比肩窄。')

    def test_front_stance_without_weight(self):
        feet, text = self.feet('stand-front')
        self.assertEqual([feet[side]['state'] for side, _ in common.SIDES], ['flat', 'flat'])
        self.assertIsNone(feet['weight'])
        self.assertIn('兩腳腳踝相距約', text)
        self.assertNotIn('重心', text)

    def test_lifted_ballet_foot_omits_toe_direction(self):
        feet, text = self.feet('ballet-arabesque')
        self.assertEqual(feet['right']['state'], 'off')
        self.assertGreater(abs(feet['right']['toe_out_deg']), 170)
        self.assertIn('右腳整隻離地約 73 公分', text)
        self.assertNotIn('腳尖朝', text)

    def test_grounded_geometry_for_every_preset(self):
        for preset, pose in poses.load_poses().items():
            with self.subTest(preset=preset):
                parts, _, info = skeleton.pose_scene(pose, self.spec)
                feet = skeleton.foot_measurements(info)
                for side, _ in common.SIDES:
                    foot = info['foot_geometry'][side]
                    foot_part = next(pt for pt in parts if pt.get('foot') == side)
                    self.assertEqual(foot['ankle'], foot_part['balls'][0][0])
                    self.assertEqual([foot['heel'], foot['toe']], foot_part['balls'][1:])
                    self.assertEqual(foot['sole_normal'], skeleton.vec(foot['rotation'], (0, -1, 0)))
                    self.assertAlmostEqual(feet[side]['sole_down'], -foot['sole_normal'][1])
                    for end in ('heel', 'toe'):
                        point, radius = foot[end]
                        self.assertAlmostEqual(feet[side][end+'_cm'], point[1]-radius)
                    self.assertIn(feet[side]['state'], ('flat', 'toe', 'heel', 'off'))
                ankles = [info['foot_geometry'][side]['ankle'] for side, _ in common.SIDES]
                self.assertAlmostEqual(feet['stance_cm'], math.hypot(ankles[0][0]-ankles[1][0], ankles[0][2]-ankles[1][2]))

    def test_contact_threshold_and_signed_toe_angles(self):
        for heel, toe, state in ((1.5, 1.5, 'flat'), (1.501, 1.5, 'toe'),
                (1.5, 1.501, 'heel'), (1.501, 1.501, 'off')):
            for yaw in (0, 70, -130):
                with self.subTest(state=state, yaw=yaw):
                    rotation = skeleton.ry(yaw)
                    info = {'pelvis_forward': skeleton.vec(rotation, (0, 0, 1)), 'foot_geometry': {}}
                    for side, sign in common.SIDES:
                        info['foot_geometry'][side] = {'heel': (skeleton.vec(rotation, (0, heel+2, 0)), 2),
                            'toe': (skeleton.vec(rotation, (sign*10, toe+2, 10*math.sqrt(3))), 2),
                            'ankle': skeleton.vec(rotation, (sign*12, 8, 0)), 'sole_normal': (0, -1, 0)}
                    feet = skeleton.foot_measurements(info)
                    for side, _ in common.SIDES:
                        self.assertEqual(feet[side]['state'], state)
                        self.assertAlmostEqual(feet[side]['toe_out_deg'], 30)
                    self.assertAlmostEqual(feet['stance_cm'], 24)

    def test_floor_contacts_suppress_text_but_chair_and_jumps_keep_it(self):
        for preset in ('kneel-both', 'kneel-one', 'lie-back', 'prone-elbows', 'hiphop-freeze', 'sit-cross-legged'):
            with self.subTest(preset=preset):
                self.assertEqual(self.feet(preset)[1], '')
        self.assertTrue(self.feet('sit-chair')[1].startswith('腳的位置：'))
        feet, text = self.feet('jump-star')
        self.assertEqual([feet[side]['state'] for side, _ in common.SIDES], ['off', 'off'])
        height = max(1, round(min(feet[side][end+'_cm'] for side, _ in common.SIDES for end in ('heel', 'toe'))))
        self.assertEqual(text, f'腳的位置：雙腳都離地騰空，較低的腳離地約 {height} 公分。')

    def test_sole_direction_and_airborne_contact_override(self):
        pose = poses.get_pose('stand-front')
        parts, _, info = skeleton.pose_scene(pose, self.spec)
        feet = skeleton.foot_measurements(info)
        feet['left']['sole_down'] = .499
        feet['right']['sole_down'] = .499
        self.assertEqual(describe.foot_description(pose, self.spec, parts, feet), '')
        feet['right']['sole_down'] = .5
        text = describe.foot_description(pose, self.spec, parts, feet)
        self.assertNotIn('左腳', text)
        self.assertIn('右腳整個腳底踩在地上', text)
        feet['left'].update(state='off', heel_cm=2, toe_cm=3)
        self.assertIn('左腳整隻離地約 2 公分', describe.foot_description(pose, self.spec, parts, feet))
        contact = skeleton.part([((0, 4, 0), 1)], body.CLAY, 'arm')
        self.assertEqual(describe.foot_description(pose, self.spec, parts+[contact], feet), '')
        flying = {**pose, 'body': {**pose['body'], 'airborne_cm': 1}}
        self.assertTrue(describe.foot_description(flying, self.spec, parts+[contact], feet))
        for group in ('prop', 'support'):
            with self.subTest(group=group):
                contact['group'] = group
                self.assertTrue(describe.foot_description(pose, self.spec, parts+[contact], feet))

    def test_heel_off_toe_direction_and_shoulder_width_wording(self):
        pose = poses.get_pose('stand-front')
        parts, _, info = skeleton.pose_scene(pose, self.spec)
        feet = skeleton.foot_measurements(info)
        feet['left'].update(state='heel', toe_cm=4.4, toe_out_deg=20)
        feet['right'].update(state='off', heel_cm=.4, toe_cm=2, toe_out_deg=-20)
        text = describe.foot_description(pose, self.spec, parts, feet)
        self.assertEqual(text, '腳的位置：左腳只有腳跟著地，腳尖翹起約 4 公分，腳尖朝外約 20°；右腳整隻離地約 1 公分。')
        feet['right'].update(state='toe', heel_cm=2)
        self.assertIn('右腳腳跟抬起約 2 公分，只用前腳掌點地，腳尖朝內約 20°', describe.foot_description(pose, self.spec, parts, feet))
        feet['left'].update(state='flat', toe_out_deg=19.99)
        feet['right'].update(state='toe', toe_out_deg=-19.99)
        for ratio, phrase in ((.849, '比肩窄'), (.85, '約與肩同寬'), (1.15, '約與肩同寬'), (1.151, '比肩寬')):
            with self.subTest(ratio=ratio):
                feet['stance_cm'] = self.spec['shoulder_w']*ratio
                text = describe.foot_description(pose, self.spec, parts, feet)
                self.assertTrue(text.endswith('，'+phrase+'。'))
                self.assertNotIn('腳尖朝', text)

    def test_camera_note_only_for_steep_perspective(self):
        note = '鏡頭的俯仰會讓腳看起來縮短或張開，腳的著地方式與兩腳間距以上面的描述為準。'
        for pitch in (-75, -30, -29.99, 0, 29.99, 30, 75):
            for perspective in (False, True):
                with self.subTest(pitch=pitch, perspective=perspective):
                    camera = {'pitch': pitch, **({'distance_cm': 250} if perspective else {})}
                    text = self.feet('stand-hand-hip', camera)[1]
                    self.assertEqual(note in text, perspective and abs(pitch) >= 30)
                    self.assertEqual(self.feet('kneel-both', camera)[1], '')


class PerspectiveCameraTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.base = Path(cls.tmp.name)
        cls.sketch = sketches_module.make_pose_sketch('prone-elbows', cls.base/'perspective.png',
            camera='yaw=55,pitch=28,roll=-8,distance=110,lens=24', grid=True)
        cls.metadata = common.load_json(cls.sketch.with_suffix('.json'))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.pose, self.spec = poses.get_pose('prone-elbows'), body.validate_spec({})

    def references(self):
        paths = []
        for color in ('red', 'green', 'blue'):
            path = self.p/f'{color}.png'
            Image.new('RGB', (200, 300), color).save(path)
            paths.append(path)
        return paths

    def test_orthographic_png_pixel_identity(self):
        expected = {'stand-front': '2be2ba979795784d182f6683814ae2f5869efa5f8904984b7545e2891aa5041b',
            'sit-chair': '51eb9b7d90c0a113a8d4273906bccde7573aacd3ad2aa8c30f1ddccbed30c4c0',
            'prone-elbows': 'ae0b3260e0c5386d095c7bc66c9888bc1d0cca55c93e98f42ec891a172bc1d4a',
            'lie-back': 'b544b6f0c8fac519c6b496e25b5ef84607100c94b17b0f548e0d43ddf70f5afc'}
        for pid, digest in expected.items():
            with self.subTest(preset=pid):
                path = sketches_module.make_pose_sketch(pid, self.p/f'{pid}.png')
                self.assertEqual(pixel_sha(path), digest)
                metadata = common.load_json(path.with_suffix('.json'))
                self.assertEqual(metadata['projection'], 'orthographic')
                self.assertEqual(metadata['camera'], poses.get_pose(pid)['camera'])
                self.assertNotIn('camera_text', metadata)
                self.assertNotIn('pose_reference', metadata)
                self.assertFalse(path.with_name(path.stem+'-pose-ref.png').exists())

    def test_far_camera_matches_orthographic_silhouette(self):
        pose = poses.get_pose('stand-front')
        ortho, _ = render_module.render_pose(pose, self.spec)
        far, _ = render_module.render_pose(pose, self.spec, {'distance_cm': 2000})
        a, b = [im.convert('L').point(lambda v: 255 if v < 200 else 0) for im in (ortho, far)]
        difference = sum(ImageChops.difference(a, b).tobytes())
        union = sum(ImageChops.lighter(a, b).tobytes())
        self.assertLess(difference/union, .12)

    def test_head_to_far_foot_ratio_grows_when_closer(self):
        ratios = []
        for distance in (2000, 200, 85):
            _, info = render_module.render_pose(self.pose, self.spec, {'distance_cm': distance, 'target': 'head', 'lens_mm': 24})
            ratios.append(info['head_to_far_foot_ratio'])
        self.assertLess(ratios[0], ratios[1])
        self.assertLess(ratios[1], ratios[2])

    def test_viewer_eye_height_and_geometry(self):
        for name, (height, horizontal, _) in camera_module.VIEWERS.items():
            camera = camera_module.resolve_camera(self.pose, self.spec, 'target=head,roll=-8', viewer=name)
            parts, _, info = skeleton.pose_scene(self.pose, self.spec)
            target = camera_module.camera_targets(parts, info)['head']
            self.assertAlmostEqual(target[1]+math.sin(math.radians(camera['pitch']))*camera['distance_cm'], height)
            self.assertAlmostEqual(math.cos(math.radians(camera['pitch']))*camera['distance_cm'], horizontal)
            self.assertEqual(camera['lens_mm'], 24)
            self.assertEqual(camera['yaw'], self.pose['camera']['yaw'])
        self.assertGreater(camera_module.resolve_camera(self.pose, self.spec, viewer='standing')['pitch'], 0)
        self.assertLess(camera_module.resolve_camera(self.pose, self.spec, 'target=head', viewer='lying')['pitch'], 0)
        custom = camera_module.resolve_camera(self.pose, self.spec, 'target=head,lens=50', viewer='lying',
            viewer_distance=120, viewer_yaw=-25, eye_height=30)
        self.assertEqual(custom['yaw'], -25)
        self.assertEqual(custom['lens_mm'], 50)
        self.assertAlmostEqual(custom['distance_cm']*math.cos(math.radians(custom['pitch'])), 120)

    def test_camera_defaults_and_preset_optional_fields(self):
        raw = raw_presets()['prone-elbows']
        camera = {**raw['camera'], 'roll': -7, 'distance_cm': 160, 'lens_mm': 50, 'target': 'pelvis'}
        pose = poses.validate_pose('custom-pose', {**raw, 'camera': camera})
        resolved = camera_module.resolve_camera(pose, self.spec, 'pitch=30,lens=24')
        self.assertEqual(resolved, {**camera, 'pitch': 30, 'lens_mm': 24})
        default = camera_module.resolve_camera(self.pose, self.spec, 'distance=110')
        self.assertEqual((default['roll'], default['lens_mm'], default['target']), (0, 35, 'chest'))
        self.assertNotIn('distance_cm', camera_module.resolve_camera(self.pose, self.spec))

    def test_camera_validation(self):
        for key, bounds in camera_module.CAMERA_RANGES.items():
            for value in (bounds[0]-1, bounds[1]+1, True, float('nan'), float('inf')):
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    camera_module.validate_camera({key: value})
            for value in bounds:
                self.assertEqual(camera_module.validate_camera({key: value})[key], value)
        for value in ('unknown=1', 'yaw=0,yaw=1', 'distance=no', 'target=feet', 'yaw', ''):
            with self.subTest(value=value), self.assertRaises(ValueError): camera_module.parse_camera(value)
        for camera in ([], {'target': 'feet'}, {'unknown': 10}, {'distance_cm': 39}):
            with self.subTest(camera=camera), self.assertRaises(ValueError):
                poses.validate_pose('custom-pose', {**raw_presets()['prone-elbows'], 'camera': camera})

    def test_viewer_camera_conflicts_and_invalid_inputs(self):
        for camera in ('yaw=55', 'pitch=20', 'distance=100'):
            with self.subTest(camera=camera), self.assertRaisesRegex(ValueError, 'conflicts'):
                camera_module.resolve_camera(self.pose, self.spec, camera, viewer='standing')
        for options in ({'viewer_distance': 100}, {'eye_height': 20}, {'viewer_yaw': 5},
                {'viewer': 'unknown'}, {'viewer': 'standing', 'viewer_distance': 0},
                {'viewer': 'standing', 'viewer_distance': float('nan')},
                {'viewer': 'standing', 'eye_height': -1}, {'viewer': 'standing', 'viewer_yaw': 181},
                {'viewer': 'standing', 'viewer_distance': 3000}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                camera_module.resolve_camera(self.pose, self.spec, **options)

    def test_near_clip_refuses_and_names_workable_distance(self):
        pose = poses.get_pose('stand-front')
        camera = camera_module.resolve_camera(pose, self.spec, 'distance=40,pitch=-85,target=head')
        with self.assertRaisesRegex(ValueError, r'minimum workable distance_cm is ([\d.]+) cm') as error:
            render_module.render_pose(pose, self.spec, camera)
        minimum = float(re.search(r'is ([\d.]+) cm', str(error.exception)).group(1))
        _, info = render_module.render_pose(pose, self.spec, {**camera, 'distance_cm': minimum})
        self.assertGreater(info['minimum_body_depth_cm'], 10)
        with self.assertRaises(ValueError):
            sketches_module.make_pose_sketch('stand-front', self.p/'invalid.png', camera=camera)
        self.assertFalse(list(self.p.iterdir()))

    def test_perspective_metadata_and_grid(self):
        data = self.metadata
        for key in ('projection', 'camera', 'eye_world_cm', 'target_world_cm', 'viewer',
                'head_to_far_foot_ratio', 'camera_text', 'minimum_body_depth_cm', 'figure_box_px'):
            self.assertIn(key, data)
        self.assertEqual(data['projection'], 'perspective')
        self.assertEqual(data['camera']['lens_mm'], 24)
        self.assertGreater(data['minimum_body_depth_cm'], 10)
        self.assertEqual(data['sha256'], common.sha(self.sketch))
        distance = math.dist(data['eye_world_cm'], data['target_world_cm'])
        self.assertAlmostEqual(distance, data['camera']['distance_cm'])
        self.assertIn('保留此機位、角度與透視', data['camera_text'])
        self.assertIn('明顯放大', data['camera_text'])
        self.assertEqual(data['camera_text'].count('。'), 1)
        self.assertTrue(data['grid_preview']['human_only'])
        self.assertEqual(data['grid_preview']['spacing_cm'], 25)
        grid = Path(data['grid_preview']['path'])
        self.assertEqual(data['grid_preview']['sha256'], common.sha(grid))
        self.assertNotEqual(common.sha(grid), common.sha(self.sketch))

    def test_grid_preserves_clean_sketch_and_draws_visible_horizon(self):
        path = sketches_module.make_pose_sketch('prone-elbows', self.p/'level.png', camera='distance=150,pitch=0', grid=True)
        metadata = common.load_json(path.with_suffix('.json'))
        self.assertTrue(metadata['horizon_visible'])
        clean, _ = render_module.render_pose(self.pose, self.spec, 'distance=150,pitch=0')
        with Image.open(path) as image: self.assertEqual(image.tobytes(), clean.tobytes())
        ortho = sketches_module.make_pose_sketch('stand-front', self.p/'ortho.png', grid=True)
        self.assertEqual(pixel_sha(ortho), '2be2ba979795784d182f6683814ae2f5869efa5f8904984b7545e2891aa5041b')
        self.assertFalse(common.load_json(ortho.with_suffix('.json'))['horizon_visible'])

    def test_camera_text_viewer_angles_and_foreshortening(self):
        measurements = {'body_groups': {'head': 60, 'torso': 100, 'left_arm': 65, 'right_leg': 140}}
        camera = camera_module.resolve_camera(self.pose, self.spec, 'target=head', viewer='lying')
        text = describe.camera_description(self.pose, camera, measurements, 'lying')
        for phrase in ('玩家趴在地上的第一人稱視角', '低角度仰拍', '24mm', '頭部', '右腿與腳', '明顯縮小'):
            self.assertIn(phrase, text)
        even = {'body_groups': {'head': 100, 'torso': 110}}
        level = describe.camera_description(poses.get_pose('stand-front'),
            camera_module.resolve_camera(poses.get_pose('stand-front'), self.spec, 'yaw=0,pitch=0,distance=100,lens=85'), even)
        self.assertIn('正面', level)
        self.assertIn('接近平視', level)
        self.assertIn('望遠', level)
        self.assertNotIn('明顯放大', level)
        self.assertNotIn('拉平成平視', level)

    def test_camera_text_side_for_steep_and_back_cameras(self):
        stand = poses.get_pose('stand-front')
        even = {'body_groups': {'head': 100, 'torso': 110}}
        def text(camera): return describe.camera_description(stand, camera_module.resolve_camera(stand, self.spec, camera), even)
        high_front = text('yaw=0,pitch=50,distance=200,lens=35')
        self.assertIn('從人物正面的高角度俯拍', high_front)
        self.assertNotIn('側面的', high_front)
        self.assertIn('從人物正上方的高角度俯拍', text('yaw=20,pitch=75,distance=190,lens=24'))
        self.assertIn('從人物正下方的低角度仰拍', text('yaw=0,pitch=-75,distance=190,lens=24'))
        self.assertIn('從人物背面的', text('yaw=180,pitch=40,distance=200,lens=35'))
        self.assertIn('從人物側面的', text('yaw=90,pitch=40,distance=200,lens=35'))

    def test_face_visibility_follows_the_camera(self):
        cases = {'front': ('yaw=0,pitch=8,distance=230,lens=35', 'visible', None),
            'back': ('yaw=180,pitch=8,distance=230,lens=35', 'hidden', '畫面中看不到臉'),
            'side': ('yaw=90,pitch=8,distance=230,lens=35', 'profile', '側面輪廓'),
            'top': ('yaw=0,pitch=75,distance=190,lens=24', 'profile', '主要看到頭頂與額頭')}
        sketches = {}
        for name, (camera, visibility, phrase) in cases.items():
            with self.subTest(name=name):
                sketches[name] = sketches_module.make_pose_sketch('stand-front', self.p/f'face-{name}.png', self.spec, camera=camera)
                data = common.load_json(sketches[name].with_suffix('.json'))
                self.assertEqual(data['face_visibility'], visibility)
                if phrase: self.assertIn(phrase, data['camera_text'])
                else: self.assertNotIn('臉', data['camera_text'])
        self.assertIn('預設機位', common.load_json(sketches['back'].with_suffix('.json'))['camera_text'])
        self.assertIn('不要為了看鏡頭而抬頭、低頭', common.load_json(sketches['top'].with_suffix('.json'))['camera_text'])
        refs = [self.p/f'final-ref-{i}.png' for i in range(3)]
        for i, path in enumerate(refs): Image.new('RGB', (40+i, 60), 'white').save(path)
        for name, kept in (('back', False), ('front', True)):
            with self.subTest(final=name):
                job = jobs.prepare('final', [str(p) for p in refs], self.p/f'final-{name}.json', pose_preset='stand-front',
                    camera_sketch=str(sketches[name]))
                self.assertEqual('臉部與鞋履清楚可辨' in job['prompt'], kept)
                self.assertEqual('不要把臉轉向鏡頭' in job['prompt'], not kept)
                self.assertEqual(job['camera']['face_visibility'], common.load_json(sketches[name].with_suffix('.json'))['face_visibility'])

    def test_prepare_pose_automatically_appends_camera(self):
        job = jobs.prepare('pose', [self.sketch], self.p/'pose.json', pose_preset='prone-elbows')
        self.assertTrue(job['prompt'].endswith(self.metadata['camera_text']))
        self.assertEqual(job['camera']['resolved'], self.metadata['camera'])
        self.assertEqual(job['camera']['sketch']['sha256'], self.metadata['sha256'])
        self.assertEqual(job['camera']['eye_world_cm'], self.metadata['eye_world_cm'])
        self.assert_pose_reference(job, 2)

    def assert_pose_reference(self, job, index, metadata=None, preset='prone-elbows'):
        reference = (metadata or self.metadata)['pose_reference']
        self.assertEqual(len(job['references']), index)
        last = job['references'][-1]
        self.assertEqual(last['index'], index)
        self.assertEqual(last['role'], 'pose_reference_view')
        self.assertEqual({key: last[key] for key in ('path', 'sha256')}, reference)
        self.assertEqual(job['camera']['pose_reference'], last)
        description = '，'.join(part.strip() for part in re.split('[，；。]', poses.get_pose(preset)['description'])
            if part.strip() and '鏡頭' not in part)+'。'
        sentence = f'圖 {index} 是同一姿勢、同一方向但不加透視的平視參考圖，只用來核對姿勢、重心、頭部角度與左右手腳的位置，不決定機位、服裝或臉部；機位與透視以圖 1 為準。'
        self.assertIn(sentence+'\n姿勢真值：'+description, job['prompt'])

    def test_prepare_fuse_final_camera_sketch(self):
        refs = self.references()
        for stage, count in (('fuse', 2), ('final', 3)):
            job = jobs.prepare(stage, refs[:count], self.p/f'{stage}.json',
                pose_preset='prone-elbows', camera_sketch=self.sketch)
            self.assertTrue(job['prompt'].endswith(self.metadata['camera_text']))
            self.assertEqual(job['camera']['resolved'], self.metadata['camera'])
            self.assert_pose_reference(job, count+1)
            self.assertNotIn('骨架示意', job['prompt'])
            plain = jobs.prepare(stage, refs[:count], self.p/f'{stage}-plain.json', pose_preset='prone-elbows')
            self.assertNotIn('camera', plain)
            self.assertNotIn(self.metadata['camera_text'], plain['prompt'])

    def test_prepare_camera_sketch_validation(self):
        refs = self.references()
        for stage, count in (('fuse', 2), ('final', 3)):
            for preset in ('sit-chair', ''):
                with self.subTest(stage=stage, preset=preset), self.assertRaises(ValueError):
                    jobs.prepare(stage, refs[:count], self.p/'invalid.json', pose_preset=preset, camera_sketch=self.sketch)
            changed = self.p/f'{stage}.png'
            changed.write_bytes(self.sketch.read_bytes()+b'changed')
            common.write_json(changed.with_suffix('.json'), self.metadata)
            with self.assertRaisesRegex(ValueError, 'Pose sketch changed'):
                jobs.prepare(stage, refs[:count], self.p/'invalid.json', pose_preset='prone-elbows', camera_sketch=changed)
        with self.assertRaisesRegex(ValueError, 'must be a pose sketch PNG'):
            jobs.prepare('fuse', refs[:2], self.p/'invalid.json', pose_preset='prone-elbows', camera_sketch=refs[0])
        for stage in ('pose', 'face', 'body'):
            with self.assertRaisesRegex(ValueError, 'requires --pose-preset'):
                jobs.prepare(stage, refs[:1], self.p/'invalid.json', pose_preset='prone-elbows' if stage == 'pose' else '', camera_sketch=self.sketch)

    def test_pose_views_files_sheet_and_no_overwrite(self):
        out = self.p/'views'
        sheet = sketches_module.make_pose_views('stand-front', out)
        self.assertEqual(sheet, out/'stand-front-views.png')
        self.assertEqual(len(list(out.iterdir())), 13)
        expected = {'stand-front-pose-ref-yaw0.png', 'stand-front-pose-ref-yawm25.png',
            'stand-front-pose-ref-yawm15.png', 'stand-front-pose-ref-yaw40.png'}
        self.assertEqual({p.name for p in out.glob('*-pose-ref-yaw*.png')}, expected)
        for view in camera_module.POSE_VIEWS:
            png = out/f'stand-front-{view}.png'
            data = common.load_json(png.with_suffix('.json'))
            yaw = str(round(data['camera']['yaw'])).replace('-', 'm')
            reference = out/f'stand-front-pose-ref-yaw{yaw}.png'
            self.assertEqual(data['sha256'], common.sha(png))
            self.assertEqual(data['projection'], 'perspective')
            self.assertEqual(data['pose_reference'], {'path': str(reference.resolve()), 'sha256': common.sha(reference)})
            self.assertEqual([data['measurements']['feet'][side]['state'] for side, _ in common.SIDES], ['flat', 'flat'])
            self.assertIn('兩腳腳踝相距約', data['foot_text'])
            self.assertEqual('鏡頭的俯仰會讓腳看起來縮短或張開' in data['foot_text'], abs(data['camera']['pitch']) >= 30)
            self.assertEqual(data['view'], view)
            self.assertGreater(data['minimum_body_depth_cm'], 10)
            if view == 'floor-level':
                self.assertAlmostEqual(data['eye_world_cm'][1], 20)
                self.assertLess(data['camera']['pitch'], -15)
                self.assertGreater(data['minimum_body_depth_cm'], 40)
        with Image.open(sheet) as image:
            self.assertEqual(image.size, (960, 1520))
        before = {p.name: common.sha(p) for p in out.iterdir()}
        with self.assertRaises(FileExistsError): sketches_module.make_pose_views('stand-front', out)
        self.assertEqual(before, {p.name: common.sha(p) for p in out.iterdir()})

    def test_pose_views_steps_out_for_near_clip(self):
        with patch.dict(camera_module.POSE_VIEWS, {'test-close': (0, -85, 0, 40, 'head')}):
            sketches_module.make_pose_views('stand-front', self.p, views=['test-close'])
        data = common.load_json(self.p/'stand-front-test-close.json')
        self.assertGreater(data['distance_adjustment_cm'], 0)
        self.assertEqual(data['camera']['distance_cm'], 40+data['distance_adjustment_cm'])
        self.assertGreater(data['minimum_body_depth_cm'], 10)

    def test_cli_camera_viewer_prepare_and_views(self):
        out = self.p/'viewer.png'
        with redirect_stdout(StringIO()):
            code = cli.main(['pose-sketch', '--preset', 'prone-elbows', '--spec', str(P.parents[1]/'examples/body_164.json'),
                '--viewer', 'lying', '--viewer-distance', '85', '--viewer-yaw', '20', '--eye-height', '20',
                '--camera', 'target=head,lens=24,roll=3', '--grid', '--out', str(out)])
        self.assertEqual(code, 0)
        data = common.load_json(out.with_suffix('.json'))
        self.assertEqual(data['viewer'], 'lying')
        self.assertEqual(data['camera']['yaw'], 20)
        self.assertAlmostEqual(data['eye_world_cm'][1], 20)
        refs = self.references()
        for stage, count in (('fuse', 2), ('final', 3)):
            argv = ['prepare', '--stage', stage, '--pose-preset', 'prone-elbows', '--camera-sketch', str(out), '--out', str(self.p/f'{stage}.json')]
            argv += [arg for path in refs[:count] for arg in ('--image', str(path))]
            with redirect_stdout(StringIO()): self.assertEqual(cli.main(argv), 0)
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main(['pose-views', '--preset', 'prone-elbows', '--out-dir', str(self.p/'subset'),
                '--view', 'side-level', '--spec', str(P.parents[1]/'examples/body_175.json')]), 0)
        self.assertEqual(len(list((self.p/'subset').iterdir())), 4)

    def test_cli_invalid_camera_and_no_overwrite(self):
        for flags in (['--camera', 'distance=39'], ['--camera', 'bad=1'], ['--viewer', 'standing', '--camera', 'yaw=0'], ['--viewer-distance', '10']):
            with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
                self.assertEqual(cli.main(['pose-sketch', '--preset', 'prone-elbows', '--out', str(self.p/'invalid.png'), *flags]), 2)
            self.assertFalse((self.p/'invalid.png').exists())
        grid = self.p/'blocked-grid.png'; grid.write_bytes(b'existing')
        with self.assertRaises(FileExistsError): sketches_module.make_pose_sketch('prone-elbows', self.p/'blocked.png', grid=True)
        self.assertEqual(grid.read_bytes(), b'existing')
        self.assertFalse((self.p/'blocked.png').exists())

    def test_pose_reference_matches_target_yaw_default_pitch_and_orthographic_spec(self):
        spec = body.validate_spec({'height_cm': 175})
        pose = poses.get_pose('stand-hand-hip')
        for name, default in (('orthographic', pose['camera']),
                ('perspective', {**pose['camera'], 'distance_cm': 300, 'lens_mm': 50, 'roll': 20})):
            reference_camera = {'yaw': -165, 'pitch': default['pitch']}
            expected, _ = render_module.render_pose({**pose, 'camera': reference_camera}, spec)
            with self.subTest(default=name), patch.object(sketches_module, 'get_pose', return_value={**pose, 'camera': default}), patch.object(sketches_module, 'render_pose', wraps=render_module.render_pose) as render:
                sketch = sketches_module.make_pose_sketch('stand-hand-hip', self.p/f'{name}-moved.png', spec,
                    camera='yaw=-165,pitch=45,roll=-10,distance=240,lens=24')
                reference = self.p/f'{name}-moved-pose-ref.png'
                metadata = common.load_json(sketch.with_suffix('.json'))
                self.assertEqual(metadata['pose_reference'], {'path': str(reference.resolve()), 'sha256': common.sha(reference)})
                self.assertEqual(render.call_args.args[0]['camera'], reference_camera)
                with Image.open(reference) as image: self.assertEqual(image.tobytes(), expected.tobytes())

    def test_pose_reference_no_overwrite_and_cleanup(self):
        reference = self.p/'blocked-pose-ref.png'
        reference.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            sketches_module.make_pose_sketch('stand-front', self.p/'blocked.png', camera='distance=250')
        self.assertEqual(list(self.p.iterdir()), [reference])
        with patch.object(sketches_module, 'write_json', side_effect=ValueError('metadata failed')):
            with self.assertRaisesRegex(ValueError, 'metadata failed'):
                sketches_module.make_pose_sketch('stand-front', self.p/'failed.png', camera='distance=250', grid=True)
        self.assertEqual(list(self.p.iterdir()), [reference])

    def test_pose_views_reference_no_overwrite_and_cleanup(self):
        out = self.p/'blocked'; out.mkdir()
        reference = out/'stand-front-pose-ref-yaw40.png'; reference.write_bytes(b'existing')
        with self.assertRaises(FileExistsError): sketches_module.make_pose_views('stand-front', out, views=['side-level'])
        self.assertEqual(list(out.iterdir()), [reference])
        failed = self.p/'failed'
        write_json = common.write_json
        def fail_second(path, data):
            if 'side-level' in str(path): raise ValueError('metadata failed')
            write_json(path, data)
        with patch.object(sketches_module, 'write_json', side_effect=fail_second):
            with self.assertRaisesRegex(ValueError, 'metadata failed'):
                sketches_module.make_pose_views('stand-front', failed, views=['standing-down', 'side-level'])
        self.assertEqual(list(failed.iterdir()), [])

    def test_prepare_rejects_changed_pose_reference(self):
        reference = self.p/'changed-reference.png'
        reference.write_bytes(Path(self.metadata['pose_reference']['path']).read_bytes()+b'changed')
        sketch = self.p/'sketch.png'; sketch.write_bytes(self.sketch.read_bytes())
        common.write_json(sketch.with_suffix('.json'), {**self.metadata,
            'pose_reference': {**self.metadata['pose_reference'], 'path': str(reference)}})
        refs = self.references()
        for stage, count in (('pose', 1), ('fuse', 2), ('final', 3)):
            with self.subTest(stage=stage), self.assertRaisesRegex(ValueError, 'Pose reference changed'):
                jobs.prepare(stage, [sketch] if stage == 'pose' else refs[:count], self.p/f'{stage}.json',
                    pose_preset='prone-elbows', camera_sketch=None if stage == 'pose' else sketch)
            self.assertFalse((self.p/f'{stage}.json').exists())

    def test_register_with_pose_reference(self):
        refs = self.references()
        for stage, count in (('pose', 1), ('fuse', 2), ('final', 3)):
            with self.subTest(stage=stage):
                out = self.p/f'{stage}.json'
                job = jobs.prepare(stage, [self.sketch] if stage == 'pose' else refs[:count], out,
                    pose_preset='prone-elbows', camera_sketch=None if stage == 'pose' else self.sketch)
                generated = self.p/f'{stage}-generated.png'
                Image.new('RGB', (300, 200), 'yellow').save(generated)
                asset = jobs.register(self.p/'workspace', job['output_kind'], stage, generated, out)
                self.assertEqual(common.load_json(asset.parent/'asset.json')['generation_job'], job)

    def test_prepare_accepts_legacy_perspective_metadata(self):
        metadata = {key: value for key, value in self.metadata.items() if key != 'pose_reference'}
        refs = self.references()
        with patch.object(jobs, 'pose_sketch_meta', return_value=metadata):
            for stage, count in (('pose', 1), ('fuse', 2), ('final', 3)):
                with self.subTest(stage=stage):
                    job = jobs.prepare(stage, [self.sketch] if stage == 'pose' else refs[:count],
                        self.p/f'{stage}.json', pose_preset='prone-elbows',
                        camera_sketch=None if stage == 'pose' else self.sketch)
                    self.assertEqual(len(job['references']), count)
                    self.assertNotIn('pose_reference', job['camera'])
                    self.assertNotIn('姿勢真值', job['prompt'])
                    self.assertTrue(job['prompt'].endswith(metadata['camera_text']))

    def test_register_validates_extra_reference(self):
        refs = self.references()
        job = jobs.prepare('final', refs, self.p/'final.json', pose_preset='prone-elbows', camera_sketch=self.sketch)
        generated = self.p/'generated.png'; Image.new('RGB', (300, 200), 'yellow').save(generated)
        last = job['references'][-1]
        for name, changes in (('role', {'role': 'face_reference'}), ('index', {'index': 3}),
                ('sha', {'sha256': '0'*64})):
            changed = {**job, 'references': [*job['references'][:-1], {**last, **changes}]}
            out = self.p/f'invalid-{name}.json'; common.write_json(out, changed)
            with self.subTest(name=name), self.assertRaises(ValueError):
                jobs.register(self.p/'workspace', 'final', name, generated, out)

    def test_prepare_filters_camera_clauses_only_for_moved_camera(self):
        pose = poses.get_pose('stand-hand-hip')
        self.assertIn('鏡頭', pose['description'])
        filtered = '，'.join(part.strip() for part in re.split('[，；。]', pose['description'])
            if part.strip() and '鏡頭' not in part)+'。'
        yaw, pitch = pose['camera']['yaw'], pose['camera']['pitch']
        cases = ((0, 0, None, False), (30, 20, None, False), (31, 0, None, True),
            (0, 21, None, True), (360, 0, None, False), (0, 0, 'standing', True))
        refs = self.references()
        for index, (dy, dp, viewer, moved) in enumerate(cases):
            sketch = {**self.metadata, 'preset': pose['id'], 'viewer': viewer,
                'camera': {**self.metadata['camera'], 'yaw': yaw+dy, 'pitch': pitch+dp}}
            with patch.object(jobs, 'pose_sketch_meta', return_value=sketch):
                for stage, count in (('pose', 1), ('fuse', 2), ('final', 3)):
                    with self.subTest(case=index, stage=stage):
                        job = jobs.prepare(stage, [self.sketch] if stage == 'pose' else refs[:count],
                            self.p/f'{index}-{stage}.json', pose_preset=pose['id'],
                            camera_sketch=None if stage == 'pose' else self.sketch)
                        hint = f'姿勢為「{pose["label"]}」：'+(filtered if moved else pose['description'])
                        self.assertIn(hint, job['prompt'].split('\n')[0])
                        self.assertIn('姿勢真值：'+filtered, job['prompt'])
        plain = jobs.prepare('final', refs, self.p/'plain.json', pose_preset=pose['id'])
        self.assertIn(pose['description'], plain['prompt'])
        self.assertNotIn('姿勢真值', plain['prompt'])

    def test_pose_description_filters_clauses_and_tidy_punctuation(self):
        pose = {**self.pose, 'description': '站穩，頭朝鏡頭；右手叉腰。左腳承重，朝向鏡頭。'}
        self.assertEqual(describe.pose_description(pose, True), '站穩，右手叉腰，左腳承重。')
        self.assertEqual(describe.pose_description(pose), pose['description'])

    def test_foot_metadata_and_prepare_order_for_both_projections(self):
        pose = poses.get_pose('stand-hand-hip')
        truth = '姿勢真值：'+describe.pose_description(pose, True)
        refs = self.references()
        for projection, camera in (('orthographic', 'pitch=75'), ('perspective', 'pitch=75,distance=250')):
            sketch = sketches_module.make_pose_sketch(pose['id'], self.p/f'feet-{projection}.png', camera=camera)
            metadata = common.load_json(sketch.with_suffix('.json'))
            feet = metadata['measurements']['feet']
            self.assertEqual((feet['left']['state'], feet['right']['state'], feet['weight']), ('flat', 'toe', 'left'))
            self.assertAlmostEqual(feet['right']['heel_cm'], 2.9, delta=.1)
            self.assertIn('腳的位置：', metadata['foot_text'])
            self.assertEqual('鏡頭的俯仰會讓腳看起來縮短或張開' in metadata['foot_text'], projection == 'perspective')
            for stage, count in (('pose', 1), ('fuse', 2), ('final', 3)):
                with self.subTest(projection=projection, stage=stage):
                    job = jobs.prepare(stage, [sketch] if stage == 'pose' else refs[:count],
                        self.p/f'feet-{projection}-{stage}.json', pose_preset=pose['id'],
                        camera_sketch=None if stage == 'pose' else sketch)
                    self.assertEqual(job['camera']['foot_text'], metadata['foot_text'])
                    if projection == 'perspective':
                        self.assertIn(truth+'\n'+metadata['foot_text']+'\n'+metadata['camera_text'], job['prompt'])
                        self.assertEqual(job['prompt'].count(metadata['foot_text']), 1)
                    else:
                        self.assertNotIn('腳的位置：', job['prompt'])
                        legacy = {key: value for key, value in metadata.items() if key not in ('measurements', 'foot_text')}
                        with patch.object(jobs, 'pose_sketch_meta', return_value=legacy):
                            previous = jobs.prepare(stage, [sketch] if stage == 'pose' else refs[:count],
                                self.p/f'legacy-{stage}.json', pose_preset=pose['id'],
                                camera_sketch=None if stage == 'pose' else sketch)
                        self.assertEqual(job['prompt'], previous['prompt'])

    def test_legacy_perspective_skips_foot_text_without_pose_truth(self):
        sketch = sketches_module.make_pose_sketch('stand-hand-hip', self.p/'feet-legacy.png', camera='distance=250')
        metadata = common.load_json(sketch.with_suffix('.json'))
        del metadata['pose_reference']
        with patch.object(jobs, 'pose_sketch_meta', return_value=metadata):
            job = jobs.prepare('pose', [sketch], self.p/'feet-legacy-job.json', pose_preset='stand-hand-hip')
        self.assertNotIn('姿勢真值：', job['prompt'])
        self.assertNotIn('腳的位置：', job['prompt'])

    def test_body_axis_and_gaze_follow_geometry(self):
        stand = poses.get_pose('stand-front')
        cases = (('top', 'yaw=0,pitch=75,distance=250', '身體軸線幾乎直指鏡頭', '沒有彎腰前傾、傾身或抬頭看鏡頭'),
            ('floor', 'yaw=0,pitch=-60,distance=250', '身體軸線朝遠離鏡頭的方向向上延伸', '沒有後仰或低頭看鏡頭'),
            ('side', 'yaw=90,pitch=0,distance=250', '臉偏向畫面右側', '視線跟隨頭部方向，不看鏡頭'))
        for name, camera, phrase, rule in cases:
            with self.subTest(camera=name):
                _, info = render_module.render_pose(stand, self.spec, camera)
                text = info['camera_text']
                self.assertIn(phrase, text)
                self.assertIn(rule, text)
                self.assertEqual(text.count('。'), 1)
                self.assertTrue(text.endswith('。'))
        _, front = render_module.render_pose(stand, self.spec, 'yaw=0,pitch=0,distance=250')
        _, back = render_module.render_pose(stand, self.spec, 'yaw=180,pitch=0,distance=250')
        for phrase in ('身體軸線', '頭部朝向畫面', '視線跟隨頭部'):
            self.assertNotIn(phrase, front['camera_text'])
        self.assertNotIn('頭部朝向畫面', back['camera_text'])

    def test_gaze_side_includes_camera_roll_without_screen_vertical(self):
        stand = poses.get_pose('stand-front')
        for roll in (0, 45, -45):
            with self.subTest(roll=roll):
                _, info = render_module.render_pose(stand, self.spec, f'yaw=90,pitch=0,roll={roll},distance=250')
                self.assertIn('頭部保持水平、平視前方，不抬頭也不低頭，臉偏向畫面右側', info['camera_text'])
                self.assertNotRegex(info['camera_text'], r'畫面[左右]?[上下]方')

    def test_world_face_elevation_for_top_floor_and_side_cameras(self):
        stand = poses.get_pose('stand-hand-hip')
        for yaw, pitch in ((15, 75), (15, -50), (90, 0)):
            with self.subTest(yaw=yaw, pitch=pitch):
                _, info = render_module.render_pose(stand, self.spec, f'yaw={yaw},pitch={pitch},distance=250')
                measurements = info['measurements']
                self.assertAlmostEqual(measurements['face_elevation_deg'], -.967, delta=.001)
                self.assertEqual(len(measurements['face_direction_camera']), 3)
                self.assertIn('頭部保持水平、平視前方，不抬頭也不低頭', info['camera_text'])
                self.assertIn('視線跟隨頭部方向，不看鏡頭', info['camera_text'])
                self.assertNotIn('頭部朝向畫面', info['camera_text'])
                self.assertNotRegex(info['camera_text'], r'畫面[左右]?[上下]方')

    def test_gaze_elevation_and_horizontal_side_boundaries(self):
        pose = poses.get_pose('stand-front')
        camera = camera_module.resolve_camera(pose, self.spec, 'distance=250')
        for elevation, tilt in ((-20, '頭部低下約 20°'), (-12, '頭部低下約 12°'),
                (-11.99, '頭部保持水平、平視前方，不抬頭也不低頭'),
                (11.99, '頭部保持水平、平視前方，不抬頭也不低頭'), (12, '頭部抬起約 12°'), (20, '頭部抬起約 20°')):
            for x, side in ((-.351, '左'), (-.35, ''), (.35, ''), (.351, '右')):
                with self.subTest(elevation=elevation, x=x):
                    radians = math.radians(elevation)
                    horizontal = math.cos(radians)
                    measurements = {'body_groups': {'head': 100}, 'face_elevation_deg': elevation,
                        'face_direction_camera': [x*horizontal, math.sin(radians), horizontal*math.sqrt(1-x*x)],
                        'face_visibility': 'visible', 'face_angle_deg': 30}
                    text = describe.camera_description(pose, camera, measurements)
                    phrase = tilt+(f'，臉偏向畫面{side}側' if side else '')+'，視線跟隨頭部方向，不看鏡頭'
                    self.assertIn(phrase, text)
                    for changed in ({'face_angle_deg': 29.99}, {'face_visibility': 'hidden'}):
                        self.assertNotIn('視線跟隨頭部', describe.camera_description(pose, camera, {**measurements, **changed}))

    def test_limb_screen_sides_follow_projected_roots(self):
        stand = poses.get_pose('stand-hand-hip')
        for yaw, right, left in ((-165, '右', '左'), (15, '左', '右'), (90, '', '')):
            with self.subTest(yaw=yaw):
                _, info = render_module.render_pose(stand, self.spec, f'yaw={yaw},pitch=8,distance=250')
                text = info['camera_text']
                if right:
                    self.assertIn(f'畫面左右：她的右手、右腳在畫面{right}側，左手、左腳在畫面{left}側，描述中的左右都是指她自己的左右', text)
                else: self.assertNotIn('畫面左右：', text)

    def test_limb_screen_gap_threshold_and_disagreement(self):
        pose = poses.get_pose('stand-front')
        camera = camera_module.resolve_camera(pose, self.spec, 'distance=250')
        for gaps, shown in (((.04, .04), True), ((-.04, -.04), True),
                ((.0399, .2), False), ((.2, -.2), False), ((0, 0), False)):
            with self.subTest(gaps=gaps):
                text = describe.camera_description(pose, camera, {'body_groups': {'head': 100},
                    'limb_screen_gaps': dict(zip(('shoulders', 'hips'), gaps))})
                self.assertEqual('畫面左右：' in text, shown)

    def test_pose_views_share_reference_only_for_identical_yaw(self):
        views = {'test-back-high': (180, 50, 0, 250, 'chest'), 'test-back-floor': (180, -50, 0, 250, 'chest'),
            'test-front': (0, 0, 0, 250, 'chest')}
        with patch.dict(camera_module.POSE_VIEWS, views), patch.object(sketches_module, 'make_pose_reference', wraps=sketches_module.make_pose_reference) as reference:
            sketches_module.make_pose_views('stand-hand-hip', self.p, views=list(views))
        self.assertEqual(reference.call_count, 2)
        data = [common.load_json(self.p/f'stand-hand-hip-{name}.json') for name in views]
        self.assertEqual(data[0]['pose_reference'], data[1]['pose_reference'])
        self.assertNotEqual(data[0]['pose_reference']['path'], data[2]['pose_reference']['path'])
        self.assertEqual({p.name for p in self.p.glob('*-pose-ref-yaw*.png')},
            {'stand-hand-hip-pose-ref-yawm165.png', 'stand-hand-hip-pose-ref-yaw15.png'})

    def test_body_axis_angle_boundaries(self):
        pose = poses.get_pose('stand-front')
        camera = camera_module.resolve_camera(pose, self.spec, 'distance=250')
        for angle, top, floor in ((40, True, False), (40.1, False, False), (140, False, False), (140.1, False, True)):
            with self.subTest(angle=angle):
                text = describe.camera_description(pose, camera,
                    {'body_groups': {'head': 100, 'torso': 100}, 'body_axis_angle_deg': angle})
                self.assertEqual('身體軸線幾乎直指鏡頭' in text, top)
                self.assertEqual('身體軸線朝遠離鏡頭的方向向上延伸' in text, floor)

if __name__=='__main__': unittest.main()
