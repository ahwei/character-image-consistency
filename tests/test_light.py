import hashlib
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import character_assets as cli
from character_image import body, camera, common, describe, jobs, mesh, poses, render, skeleton, sketches

def pixel_sha(path):
    with Image.open(path) as image: return hashlib.sha256(f'{image.mode}{image.size}'.encode()+image.tobytes()).hexdigest()

class FixedLightTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pose, cls.spec = poses.get_pose('stand-hand-hip'), body.validate_spec({})
        cls.cameras = [(yaw, 8, 230, 35) for yaw in (15, 60, 105, 150, -165, -120, -75, -30)]
        cls.cameras += [(15, 45, 200, 28), (15, 75, 190, 24), (15, -30, 180, 24), (15, -50, 150, 24)]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)

    def lighting(self, yaw=15, pitch=8, distance=230, lens=35, elevation=10, light_yaw=60):
        return render.render_pose(self.pose, self.spec,
            f'yaw={yaw},pitch={pitch},distance={distance},lens={lens}',
            light={'yaw': light_yaw, 'elevation': elevation})

    def references(self):
        paths = []
        for color in ('red', 'green', 'blue'):
            path = self.p/f'{color}.png'
            Image.new('RGB', (200, 300), color).save(path)
            paths.append(path)
        return paths

    def direct_screen(self, info, point, direction=False):
        c = info['camera']
        axes = camera.camera_basis(c)
        def project(p):
            rel = skeleton.add(p, skeleton.mul(info['eye_world_cm'], -1))
            x, y, z = [skeleton.dot(rel, axis) for axis in axes]
            return c['lens_mm']*x/z, c['lens_mm']*y/z
        parts, back, _ = skeleton.pose_scene(self.pose, self.spec)
        points = [project(p) for part in back+parts if part['group'] not in ('shadow', 'support')
            for p in mesh.surface_mesh(part['balls'])[0]]
        w, h = poses.POSE_ASPECTS[self.pose['aspect']]
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        scale = info['scale_px_per_cm']*c['distance_cm']/c['lens_mm']
        ox = (w-(max(xs)-min(xs))*scale)/2-min(xs)*scale
        oy = (h-(max(ys)-min(ys))*scale)/2+max(ys)*scale
        if direction:
            x, y, z = [skeleton.dot(point, axis) for axis in axes]
            projected = c['lens_mm']*x/z, c['lens_mm']*y/z
        else: projected = project(point)
        return ox+projected[0]*scale, oy-projected[1]*scale

    def test_front_light(self):
        _, info = self.lighting(60)
        light, text = info['measurements']['light'], info['light_text']
        self.assertEqual(light['relative_yaw_deg'], 0)
        self.assertFalse(light['in_frame'])
        self.assertIsNone(light['screen_px'])
        for phrase in ('相機正後方，屬於順光', '人物正面受光', '不要把太陽或光源畫進畫面', '大半被人物擋住'):
            self.assertIn(phrase, text)

    def test_back_light_and_direct_frame_projection(self):
        for pitch, elevation in ((8, 10), (0, 5)):
            with self.subTest(pitch=pitch, elevation=elevation):
                image, info = self.lighting(-120, pitch, elevation=elevation)
                light, text = info['measurements']['light'], info['light_text']
                yaw, el = math.radians(60), math.radians(elevation)
                direction = (-math.sin(yaw)*math.cos(el), math.sin(el), math.cos(yaw)*math.cos(el))
                expected = self.direct_screen(info, direction, True)
                self.assertEqual(light['in_frame'], all(0 <= v < limit for v, limit in zip(expected, image.size)))
                for actual, value in zip(light['screen_px'], expected): self.assertAlmostEqual(actual, value, places=6)
                for actual, axis in zip(light['light_camera'], camera.camera_basis(info['camera'])):
                    self.assertAlmostEqual(actual, skeleton.dot(direction, axis))
                self.assertEqual(abs(light['relative_yaw_deg']), 180)
                self.assertLess(light['shadow']['away_from_camera'], -.38)
                self.assertIn('屬於逆光', text)
                self.assertIn('人物大部分在背光陰影中', text)
                self.assertIn('影子從腳下朝鏡頭方向延伸', text)
                if pitch == 0:
                    self.assertTrue(light['in_frame'])
                    self.assertIn('光源出現在畫面', text)

    def test_left_back_light_and_projected_shadow(self):
        _, info = self.lighting()
        light, text = info['measurements']['light'], info['light_text']
        for phrase in ('相機左後方，屬於側順光', '人物朝畫面左側的一面受光',
                '影子從腳下往遠離鏡頭的方向、偏畫面右側延伸', '影子很長，長度約身高的 5.5 倍'):
            self.assertIn(phrase, text)
        start = (info['pelvis'][0], 0, info['pelvis'][2])
        end = skeleton.add(start, (40*math.sin(math.radians(60)), 0, -40*math.cos(math.radians(60))))
        a, b = self.direct_screen(info, start), self.direct_screen(info, end)
        for actual, value in zip(light['shadow']['screen_vector_px'], (b[0]-a[0], b[1]-a[1])):
            self.assertAlmostEqual(actual, value, places=6)
        self.assertGreater(light['shadow']['screen_vector_px'][0], 0)
        self.assertAlmostEqual(light['shadow']['away_from_camera'], math.cos(math.radians(45)))
        self.assertAlmostEqual(light['shadow']['length_ratio'], 1/math.tan(math.radians(10)))

    def test_side_light(self):
        _, info = self.lighting(150)
        self.assertIn('屬於側光', info['light_text'])

    def test_high_elevation_short_shadow(self):
        _, info = self.lighting(elevation=75)
        self.assertIn('影子很短，集中在腳下', info['light_text'])
        self.assertNotIn('長度約身高', info['light_text'])

    def test_all_twelve_cameras_omit_screen_vertical(self):
        for values in self.cameras:
            with self.subTest(camera=values):
                _, info = self.lighting(*values)
                text = info['light_text']
                self.assertNotRegex(text, r'畫面[上下]方')
                self.assertTrue(text.startswith('光線：'))
                self.assertEqual(text.count('。'), 1)
                self.assertTrue(text.endswith('腳與地面接觸處要有接觸陰影；圖 1 白模的地面陰影只是攝影棚示意，光線與影子方向以這段描述為準。'))

    def test_parse_light(self):
        self.assertIsNone(camera.parse_light(None))
        self.assertEqual(camera.parse_light(' yaw=60, elevation=10 '), {'yaw': 60., 'elevation': 10.})
        for yaw in (-180, 180):
            for el in (1, 90): self.assertEqual(camera.parse_light({'yaw': yaw, 'elevation': el}), {'yaw': yaw, 'elevation': el})
        for value, error in (({}, 'Missing light fields'), ({'yaw': 60, 'elevation': 10, 'unknown': 1}, 'Unknown light fields'),
                ({'yaw': True, 'elevation': 10}, 'light.yaw must be a number')):
            with self.subTest(light=value):
                with self.assertRaisesRegex(ValueError, error): camera.parse_light(value)

    def test_wording_boundaries_and_shadow_length_rounding(self):
        light = {'yaw': 60, 'elevation': 10}
        data = {'relative_yaw_deg': 0, 'light_camera': [-.7, .1, -.7], 'in_frame': False,
            'screen_px': None, 'shadow': {'screen_vector_px': [40, 0], 'away_from_camera': .7, 'length_ratio': 5.671}}
        for angle, kind in ((0, '順光'), (30, '順光'), (30.1, '側順光'), (75, '側順光'), (75.1, '側光'),
                (105, '側光'), (105.1, '側逆光'), (150, '側逆光'), (150.1, '逆光'), (180, '逆光')):
            for sign in (-1, 1):
                with self.subTest(angle=angle, sign=sign):
                    text = describe.light_description(light, {**data, 'relative_yaw_deg': sign*angle}, 1024)
                    self.assertIn('屬於'+kind+'；', text)
        for ratio, expected in ((4.1, '影子很長，長度約身高的 4 倍'), (4, '長度約身高的 4 倍'),
                (1.25, '長度約身高的 1.5 倍'), (.1, '長度約身高的 0.5 倍')):
            with self.subTest(ratio=ratio):
                text = describe.light_description(light, {**data, 'shadow': {**data['shadow'], 'length_ratio': ratio}}, 1024)
                self.assertIn(expected, text)
                self.assertEqual('影子很長' in text, ratio > 4)

    def test_wording_frame_thirds_and_shadow_depth_thresholds(self):
        light = {'yaw': 60, 'elevation': 10}
        data = {'relative_yaw_deg': 90, 'light_camera': [.2, .1, 1], 'in_frame': True,
            'screen_px': [0, 0], 'shadow': {'screen_vector_px': [-40, 0], 'away_from_camera': 0, 'length_ratio': 5.671}}
        for x, side in ((0, '左側'), (299, '左側'), (300, '中間'), (599, '中間'), (600, '右側'), (899, '右側')):
            with self.subTest(x=x):
                text = describe.light_description(light, {**data, 'screen_px': [x, 0]}, 900)
                self.assertIn('光源出現在畫面'+side+'的遠處', text)
                self.assertNotIn('一面受光', text)
        for depth, phrase in ((.38, '往畫面左側'), (-.38, '往畫面左側'),
                (.381, '往遠離鏡頭的方向、偏畫面左側'), (-.381, '朝鏡頭方向、偏畫面左側')):
            with self.subTest(depth=depth):
                text = describe.light_description(light, {**data, 'shadow': {**data['shadow'], 'away_from_camera': depth}}, 900)
                self.assertIn('影子從腳下'+phrase+'延伸', text)

    def test_invalid_light_and_orthographic_cli(self):
        cases = [('yaw=60', 'Missing light fields'), ('elevation=10', 'Missing light fields'),
            ('yaw=181,elevation=10', 'light.yaw must be a number from -180 to 180'),
            ('yaw=60,elevation=0', 'light.elevation must be a number from 1 to 90'),
            ('yaw=60,elevation=91', 'light.elevation must be a number from 1 to 90'),
            ('yaw=60,elevation=10,foo=1', 'Unknown light key or invalid key=value'),
            ('yaw=60,yaw=0,elevation=10', 'Duplicate light key'), ('yaw=x,elevation=10', 'light.yaw must be a number'),
            ('yaw=nan,elevation=10', 'light.yaw must be a number'), ('yaw=60,elevation=inf', 'light.elevation must be a number')]
        for value, error in cases:
            with self.subTest(light=value):
                with self.assertRaisesRegex(ValueError, error): camera.parse_light(value)
                stderr = StringIO()
                with redirect_stderr(stderr):
                    self.assertEqual(cli.main(['pose-sketch', '--preset', self.pose['id'], '--camera', 'distance=230',
                        '--light', value, '--out', str(self.p/'invalid.png')]), 2)
                self.assertIn('Error: '+error, stderr.getvalue())
                self.assertEqual(list(self.p.iterdir()), [])
        stderr = StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(cli.main(['pose-sketch', '--preset', self.pose['id'], '--light', 'yaw=60,elevation=10',
                '--out', str(self.p/'ortho.png')]), 2)
        self.assertIn('--light requires a perspective sketch', stderr.getvalue())
        self.assertEqual(list(self.p.iterdir()), [])

    def test_viewer_accepts_light(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main(['pose-sketch', '--preset', self.pose['id'], '--viewer', 'standing',
                '--light', 'yaw=60,elevation=10', '--out', str(self.p/'viewer.png')]), 0)
        self.assertIn('light_text', common.load_json(self.p/'viewer.json'))

    def test_pose_views_cli_light_and_no_overwrite(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(cli.main(['pose-views', '--preset', self.pose['id'], '--light', 'yaw=60,elevation=10',
                '--out-dir', str(self.p/'views')]), 0)
        for name in camera.POSE_VIEWS:
            data = common.load_json(self.p/'views'/f'{self.pose["id"]}-{name}.json')
            self.assertEqual(data['light'], {'yaw': 60, 'elevation': 10})
            self.assertTrue(data['light_text'].startswith('光線：'))
            self.assertIn('light', data['measurements'])
        before = {p.name: p.read_bytes() for p in (self.p/'views').iterdir()}
        with self.assertRaises(FileExistsError): sketches.make_pose_views(self.pose['id'], self.p/'views', light='yaw=60,elevation=10')
        self.assertEqual(before, {p.name: p.read_bytes() for p in (self.p/'views').iterdir()})

    def test_pose_views_invalid_light_creates_no_outputs(self):
        with self.assertRaisesRegex(ValueError, 'Missing light fields'):
            sketches.make_pose_views(self.pose['id'], self.p/'views', light='yaw=60')
        self.assertEqual(list(self.p.iterdir()), [])

    def test_pose_views_without_light_metadata(self):
        sketches.make_pose_views(self.pose['id'], self.p/'views', views=['side-level'])
        data = common.load_json(self.p/'views'/f'{self.pose["id"]}-side-level.json')
        self.assertNotIn('light', data)
        self.assertNotIn('light_text', data)
        self.assertNotIn('light', data['measurements'])

    def test_no_light_keeps_png_and_metadata_keys(self):
        expected = {'ortho': 'acf286da22519458369e3c91ce66f8999ca96d8e4e1ab72c81ac3f652971c0c2',
            'persp': 'ee0caf9136c1a449eb74d5a33bb7edcd2a2d1b9258370e6da99fd0668e23a87d'}
        base_keys = set('aspect_ratio body camera canvas_px category description figure_box_px foot_text joints label measurements preset projection props scale_px_per_cm seat_height_cm sha256 spec support type'.split())
        perspective_keys = set('camera_text eye_world_cm face_visibility head_to_far_foot_ratio minimum_body_depth_cm near_clip_cm pose_reference sensor_height_mm target_world_cm vertical_fov_deg viewer'.split())
        measurement_keys = set('body_axis_angle_deg body_groups depth_only_magnification_ratio face_angle_deg face_direction_camera face_elevation_deg face_visibility far_foot_chain feet head_to_far_foot_ratio limb_screen_gaps'.split())
        for name, c in (('ortho', None), ('persp', 'yaw=15,pitch=8,distance=230,lens=35')):
            path = sketches.make_pose_sketch(self.pose['id'], self.p/f'{name}.png', camera=c)
            data = common.load_json(path.with_suffix('.json'))
            self.assertEqual(pixel_sha(path), expected[name])
            self.assertEqual(data.keys(), base_keys | perspective_keys if c else base_keys)
            self.assertEqual(data['measurements'].keys(), measurement_keys if c else {'feet'})
            self.assertNotIn('light', data)
            self.assertNotIn('light_text', data)
            self.assertNotIn('light', data['measurements'])
            if c:
                lit = sketches.make_pose_sketch(self.pose['id'], self.p/'lit.png', camera=c, light='yaw=60,elevation=10')
                metadata = common.load_json(lit.with_suffix('.json'))
                self.assertEqual(path.read_bytes(), lit.read_bytes())
                self.assertEqual(metadata.keys()-data.keys(), {'light', 'light_text'})
                self.assertEqual(metadata['measurements'].keys()-data['measurements'].keys(), {'light'})

    def test_prepare_final_light_and_unchanged_studio_stages(self):
        sketch = sketches.make_pose_sketch(self.pose['id'], self.p/'light.png',
            camera='yaw=15,pitch=8,distance=230,lens=35', light='yaw=60,elevation=10')
        metadata = common.load_json(sketch.with_suffix('.json'))
        legacy = {k: v for k, v in metadata.items() if k not in ('light', 'light_text')}
        refs = self.references()
        for stage, count in (('pose', 1), ('fuse', 2), ('final', 3)):
            with self.subTest(stage=stage):
                args = stage, [sketch] if stage == 'pose' else refs[:count]
                options = {'pose_preset': self.pose['id'], 'camera_sketch': None if stage == 'pose' else sketch}
                with patch.object(jobs, 'pose_sketch_meta', return_value=legacy):
                    plain = jobs.prepare(*args, self.p/f'{stage}-plain.json', **options)
                with redirect_stdout(StringIO()):
                    argv = ['prepare', '--stage', stage, '--pose-preset', self.pose['id'], '--out', str(self.p/f'{stage}.json')]
                    argv += [value for path in args[1] for value in ('--image', str(path))]
                    if stage != 'pose': argv += ['--camera-sketch', str(sketch)]
                    self.assertEqual(cli.main(argv), 0)
                job = common.load_json(self.p/f'{stage}.json')
                if stage == 'final':
                    self.assertEqual(job['prompt'], plain['prompt']+'\n'+metadata['light_text'])
                    self.assertTrue(job['prompt'].endswith(metadata['camera_text']+'\n'+metadata['light_text']))
                    self.assertEqual(job['camera']['light'], metadata['light'])
                    self.assertEqual(job['camera']['light_text'], metadata['light_text'])
                else:
                    self.assertEqual(job, plain)

    def test_shadow_step_clips_before_near_plane(self):
        _, info = self.lighting(0, 0, 40, light_yaw=180)
        shadow = info['measurements']['light']['shadow']
        self.assertTrue(all(math.isfinite(v) for v in shadow['screen_vector_px']))
        start = (info['pelvis'][0], 0, info['pelvis'][2])
        start_depth = skeleton.dot(skeleton.add(start, skeleton.mul(info['eye_world_cm'], -1)), camera.camera_basis(info['camera'])[2])
        end = skeleton.add(start, (0, 0, start_depth-camera.NEAR_CM))
        a, b = self.direct_screen(info, start), self.direct_screen(info, end)
        for actual, value in zip(shadow['screen_vector_px'], (b[0]-a[0], b[1]-a[1])):
            self.assertAlmostEqual(actual, value, places=6)

if __name__ == '__main__': unittest.main()
