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
    def test_final_defaults(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        expected='生成 2:3 直幅真實人物全身圖。圖 1（融合白模）決定姿態、頭部轉向、俯仰、視線方向、相機位置與角度、透視、腳掌落點、身材比例、人物在畫面中的大小及接觸位置。目標體型為「以指定身材參考圖為準」。圖 2（服裝卡）提供衣服、鞋包、飾品、材質和印花。服裝細節為「以服裝卡可見單品為準」。圖 3（人臉卡）只提供可見的臉部特徵和髮型。臉部細節為「以人臉卡為準」。以自然膚質取代灰模材質，移除灰模的關節線與內搭。穿搭須完整，布料依實際材質自然垂墜。若有指定道具，依描述畫出實物，取代白模上的灰色替代物。維持指定的持物手、高度、握法和接觸面，讓手指自然接觸道具並避免穿模。道具與接觸設定為「未指定道具，維持圖 1 的手勢與接觸位置，不另外加入手持道具」。場景為「純白攝影棚、柔光、全身可見」。全身入鏡，臉部與鞋履清楚可辨。無文字、無浮水印。'
        cases=(('default',{}),('photoreal',{'style':'photoreal','aspect':'2:3'}))
        for name,options in cases:
            with self.subTest(name=name):
                out=self.p/f'{name}.json'
                job=m.prepare('final',paths,out,**options)
                self.assertEqual(job['style'],'photoreal')
                self.assertEqual(job['aspect_ratio'],'2:3')
                self.assertEqual(job['prompt'],expected)
                self.assertEqual(job,m.load_json(out))
    def test_final_keep(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        out=self.p/'final.json'
        job=m.prepare('final',paths,out,style='keep')
        self.assertEqual(job['style'],'keep')
        self.assertTrue(job['prompt'].startswith('生成 2:3 直幅人物全身圖。'))
        for phrase in ('遵循圖 3（人臉卡）的美術風格','插畫、動漫、像素畫或照片','皮膚、頭髮、布料與道具',
                '取代灰模材質','移除灰模的關節線與內搭','取代白模上的灰色替代物'):
            self.assertIn(phrase,job['prompt'])
        for phrase in ('真實人物','自然膚質','布料依實際材質自然垂墜','只提供可見的臉部特徵和髮型'):
            self.assertNotIn(phrase,job['prompt'])
        self.assertEqual(job,m.load_json(out))
    def test_final_cli_options(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        images=[arg for path in paths for arg in ('--image',str(path))]
        for style in (None,'photoreal','keep'):
            for aspect,orientation in (('2:3','直幅'),('3:2','橫幅'),('16:9','橫幅'),('1:1','方形')):
                with self.subTest(style=style,aspect=aspect):
                    out=self.p/f'{style}-{aspect.replace(":","-")}.json'
                    options=['--style',style] if style else []
                    with redirect_stdout(StringIO()):
                        result=m.main(['prepare','--stage','final',*images,'--out',str(out),'--aspect',aspect,*options])
                    self.assertEqual(result,0)
                    job=m.load_json(out)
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
            result=m.main(['prepare','--stage','final',*images,'--out',str(out)])
        self.assertEqual(result,0)
        self.assertEqual(m.load_json(out)['style'],'photoreal')
        self.assertEqual(m.load_json(out)['aspect_ratio'],'2:3')
    def test_aspect_rejected_for_other_stages(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        for stage in ('face','clothing','body','pose','fuse'):
            for aspect in ('2:3','3:2','16:9','1:1'):
                with self.subTest(stage=stage,aspect=aspect):
                    out=self.p/f'{stage}.json'; refs=paths[:len(m.ROLES[stage])]
                    with self.assertRaisesRegex(ValueError,'--aspect is only supported for the final stage'):
                        m.prepare(stage,refs,out,aspect=aspect)
                    images=[arg for path in refs for arg in ('--image',str(path))]
                    error=StringIO()
                    with redirect_stderr(error),redirect_stdout(StringIO()):
                        result=m.main(['prepare','--stage',stage,*images,'--out',str(out),'--aspect',aspect])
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
                    m.prepare('final',paths,out,aspect=aspect)
                error=StringIO()
                with redirect_stderr(error),self.assertRaises(SystemExit) as exc:
                    m.main(['prepare','--stage','final',*images,'--out',str(out),'--aspect',aspect])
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
    def test_register_landscape_aspects(self):
        paths=[self.img(f'{i}.png',c) for i,c in enumerate(('red','green','blue'))]
        for aspect,size,tolerated_size,too_wide_size in (
                ('3:2',(1536,1024),(1612,1024),(1613,1024)),
                ('16:9',(1536,864),(1612,864),(1613,864))):
            with self.subTest(aspect=aspect):
                name=aspect.replace(':','-'); job_path=self.p/f'{name}.json'
                m.prepare('final',paths,job_path,style='keep',aspect=aspect)
                workspace=self.p/name
                portrait=self.img(f'{name}-portrait.png','yellow',size[::-1])
                with self.assertRaisesRegex(ValueError,f'Expected aspect ratio {aspect}, got {size[1]} x {size[0]} px'):
                    m.register(workspace,'final','portrait',portrait,job_path)
                self.assertFalse(workspace.exists())
                too_wide=self.img(f'{name}-too-wide.png','yellow',too_wide_size)
                with self.assertRaisesRegex(ValueError,f'Expected aspect ratio {aspect}'):
                    m.register(workspace,'final','too-wide',too_wide,job_path)
                self.assertFalse(workspace.exists())
                for asset_id,dimensions in (('exact',size),('tolerated',tolerated_size)):
                    output=self.img(f'{name}-{asset_id}.png','yellow',dimensions)
                    dst=m.register(workspace,'final',asset_id,output,job_path)
                    self.assertEqual(m.sha(output),m.sha(dst))
                    record=m.load_json(dst.parent/'asset.json')
                    self.assertEqual(record['generation_job']['aspect_ratio'],aspect)

if __name__=='__main__': unittest.main()
