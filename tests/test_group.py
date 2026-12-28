import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image, ImageColor

P = Path(__file__).resolve().parents[1]/'scripts'/'character_assets.py'
sys.path.insert(0, str(P.parent))
import character_assets as cli
from character_image import common, group, jobs, poses

PEOPLE = ('id=ann,preset=phone-call,x=-70,turn=35', 'id=bea,preset=coffee-hold,x=0,z=40,turn=20', 'id=cam,preset=stand-front,x=70,z=-20')

class GroupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(); cls.root = Path(cls.tmp.name)
        cls.sketch = group.make_group_sketch(PEOPLE, cls.root/'layout.png', shot='medium')
        cls.meta = common.load_json(cls.sketch.with_suffix('.json'))

    @classmethod
    def tearDownClass(cls): cls.tmp.cleanup()

    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir=self.root); self.addCleanup(folder.cleanup)
        self.p = Path(folder.name)

    def images(self, count, size=(300, 200)):
        paths = [self.p/f'{i}.png' for i in range(count)]
        for i, path in enumerate(paths): Image.new('RGB', size, (i*20+10, 40, 90)).save(path)
        return paths

    def test_sketch_records_the_layout(self):
        with Image.open(self.sketch) as image: self.assertEqual(image.size, (1536, 1024))
        self.assertEqual(self.meta['sha256'], common.sha(self.sketch))
        self.assertEqual((self.meta['type'], self.meta['shot'], self.meta['aspect_ratio']), ('group_sketch', 'medium', '3:2'))
        people = self.meta['people']
        self.assertEqual([p['id'] for p in people], ['ann', 'bea', 'cam'])
        self.assertEqual([p['from_left'] for p in people], [1, 2, 3])
        self.assertEqual([p['from_camera'] for p in people], [2, 1, 3])
        self.assertEqual(len({p['colour'] for p in people}), 3)
        for p in people:
            left, top, right, bottom = p['head_box_px']
            self.assertTrue(0 < left < right < 1536 and 0 < top < bottom < 1024)

    def test_sketch_shows_every_colour(self):
        with Image.open(self.sketch) as image: colours = {c for _, c in image.getcolors(1 << 24)}
        for _, clay, _ in group.TINTS[:3]: self.assertIn(tuple(int(clay[i:i+2], 16) for i in (1, 3, 5)), colours)

    def test_position_and_turn(self):
        person = group.parse_person('id=a,preset=stand-front,x=50,z=30,turn=0')
        _, info = group.place_person(person)
        self.assertAlmostEqual(info['pelvis'][0], 50); self.assertAlmostEqual(info['pelvis'][2], 30)
        self.assertEqual(group.parse_person('id=a,preset=phone-call,x=0')['turn'], poses.get_pose('phone-call')['camera']['yaw'])
        for turn, side in ((60, '右'), (-60, '左')):
            _, facts = group.render_group([group.parse_person(f'id=a,preset=stand-front,x=0,turn={turn}')], group.GROUP_CAMERA, '1:1', 'close')
            self.assertGreater(facts[0]['face_direction_camera'][0]*(1 if turn > 0 else -1), 0)
            self.assertIn(f'畫面{side}側', group.face_direction(facts[0]))

    def test_face_direction_by_angle(self):
        for vector, text in (((0, 0, -1), '正對鏡頭'), ((.5, 0, -.8), '畫面右側約 30 度'), ((-1, 0, 0), '正側面'), ((-.7, 0, .7), '看不到眼睛'), ((0, 0, 1), '後腦')):
            with self.subTest(vector=vector): self.assertIn(text, group.face_direction({'face_direction_camera': vector}))

    def test_bad_people_and_layouts(self):
        for value in ('id=a,preset=stand-front', 'preset=stand-front,x=0', 'id=a,preset=missing,x=0', 'id=a,preset=stand-front,x=900',
                'id=a,preset=stand-front,x=here', 'id=a,preset=stand-front,x=nan', 'id=a,id=b,preset=stand-front,x=0', 'id=a b,preset=stand-front,x=0', 'id=a,preset=stand-front,x=0,y=-1', 'id=a,preset=stand-front,x=0,w=1'):
            with self.subTest(value=value), self.assertRaises(ValueError): group.parse_person(value)
        out = self.p/'bad.png'
        def person(name, x, z=0): return f'id={name},preset=stand-front,x={x},z={z}'
        cases = (('2 to 16', [person('a', 0)]), ('2 to 16', [person(f'p{i}', i*40-320) for i in range(17)]), ('distinct', [person('a', 0), person('a', 80)]),
            ('30 cm apart', [person('a', 0), person('b', 10)]), ('overlap', [person('a', 0), person('b', 3, -90)]),
            ('hidden', [person('a', 0), 'id=b,preset=kneel-both,x=0,z=-50', person('c', 90)]))
        for message, people in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message): group.make_group_sketch(people, out)
        with self.assertRaisesRegex(ValueError, 'near clip'): group.make_group_sketch([person('a', -50, 60), person('b', 50)], out, camera='distance=45')
        self.assertFalse(out.exists() or out.with_suffix('.json').exists())
        with self.assertRaises(FileExistsError): group.make_group_sketch(PEOPLE, self.sketch)

    def test_pose_text_has_no_view_words(self):
        for pid, pose in poses.load_poses().items():
            with self.subTest(pid=pid):
                text = group.body_description(pose)
                self.assertTrue(text)
                self.assertNotRegex(text, '鏡頭|視角|俯拍|平視|取景')

    def test_every_place_is_distinct(self):
        for count in (2, 3, 4):
            texts = {group.person_place({"from_left": 1, "colour": "x", "from_camera": n}, [None]*count) for n in range(1, count+1)}
            self.assertEqual(len(texts), count)
    def test_group_job(self):
        refs = [self.sketch, *self.images(3)]
        job = group.prepare_group('group', refs, self.p/'group.json', notes=['cam=寬肩'])
        self.assertEqual([r['role'] for r in job['references']], ['group_layout', 'person_1_fused_reference', 'person_2_fused_reference', 'person_3_fused_reference'])
        self.assertEqual((job['output_kind'], job['aspect_ratio'], job['style']), ('group', '3:2', 'keep'))
        for i, p in enumerate(self.meta['people'], 2):
            line = next(x for x in job['prompt'].splitlines() if x.startswith(p['id']+'：'))
            for text in (f'左起第 {p["from_left"]} 位', p['colour'], f'參考圖 {i}。', p['face_text']): self.assertIn(text, line)
        self.assertIn('補充：寬肩', job['prompt']); self.assertIn('握住直立手機', job['prompt'])
        self.assertIn(group.GROUP_FRAMING['medium'], job['prompt'])
        self.assertEqual(job, common.load_json(self.p/'group.json'))

    def test_group_final_job(self):
        refs = self.images(4)
        for style in (None, 'keep', 'photoreal'):
            with self.subTest(style=style):
                job = group.prepare_group('group-final', refs, self.p/f'{style}.json', self.sketch, scene='雨夜辦公室', style=style)
                self.assertEqual(job['style'], style or 'photoreal'); self.assertEqual(job['output_kind'], 'final')
                self.assertEqual([r['role'] for r in job['references']][:3], ['group_reference', 'person_1_dressed_reference', 'person_2_dressed_reference'])
                for i, p in enumerate(self.meta['people'], 1):
                    line = next(x for x in job['prompt'].splitlines() if x.startswith(p['id']+'：'))
                    self.assertIn(f'臉、髮型、髮飾、眼鏡和服裝只看圖 {i+1}。', line)
                self.assertIn('雨夜辦公室', job['prompt'])
                self.assertEqual('寫實成年真人' in job['prompt'], style != 'keep')

    def test_reference_count_fits_five_images(self):
        for stage in group.GROUP_STAGES:
            self.assertEqual([len(group.group_roles(stage, n)) for n in (2, 3, 4)], [3, 4, 5])
    def crowd(self):
        path = self.p/'crowd.png'; people = []
        for i in range(6):
            row, column = divmod(i, 3)
            people.append({**self.meta['people'][0], 'id': f'p{i}', 'preset': 'stand-front', 'colour': group.TINTS[i][0], 'row': row+1, 'row_from_left': column+1, 'from_left': i+1, 'from_camera': i+1})
        Image.new('RGB', (30, 20)).save(path)
        common.write_json(path.with_suffix('.json'), {**self.meta, 'people': people, 'sha256': common.sha(path)})
        return path
    def test_crowd_mannequin_uses_only_the_sketch(self):
        sketch = self.crowd()
        job = group.prepare_group('group', [sketch], self.p/'g.json')
        self.assertEqual([r['role'] for r in job['references']], ['group_layout'])
        self.assertNotIn('其餘各圖', job['prompt']); self.assertIn('p4：粉紅色人台，最後排（畫面最上方、離鏡頭最遠）左起第 2 位，頭部約在畫面橫向', job['prompt'])
        with self.assertRaisesRegex(ValueError, 'pass only the sketch'): group.prepare_group('group', [sketch, *self.images(6)], self.p/'x.json')
        jobs.register(self.p/'space', 'group', 'crowd', sketch, self.p/'g.json')
    def test_dressing_passes(self):
        sketch, refs = self.crowd(), self.images(5)
        with self.assertRaisesRegex(ValueError, '--dress'): group.prepare_group('group-final', self.images(7), self.p/'x.json', sketch)
        first = group.prepare_group('group-final', refs, self.p/'1.json', sketch, dress='p0,p1,p2,p3', scene='碼頭', style='keep')
        self.assertEqual((first['group']['references_for'], first['group']['waiting']), (['p0', 'p1', 'p2', 'p3'], ['p4', 'p5']))
        self.assertIn('這一輪還不換裝', first['prompt']); self.assertIn('碼頭', first['prompt'])
        last = group.prepare_group('group-final', refs[:3], self.p/'2.json', sketch, done='p0,p1,p2,p3', style='keep', group_image=refs[4])
        self.assertEqual(last['group']['mannequin']['path'], str(refs[4].resolve())); self.assertEqual(first['group']['mannequin']['path'], str(refs[0].resolve()))
        self.assertEqual((last['group']['references_for'], last['group']['waiting']), (['p4', 'p5'], []))
        self.assertTrue(last['prompt'].startswith('編輯圖 1')); self.assertNotIn('還不換裝', last['prompt'])
        self.assertNotRegex(first['prompt']+last['prompt'], r'[{}]')
        for message, options in (('requires --group-image', {'done': 'p0,p1,p2,p3'}), ('only for later passes', {'dress': 'p0,p1,p2,p3', 'group_image': refs[4]})):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message): group.prepare_group('group-final', refs if 'dress' in options else refs[:3], self.p/'x.json', sketch, **options)
        for message, options in (('different people', {'dress': 'p0', 'done': 'p0'}), ('unknown', {'dress': 'zed'}), ('repeats', {'dress': 'p0,p0'})):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message): group.prepare_group('group-final', refs[:2], self.p/'x.json', sketch, **options)
    def test_register_catches_a_wrong_pass(self):
        ids, shades = [f'p{i}' for i in range(4)], [ImageColor.getrgb(t[1]) for t in group.TINTS[:4]]
        def picture(name, colours):
            path = self.p/f'{name}.png'; image = Image.new('RGB', (384, 256), 'white')
            for i, colour in enumerate(colours): image.paste(colour, (20+90*i, 60, 80+90*i, 230))
            image.save(path); return path
        dark, red = (20, 25, 60), (120, 10, 20)
        mannequin = picture('mannequin', shades); before = picture('before', [dark, *shades[1:]])
        job = {'stage': 'group-final', 'output_kind': 'final', 'aspect_ratio': '3:2',
            'references': [{'index': i, 'role': r, 'path': str(p), 'sha256': common.sha(p)} for i, (r, p) in enumerate((('group_reference', before), ('person_1_dressed_reference', mannequin)), 1)],
            'group': {'people': [{'id': n, 'colour': t[0], 'canvas_px': [384, 256], 'head_box_px': [35+90*i, 60, 65+90*i, 90]} for i, (n, t) in enumerate(zip(ids, group.TINTS))], 'references_for': ['p1'], 'done': ['p0'], 'waiting': ['p2', 'p3'],
                'mannequin': {'path': str(mannequin), 'sha256': common.sha(mannequin)}}}
        common.write_json(self.p/'job.json', job)
        def archive(name, colours): return jobs.register(self.p/'space', 'final', name, picture(name, colours), self.p/'job.json')
        archive('good', [dark, dark, *shades[2:]])
        cases = {'skipped': ([dark, *shades[1:]], 'p1 was not dressed'), 'swapped': ([dark, shades[1], dark, shades[3]], 'p2 was dressed too early'),
            'redrawn': ([red, dark, *shades[2:]], 'p0 was finished but drawn again')}
        for name, (colours, message) in cases.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, message): archive(name, colours)
            self.assertFalse((self.p/'space/assets/final'/name).exists())
    def test_sixteen_colours_stay_apart(self):
        self.assertEqual(len(group.TINTS), group.GROUP_SIZE[1]); self.assertEqual(len({t[0] for t in group.TINTS}), 16)
        colours = [ImageColor.getrgb(t[1]) for t in group.TINTS]
        for i, a in enumerate(colours):
            for b in colours[:i]: self.assertGreater(max(abs(x-y) for x, y in zip(a, b)), 16)
    def test_merged_meshes_keep_every_face(self):
        meshes = [([(0, 0, 1)]*3, [(0, 1, 2)], 'red', 'a'), ([(1, 1, 1)]*4, [(0, 1, 2), (1, 2, 3)], 'red', 'a'), ([(2, 2, 1)]*3, [(0, 1, 2)], 'blue', 'b')]
        merged = group.merge_meshes(meshes)
        self.assertEqual(len(merged), 2); self.assertEqual(merged[0][1], [(0, 1, 2), (3, 4, 5), (4, 5, 6)]); self.assertEqual(len(merged[0][0]), 7)
    def test_people_need_their_own_cards(self):
        refs = self.images(4)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            group.prepare_group('group-final', [*refs[:3], refs[1]], self.p/'twins.json', self.sketch)

    def test_wrong_inputs(self):
        refs, out = self.images(4), self.p/'bad.json'
        cases = (('requires --group-sketch', ('group-final', refs, out)), ('requires 4 ordered', ('group-final', refs[:3], out, self.sketch)),
            ('Expected a group sketch', ('group', refs[:4], out)), ('takes the group sketch as image 1', ('group', refs[:4], out, self.sketch)),
            ('unknown person', ('group-final', refs, out, self.sketch, ['dan=x'])), ('id=text', ('group-final', refs, out, self.sketch, ['ann'])),
            ('Duplicate --person-notes', ('group-final', refs, out, self.sketch, ['ann=x', 'ann=y'])))
        for message, args in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message): group.prepare_group(*args)
        copy = self.p/'copy.png'; Image.new('RGB', (30, 20)).save(copy); common.write_json(copy.with_suffix('.json'), self.meta)
        with self.assertRaisesRegex(ValueError, 'changed'): group.load_group_sketch(copy)
        self.assertFalse(out.exists())

    def test_register_checks_group_jobs(self):
        refs = [self.sketch, *self.images(3)]; path = self.p/'group.json'; space = self.p/'space'
        job = group.prepare_group('group', refs, path)
        jobs.register(space, 'group', 'trio-v1', refs[1], path)
        self.assertEqual(common.load_json(space/'assets/group/trio-v1/asset.json')['generation_job'], job)
        broken = {'swapped': {**job, 'references': [{**job['references'][0]}, {**job['references'][2], 'index': 2}, {**job['references'][1], 'index': 3}, job['references'][3]]},
            'people': {**job, 'group': {}}, 'count': {**job, 'group': {**job['group'], 'people': job['group']['people'][:2]}}}
        for name, bad in broken.items():
            with self.subTest(name=name):
                common.write_json(self.p/f'{name}.json', bad)
                with self.assertRaises(ValueError): jobs.register(space, 'group', name, refs[1], self.p/f'{name}.json')
        with self.assertRaisesRegex(ValueError, 'does not match'): jobs.register(space, 'final', 'x', refs[1], path)

    def test_cli(self):
        refs = [str(self.sketch), *map(str, self.images(3))]
        args = ['prepare', '--stage', 'group', *(a for r in refs for a in ('--image', r)), '--out']
        with redirect_stdout(StringIO()): self.assertEqual(cli.main([*args, str(self.p/'cli.json'), '--person-notes', 'ann=短髮']), 0)
        self.assertIn('短髮', common.load_json(self.p/'cli.json')['prompt'])
        for extra in (['--hair', 'bob'], ['--shot', 'close'], ['--pose-preset', 'phone-call']):
            error = StringIO()
            with self.subTest(extra=extra), redirect_stderr(error):
                self.assertEqual(cli.main([*args, str(self.p/'no.json'), *extra]), 2)
                self.assertIn(extra[0], error.getvalue())
        with redirect_stderr(StringIO()) as error:
            self.assertEqual(cli.main(['prepare', '--stage', 'face', '--image', refs[1], '--out', str(self.p/'no.json'), '--person-notes', 'a=b']), 2)
        with redirect_stdout(StringIO()), patch.object(cli, 'make_group_sketch', return_value=Path('x.png')) as make:
            self.assertEqual(cli.main(['group-sketch', '--person', PEOPLE[0], '--person', PEOPLE[1], '--shot', 'close', '--out', 'x.png']), 0)
        make.assert_called_once_with(list(PEOPLE[:2]), 'x.png', '3:2', 'close', None)

if __name__ == '__main__': unittest.main()
