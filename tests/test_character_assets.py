import importlib.util
import json
import tempfile
import unittest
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
        del old_job['props']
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
