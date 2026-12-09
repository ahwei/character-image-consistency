import importlib.util
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from PIL import Image

P=Path(__file__).resolve().parents[1]/'scripts'/'character_assets.py'
spec=importlib.util.spec_from_file_location('character_assets',P)
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.p=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def img(self,name,color,size=(200,300)):
        p=self.p/name; Image.new('RGB',size,color).save(p); return p
    def test_blueprint(self):
        for height in (158,164,175,188):
            p=self.p/f'b{height}.png'; m.make_blueprint({'height_cm':height},p)
            j=m.load_json(p.with_suffix('.json'))
            with Image.open(p) as im: self.assertEqual(im.size,(1254,1254))
            self.assertAlmostEqual(j['height_px'],height*6.15)
            self.assertAlmostEqual(j['landmarks_y_px']['top'],1192-height*6.15)
            boxes=j['silhouette_boxes_px']; self.assertEqual(set(boxes),{'front','side','back'})
            self.assertLessEqual(max(b[1] for b in boxes.values())-min(b[1] for b in boxes.values()),1)
            self.assertLessEqual(max(b[3] for b in boxes.values())-min(b[3] for b in boxes.values()),1)
            self.assertEqual(m.sha(p),j['sha256'])
            with self.assertRaises(FileExistsError): m.make_blueprint({'height_cm':height},p)
    def test_invalid_spec(self):
        for s in ({'height_cm':200},{'waist_w':-1},{'head_h_cm':True},{'unknown':1},{'waist_pct':.3}):
            with self.assertRaises(ValueError): m.validate_spec(s)
    def test_order_and_prompts(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        for stage, roles in m.ROLES.items():
            out=self.p/f'{stage}.json'
            job=m.prepare(stage,paths[:len(roles)],out,body_label='164cm',outfit_details='裙子')
            self.assertEqual(tuple(x['role'] for x in job['references']),roles)
            self.assertEqual([x['index'] for x in job['references']],list(range(1,len(roles)+1)))
            self.assertEqual(job['status'],'prepared_not_generated')
            self.assertEqual(job,m.load_json(out))
        self.assertEqual(m.ROLES['final'],('fused_pose_reference','outfit_reference','face_reference'))
    def test_wrong_count_and_duplicate(self):
        p=self.img('a.png','red')
        with self.assertRaises(ValueError): m.prepare('final',[p],self.p/'wrong.json')
        with self.assertRaises(ValueError): m.prepare('fuse',[p,p],self.p/'duplicate.json')
    def test_face_defaults(self):
        p=self.img('source.png','red')
        expected='生成 2:3 直幅人物身份參考卡。圖 1 是唯一身份來源。保留可見五官、面部輪廓、自然髮型與髮色；正面平視、自然表情、素色白 T 恤、均勻柔光及純白背景。移除原圖環境、帽子、眼鏡及非必要飾品。不美化到改變身份特徵，不擅自補造不可見細節。無字、無浮水印。'
        for name,options in (('default',{}),('keep',{'style':'keep','hair':' '})):
            with self.subTest(name=name):
                out=self.p/f'{name}.json'
                job=m.prepare('face',[p],out,**options)
                self.assertEqual(job['style'],'keep')
                self.assertEqual(job['hair'],'')
                self.assertEqual(job['prompt'],expected)
                self.assertEqual(job,m.load_json(out))
    def test_face_photoreal(self):
        p=self.img('source.png','red')
        out=self.p/'face.json'
        job=m.prepare('face',[p],out,style='photoreal')
        self.assertEqual(job['style'],'photoreal')
        self.assertEqual(job['hair'],'')
        for phrase in ('寫實成年真人','動漫、像素畫、插畫','真實人體結構','自然皮膚紋理','攝影光線',
                '移除線稿、像素化與風格化陰影','保留身份特徵、眼型、妝容與髮色','自然髮型與髮色'):
            self.assertIn(phrase,job['prompt'])
        self.assertEqual(job,m.load_json(out))
    def test_face_hair_override(self):
        p=self.img('source.png','red')
        for style in ('keep','photoreal'):
            for index,hair in enumerate(('a shoulder-length layered bob','a loose bun with a red ribbon')):
                with self.subTest(style=style,hair=hair):
                    out=self.p/f'{style}-{index}.json'
                    job=m.prepare('face',[p],out,style=style,hair=f' {hair} ')
                    self.assertEqual(job['hair'],hair)
                    self.assertEqual(job['style'],style)
                    self.assertIn(f'保留可見五官、面部輪廓、髮色；將來源髮型替換為「{hair}」',job['prompt'])
                    self.assertIn('帽子與髮飾只有在髮型描述明確指定時才保留',job['prompt'])
                    self.assertNotIn('自然髮型與髮色',job['prompt'])
                    self.assertEqual(job,m.load_json(out))
    def test_face_cli_options(self):
        p=self.img('source.png','red'); hair='a shoulder-length layered bob'
        cases=(('default',[],'keep',''),('keep',['--style','keep'],'keep',''),
            ('style',['--style','photoreal'],'photoreal',''),('hair',['--hair',hair],'keep',hair),
            ('both',['--style','photoreal','--hair',hair],'photoreal',hair))
        for name,options,style,expected_hair in cases:
            with self.subTest(name=name):
                out=self.p/f'{name}.json'
                with redirect_stdout(StringIO()):
                    result=m.main(['prepare','--stage','face','--image',str(p),'--out',str(out),*options])
                self.assertEqual(result,0)
                job=m.load_json(out)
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
                    m.prepare('face',[p],out,style=style)
                error=StringIO()
                with redirect_stderr(error),self.assertRaises(SystemExit) as exc:
                    m.main(['prepare','--stage','face','--image',str(p),'--out',str(out),'--style',style])
                self.assertEqual(exc.exception.code,2)
                self.assertIn('invalid choice',error.getvalue())
                self.assertFalse(out.exists())
    def test_props_in_pose_fuse_and_final(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        props='右手在下胸前握住直立的白色咖啡杯'
        for stage in ('pose','fuse','final'):
            with self.subTest(stage=stage):
                refs=paths[:len(m.ROLES[stage])]
                out=self.p/f'{stage}.json'
                m.prepare(stage,refs,out,props=props)
                job=m.load_json(out)
                self.assertEqual(job['props'],props)
                self.assertIn(props,job['prompt'])
                self.assertIn('實物' if stage=='final' else '素灰色',job['prompt'])
                default_job=m.prepare(stage,refs,self.p/f'{stage}-default.json',props=' ')
                self.assertEqual(default_job['props'],'')
                self.assertIn('未指定道具',default_job['prompt'])
    def test_register(self):
        p=self.img('source.png','red'); generated=self.img('generated.png','blue'); job=self.p/'job.json'
        m.prepare('face',[p],job)
        old_job=m.load_json(job)
        for field in ('props','style','hair'): del old_job[field]
        job.write_text(json.dumps(old_job),encoding='utf-8')
        dst=m.register(self.p/'workspace','face','alice-v1',generated,job)
        self.assertEqual(m.sha(generated),m.sha(dst))
        record=m.load_json(dst.parent/'asset.json'); self.assertEqual(record['review_status'],'pending_visual_review')
        self.assertEqual(record['generation_job']['stage'],'face')
        with self.assertRaises(FileExistsError): m.register(self.p/'workspace','face','alice-v1',generated,job)
        with self.assertRaises(ValueError): m.register(self.p/'workspace','face','../evil',generated,job)
        with self.assertRaisesRegex(ValueError,'Job output kind does not match asset kind'):
            m.register(self.p/'workspace','pose','pose-v1',generated,job)
    def test_register_rejects_invalid_job(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        generated=self.img('generated.png','yellow')
        job=m.prepare('final',paths,self.p/'job.json')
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
                m.write_json(out,{**job,**changes})
                with self.assertRaisesRegex(ValueError,message):
                    m.register(workspace,'final','invalid',generated,out)
                self.assertFalse(workspace.exists())
    def test_reference_change_and_aspect(self):
        p=self.img('source.png','red'); job=self.p/'job.json'; m.prepare('face',[p],job)
        wrong=self.img('wrong.png','blue',(200,200)); good=self.img('good.png','blue')
        with self.assertRaisesRegex(ValueError,r'Expected aspect ratio 2:3, got 200 x 200 px \(50\.00% deviation, maximum 5%\)'):
            m.register(self.p/'workspace','face','wrong-aspect',wrong,job)
        self.assertTrue(wrong.is_file())
        self.assertFalse((self.p/'workspace').exists())
        tolerated=self.img('tolerated.png','blue',(210,300))
        m.register(self.p/'workspace','face','tolerated',tolerated,job)
        self.img('source.png','green')
        with self.assertRaises(ValueError): m.register(self.p/'workspace','face','changed',good,job)

if __name__=='__main__': unittest.main()
