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
    def test_register(self):
        p=self.img('source.png','red'); generated=self.img('generated.png','blue'); job=self.p/'job.json'
        m.prepare('face',[p],job)
        dst=m.register(self.p/'workspace','face','alice-v1',generated,job)
        self.assertEqual(m.sha(generated),m.sha(dst))
        record=m.load_json(dst.parent/'asset.json'); self.assertEqual(record['review_status'],'pending_visual_review')
        self.assertEqual(record['generation_job']['stage'],'face')
        with self.assertRaises(FileExistsError): m.register(self.p/'workspace','face','alice-v1',generated,job)
        with self.assertRaises(ValueError): m.register(self.p/'workspace','face','../evil',generated,job)
        with self.assertRaises(ValueError): m.register(self.p/'workspace','pose','pose-v1',generated,job)
    def test_reference_change_and_aspect(self):
        p=self.img('source.png','red'); job=self.p/'job.json'; m.prepare('face',[p],job)
        wrong=self.img('wrong.png','blue',(200,200)); good=self.img('good.png','blue')
        with self.assertRaises(ValueError): m.register(self.p/'workspace','face','wrong-aspect',wrong,job)
        self.img('source.png','green')
        with self.assertRaises(ValueError): m.register(self.p/'workspace','face','changed',good,job)

if __name__=='__main__': unittest.main()
