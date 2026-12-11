import base64
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from email.parser import BytesParser
from email.policy import default
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import character_assets as assets
from character_image import backends

class RenderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.refs = []
        for index, color in enumerate(('red', 'green', 'blue'), 1):
            path = self.root/f'ref-{index}.png'
            path.write_bytes(self.image(color))
            self.refs.append({'index': index, 'role': f'role-{index}', 'path': str(path),
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
        self.job = self.root/'job.json'
        self.prompt = 'Preserve this prompt verbatim.\n人物 with "quotes" and $literal.'
        self.write_job()
        self.out = self.root/'outputs'/'image.png'
        self.key = 'test-secret-never-display'
        self.env = patch.dict(os.environ, {name: self.key for name in backends.KEYS.values()}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.http = patch.object(backends, 'urlopen')
        self.urlopen = self.http.start()
        self.addCleanup(self.http.stop)
        self.agent = patch.object(backends.subprocess, 'run')
        self.run = self.agent.start()
        self.addCleanup(self.agent.stop)
        self.home = patch.object(Path, 'home', return_value=self.root)
        self.home.start()
        self.addCleanup(self.home.stop)

    def image(self, color='purple', size=(20, 30), fmt='PNG'):
        stream = io.BytesIO()
        Image.new('RGB', size, color).save(stream, format=fmt)
        return stream.getvalue()

    def write_job(self, **changes):
        self.job.write_text(json.dumps({'prompt': self.prompt, 'aspect_ratio': '2:3',
            'references': list(reversed(self.refs)), **changes}), encoding='utf-8')

    def response(self, data, status=200):
        response = Mock()
        response.status = status
        response.read.return_value = json.dumps(data).encode() if not isinstance(data, bytes) else data
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        return response

    def payload(self, backend, image=None):
        encoded = base64.b64encode(image or self.image()).decode()
        if backend == 'gemini':
            return {'candidates': [{'finishReason': 'STOP', 'content': {'parts': [
                {'text': 'Generated'}, {'inlineData': {'mimeType': 'image/png', 'data': encoded}}]}}],
                'usageMetadata': {'totalTokenCount': 10}}
        return {'data': [{'b64_json': encoded}], 'usage': {'total_tokens': 10, 'cost': .04}}

    def invoke(self, backend='openrouter', extra=(), output=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = assets.main(['render', '--job', str(self.job), '--out', str(output or self.out),
                '--backend', backend, *extra])
        return code, stdout.getvalue(), stderr.getvalue()

    def sidecar(self, output=None):
        return json.loads((output or self.out).with_suffix('.render.json').read_text(encoding='utf-8'))

    def recovery_candidate(self, name='exec-image.png', data=None, age_ns=1_000_000_000):
        started = 1_700_000_000_000_000_000
        clock = patch('time.time_ns', return_value=started)
        clock.start()
        self.addCleanup(clock.stop)
        session = '12345678-1234-5678-9abc-123456789abc'
        directory = self.root/'.codex'/'generated_images'/session
        directory.mkdir(parents=True, exist_ok=True)
        candidate = directory/name
        candidate.write_bytes(self.image() if data is None else data)
        os.utime(candidate, ns=(started+age_ns, started+age_ns))
        self.run.return_value = SimpleNamespace(returncode=0, stdout='Image saved to default folder',
            stderr=f'session id: {session}\n')
        return candidate

    def assert_recovery_failed(self, count, backend='codex'):
        code, stdout, stderr = self.invoke(backend)
        self.assertEqual((code, stdout), (2, ''))
        self.assertIn('Agent produced no valid output image', stderr)
        self.assertIn(f'recovery candidates: {count}', stderr)
        self.assertNotIn('recovered_from', self.sidecar())
        return stderr

    def test_codex_recovers_default_image_and_records_source(self):
        candidate = self.recovery_candidate()
        for channel in ('stdout', 'stderr'):
            with self.subTest(channel=channel):
                out = self.root/f'recovered-{channel}.png'
                process = self.run.return_value
                process.stdout, process.stderr = '', ''
                setattr(process, channel, f'session id: {candidate.parent.name}\n')
                def agent(args, **kwargs):
                    Path(args[args.index('-o')+1]).write_text('Image saved to default folder')
                    return process
                self.run.side_effect = agent
                self.assertEqual(self.invoke('codex', output=out), (0, f'{out}\n', ''))
                with Image.open(out) as image: self.assertEqual(image.size, (20, 30))
                self.assertEqual(self.sidecar(out)['recovered_from'], str(candidate))
                self.assertTrue(self.sidecar(out)['aspect_ratio_check']['matches'])
                self.assertEqual(candidate.read_bytes(), self.image())
        self.urlopen.assert_not_called()

    def test_codex_does_not_recover_old_image(self):
        self.recovery_candidate(age_ns=-1_000_000_000)
        self.assert_recovery_failed(0)
        self.assertFalse(self.out.exists())

    def test_codex_does_not_recover_image_at_start_time(self):
        self.recovery_candidate(age_ns=0)
        self.assert_recovery_failed(0)
        self.assertFalse(self.out.exists())

    def test_codex_does_not_recover_multiple_images(self):
        self.recovery_candidate()
        self.recovery_candidate('exec-second.png')
        self.assert_recovery_failed(2)
        self.assertFalse(self.out.exists())

    def test_codex_does_not_recover_without_valid_session_id(self):
        self.recovery_candidate()
        for index, header in enumerate(('', 'session id: ../../other',
            'session id: 12345678-1234-5678-9abc-123456789abc-extra')):
            with self.subTest(header=header):
                self.out = self.root/f'no-session-{index}.png'
                self.run.return_value.stderr = header
                self.assert_recovery_failed(0)
                self.assertFalse(self.out.exists())

    def test_codex_skips_symlink_candidate(self):
        candidate = self.recovery_candidate()
        target = self.root/'outside.png'
        candidate.rename(target)
        candidate.symlink_to(target)
        self.assert_recovery_failed(0)
        self.assertFalse(self.out.exists())
        self.assertEqual(target.read_bytes(), self.image())

    def test_codex_skips_symlink_session_directory(self):
        candidate = self.recovery_candidate()
        target = self.root/'outside'
        candidate.parent.rename(target)
        candidate.parent.symlink_to(target, target_is_directory=True)
        self.assert_recovery_failed(0)
        self.assertFalse(self.out.exists())

    def test_codex_rejects_invalid_recovery_image(self):
        self.recovery_candidate(data=b'not an image')
        self.assert_recovery_failed(1)
        self.assertFalse(self.out.exists())

    def test_codex_checks_recovery_aspect_tolerance(self):
        for width, succeeds in ((206, True), (207, False)):
            with self.subTest(width=width):
                candidate = self.recovery_candidate(data=self.image(size=(width, 300)))
                self.out = self.root/f'recovery-width-{width}.png'
                if succeeds:
                    self.assertEqual(self.invoke('codex')[0], 0)
                    self.assertEqual(self.sidecar()['recovered_from'], str(candidate))
                else:
                    self.assert_recovery_failed(1)
                    self.assertFalse(self.out.exists())

    def test_agy_does_not_recover_codex_image(self):
        self.recovery_candidate()
        with patch.object(Path, 'glob') as glob:
            code, _, stderr = self.invoke('agy')
        self.assertEqual(code, 2)
        self.assertIn('Agent produced no valid output image', stderr)
        self.assertNotIn('recovery candidates', stderr)
        self.assertNotIn('recovered_from', self.sidecar())
        self.assertFalse(self.out.exists())
        glob.assert_not_called()

    def test_codex_recovery_does_not_overwrite_invalid_output(self):
        self.recovery_candidate()
        def agent(args, **kwargs):
            self.out.write_bytes(b'keep existing output')
            return self.run.return_value
        self.run.side_effect = agent
        self.assert_recovery_failed(1)
        self.assertEqual(self.out.read_bytes(), b'keep existing output')

    def test_codex_valid_output_takes_precedence_over_recovery(self):
        self.recovery_candidate()
        def agent(args, **kwargs):
            self.out.write_bytes(self.image('yellow'))
            return self.run.return_value
        self.run.side_effect = agent
        self.assertEqual(self.invoke('codex')[0], 0)
        self.assertNotIn('recovered_from', self.sidecar())
        with Image.open(self.out) as image: self.assertEqual(image.getpixel((0, 0)), (255, 255, 0))

    def test_codex_refusal_takes_precedence_over_recovery(self):
        self.recovery_candidate()
        self.run.return_value.stdout = 'REFUSED: safety restriction'
        self.assertEqual(self.invoke('codex')[0], 3)
        self.assertNotIn('recovered_from', self.sidecar())
        self.assertFalse(self.out.exists())

    def multipart(self, request):
        return BytesParser(policy=default).parsebytes(
            f'Content-Type: {request.get_header("Content-type")}\r\nMIME-Version: 1.0\r\n\r\n'.encode()+request.data)

    def test_api_defaults_overrides_payloads_and_headers(self):
        for backend in backends.KEYS:
            for override in (None, 'custom-model'):
                with self.subTest(backend=backend, override=override):
                    out = self.root/f'{backend}-{override}.png'
                    self.urlopen.return_value = self.response(self.payload(backend))
                    code, stdout, stderr = self.invoke(backend, ['--model', override] if override else (), out)
                    self.assertEqual((code, stdout, stderr), (0, f'{out}\n', ''))
                    request = self.urlopen.call_args.args[0]
                    self.assertEqual(request.get_method(), 'POST')
                    self.assertEqual(self.urlopen.call_args.kwargs, {'timeout': 300})
                    model = override or backends.DEFAULTS[backend]
                    if backend == 'openai':
                        self.assertEqual(request.full_url, 'https://api.openai.com/v1/images/edits')
                        parts = list(self.multipart(request).iter_parts())
                        self.assertEqual([part.get_param('name', header='content-disposition') for part in parts],
                            ['model', 'prompt', 'size', 'image[]', 'image[]', 'image[]'])
                        self.assertEqual([part.get_payload(decode=True) for part in parts[:3]],
                            [model.encode(), self.prompt.encode(), b'1024x1536'])
                        self.assertEqual([part.get_payload(decode=True) for part in parts[3:]],
                            [Path(ref['path']).read_bytes() for ref in self.refs])
                        self.assertEqual([part.get_content_type() for part in parts[3:]], ['image/png']*3)
                    else:
                        data = json.loads(request.data)
                        if backend == 'openrouter':
                            self.assertEqual(request.full_url, 'https://openrouter.ai/api/v1/images')
                            self.assertEqual({k: v for k, v in data.items() if k != 'input_references'},
                                {'model': model, 'prompt': self.prompt, 'aspect_ratio': '2:3', 'resolution': '2K', 'response_format': 'b64_json'})
                            self.assertEqual(data['input_references'], [{'type': 'image_url', 'image_url': {
                                'url': 'data:image/png;base64,'+base64.b64encode(Path(ref['path']).read_bytes()).decode()}} for ref in self.refs])
                        else:
                            self.assertEqual(request.full_url, f'https://generativelanguage.googleapis.com/v1/models/{model}:generateContent')
                            self.assertEqual(data, {'contents': [{'parts': [{'inline_data': {'mime_type': 'image/png',
                                'data': base64.b64encode(Path(ref['path']).read_bytes()).decode()}} for ref in self.refs]+[{'text': self.prompt}]}],
                                'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': '2:3', 'imageSize': '2K'}}})
                    header = 'X-goog-api-key' if backend == 'gemini' else 'Authorization'
                    self.assertEqual(request.get_header(header), self.key if backend == 'gemini' else f'Bearer {self.key}')
                    self.assertNotIn(self.key.encode(), request.data)
                    self.assertNotIn(self.key, request.full_url)
                    with Image.open(out) as image: self.assertEqual((image.format, image.size), ('PNG', (20, 30)))
                    record = self.sidecar(out)
                    self.assertEqual(record['references'], self.refs)
                    self.assertEqual(record['backend'], backend)
                    self.assertEqual(record['model'], model)
                    self.assertEqual(record['job'], str(self.job))
                    self.assertEqual(record['http_status'], 200)
                    self.assertIsNotNone(datetime.fromisoformat(record['time']).utcoffset())
                    self.assertEqual(record['output']['sha256'], hashlib.sha256(out.read_bytes()).hexdigest())
                    self.assertEqual(record['output']['size'], [20, 30])
                    self.assertEqual(record['output']['size_bytes'], out.stat().st_size)
                    self.assertTrue(record['aspect_ratio_check']['matches'])
                    self.assertEqual(record['usageMetadata'] if backend == 'gemini' else record['usage'],
                        {'totalTokenCount': 10} if backend == 'gemini' else {'total_tokens': 10, 'cost': .04})
                    if backend == 'openrouter': self.assertEqual(record['cost'], .04)

    def test_aspect_mapping_for_each_api(self):
        for backend in backends.KEYS:
            for aspect, size in backends.SIZES.items():
                with self.subTest(backend=backend, aspect=aspect):
                    self.write_job(aspect_ratio=aspect)
                    self.urlopen.return_value = self.response(self.payload(backend, self.image(size=tuple(map(int, size.split('x'))))))
                    out = self.root/f'{backend}-{aspect.replace(":", "-")}.png'
                    self.assertEqual(self.invoke(backend, ['--timeout', '42'], out)[0], 0)
                    self.assertEqual(self.urlopen.call_args.kwargs, {'timeout': 42})
                    request = self.urlopen.call_args.args[0]
                    if backend == 'openai':
                        self.assertEqual(list(self.multipart(request).iter_parts())[2].get_payload(decode=True), size.encode())
                    else:
                        payload = json.loads(request.data)
                        self.assertEqual(payload['aspect_ratio'] if backend == 'openrouter' else
                            payload['generationConfig']['imageConfig']['aspectRatio'], aspect)

    def test_api_refusals_preserve_reason(self):
        cases = [('openrouter', {'error': {'message': 'Request blocked by moderation'}}),
            ('openai', {'data': [], 'refusal': 'Safety policy refused'}),
            ('gemini', {'promptFeedback': {'blockReason': 'SAFETY'}}),
            ('gemini', {'candidates': [{'finishReason': 'IMAGE_SAFETY', 'content': {'parts': [{'text': 'Image blocked'}]}}]})]
        for i, (backend, payload) in enumerate(cases):
            with self.subTest(backend=backend, payload=payload):
                out = self.root/f'refused-{i}.png'
                self.urlopen.return_value = self.response(payload)
                code, stdout, stderr = self.invoke(backend, output=out)
                self.assertEqual((code, stdout), (3, ''))
                self.assertIn('SAFETY' if backend == 'gemini' else 'policy' if backend == 'openai' else 'moderation', stderr)
                self.assertEqual(stderr.strip(), self.sidecar(out)['refusal'])
                self.assertFalse(out.exists())

    def test_no_image_is_refusal_for_each_api(self):
        for backend in backends.KEYS:
            self.urlopen.return_value = self.response({})
            out = self.root/f'empty-{backend}.png'
            code, _, stderr = self.invoke(backend, output=out)
            self.assertEqual(code, 3)
            self.assertIn('no image', stderr)

    def test_http_errors_and_redaction_for_each_api(self):
        for backend in backends.KEYS:
            for status, message, expected in ((400, 'blocked by moderation', 3), (401, 'Invalid credential', 2), (500, 'service unavailable', 2)):
                with self.subTest(backend=backend, status=status):
                    out = self.root/f'http-{backend}-{status}.png'
                    self.urlopen.side_effect = HTTPError('https://example.com', status, 'Error', {},
                        io.BytesIO(json.dumps({'error': {'message': f'{message}: {self.key}'}}).encode()))
                    code, stdout, stderr = self.invoke(backend, output=out)
                    self.assertEqual(code, expected)
                    self.assertIn(message, stderr)
                    self.assertIn(str(status), stderr)
                    self.assertNotIn(self.key, stdout+stderr+out.with_suffix('.render.json').read_text())
                    self.assertEqual(self.sidecar(out)['http_status'], status)

    def test_success_metadata_redacts_keys_recursively(self):
        for backend in backends.KEYS:
            out = self.root/f'secret-{backend}.png'
            payload = self.payload(backend)
            field = 'usageMetadata' if backend == 'gemini' else 'usage'
            payload[field] = {self.key: [f'echo {self.key}', {'message': self.key}]}
            self.urlopen.return_value = self.response(payload)
            code, stdout, stderr = self.invoke(backend, output=out)
            self.assertEqual(code, 0)
            self.assertNotIn(self.key, stdout+stderr+out.with_suffix('.render.json').read_text())
            self.assertIn('[REDACTED]', json.dumps(self.sidecar(out)))

    def test_transport_and_unexpected_errors_do_not_escape_or_leak(self):
        for i, exception in enumerate((URLError(self.key), TimeoutError(self.key), RuntimeError(self.key))):
            for backend in backends.KEYS:
                with self.subTest(backend=backend, exception=type(exception)):
                    self.urlopen.side_effect = exception
                    out = self.root/f'exception-{i}-{backend}.png'
                    code, stdout, stderr = self.invoke(backend, output=out)
                    self.assertEqual(code, 2)
                    self.assertNotIn(self.key, stdout+stderr+out.with_suffix('.render.json').read_text())
                    self.assertIn('[REDACTED]', stderr)

    def test_missing_keys_for_each_api(self):
        with patch.dict(os.environ, {}, clear=True):
            for backend, name in backends.KEYS.items():
                code, _, stderr = self.invoke(backend)
                self.assertEqual(code, 2)
                self.assertIn(name, stderr)
        self.urlopen.assert_not_called()

    def test_env_file_comments_quotes_and_only_needed_key(self):
        path = self.root/'credentials.txt'
        path.write_text('# ignored\n\nOTHER_KEY="unrelated"\nBROKEN\nOPENAI_API_KEY=ignore-me\nGEMINI_API_KEY=ignore-too\n OPENROUTER_API_KEY = "quoted-value"\n')
        with patch.dict(os.environ, {}, clear=True):
            self.urlopen.return_value = self.response(self.payload('openrouter'))
            self.assertEqual(self.invoke(extra=['--env-file', str(path)])[0], 0)
            self.assertEqual(self.urlopen.call_args.args[0].get_header('Authorization'), 'Bearer quoted-value')
            self.assertEqual(dict(os.environ), {})
            path.write_text("OPENROUTER_API_KEY='single-quoted'\n")
            self.assertEqual(backends.api_key('openrouter', path), 'single-quoted')
            path.write_text('OPENROUTER_API_KEY = bare-value\n')
            self.assertEqual(backends.api_key('openrouter', path), 'bare-value')
            path.write_text('OTHER_KEY=wrong\n')
            with self.assertRaisesRegex(backends.RenderError, 'OPENROUTER_API_KEY'):
                backends.api_key('openrouter', path)
        self.assertEqual(backends.api_key('openrouter', self.root/'missing'), self.key)
        self.assertEqual(backends.api_key('codex', self.root/'missing'), '')

    def test_reference_missing_and_sha_mismatch(self):
        for mode in ('missing', 'mismatch'):
            with self.subTest(mode=mode):
                path = Path(self.refs[0]['path'])
                if mode == 'missing': path.unlink()
                else: path.write_bytes(self.image('yellow'))
                code, _, stderr = self.invoke()
                self.assertEqual(code, 2)
                self.assertIn('No such file' if mode == 'missing' else 'sha256 mismatch', stderr)
                self.assertFalse(self.out.exists())
        self.urlopen.assert_not_called()

    def test_no_overwrite_output_or_sidecar_or_symlink(self):
        self.out.parent.mkdir()
        for target in (self.out, self.out.with_suffix('.render.json')):
            target.write_bytes(b'keep')
            self.assertEqual(self.invoke()[0], 2)
            self.assertEqual(target.read_bytes(), b'keep')
            target.unlink()
        self.out.symlink_to(self.root/'does-not-exist')
        self.assertEqual(self.invoke()[0], 2)
        self.urlopen.assert_not_called()

    def test_aspect_warning_keeps_output_and_records_deviation(self):
        self.urlopen.return_value = self.response(self.payload('openrouter', self.image(size=(20, 20))))
        code, _, stderr = self.invoke()
        self.assertEqual(code, 0)
        self.assertIn('Warning:', stderr)
        self.assertIn('maximum 3%', stderr)
        self.assertTrue(self.out.is_file())
        self.assertFalse(self.sidecar()['aspect_ratio_check']['matches'])
        self.assertIn('output kept', self.sidecar()['warning'])

    def test_aspect_tolerance_boundary(self):
        for width, matches in ((206, True), (207, False)):
            out = self.root/f'width-{width}.png'
            self.urlopen.return_value = self.response(self.payload('openrouter', self.image(size=(width, 300))))
            code, _, stderr = self.invoke(output=out)
            self.assertEqual(code, 0)
            self.assertEqual(self.sidecar(out)['aspect_ratio_check']['matches'], matches)
            self.assertEqual(bool(stderr), not matches)

    def test_openrouter_url_download_without_key(self):
        self.urlopen.side_effect = [self.response({'data': [{'url': 'https://images.example.com/image.png'}], 'usage': {'cost': .08}}),
            self.response(self.image(fmt='JPEG'))]
        self.assertEqual(self.invoke()[0], 0)
        download = self.urlopen.call_args.args[0]
        self.assertEqual(download.full_url, 'https://images.example.com/image.png')
        self.assertEqual(download.header_items(), [])
        self.assertEqual(self.sidecar()['download_http_status'], 200)
        with Image.open(self.out) as image: self.assertEqual(image.format, 'PNG')

    def test_unsafe_download_urls_are_rejected(self):
        for index, url in enumerate(('file:///tmp/image.png', 'http://example.com/image', 'https://localhost/image',
            'https://127.0.0.1/image', 'https://169.254.169.254/image', 'https://user:pass@example.com/image')):
            self.urlopen.return_value = self.response({'data': [{'url': url}]})
            self.assertEqual(self.invoke(output=self.root/f'unsafe-{index}.png')[0], 2)
        self.assertEqual(self.urlopen.call_count, 6)

    def test_redirects_cannot_forward_api_keys(self):
        self.assertIsNone(backends.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.example.com'))

    def test_gemini_snake_case_image_and_non_stop_with_image(self):
        payload = {'candidates': [{'finishReason': 'MAX_TOKENS', 'content': {'parts': [
            {'inline_data': {'data': base64.b64encode(self.image()).decode()}}]}}]}
        self.urlopen.return_value = self.response(payload)
        self.assertEqual(self.invoke('gemini')[0], 0)

    def test_first_returned_image_only(self):
        payload = self.payload('openrouter')
        payload['data'].append({'b64_json': base64.b64encode(self.image(size=(60, 90))).decode()})
        self.urlopen.return_value = self.response(payload)
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.sidecar()['output']['size'], [20, 30])

    def test_invalid_api_image_and_malformed_response(self):
        for i, payload in enumerate(({'data': [{'b64_json': 'invalid!'}]}, {'data': [{'b64_json': 'aGVsbG8='}]}, b'not json', [])):
            self.urlopen.return_value = self.response(payload)
            code, _, stderr = self.invoke(output=self.root/f'invalid-{i}.png')
            self.assertEqual(code, 2)
            self.assertTrue(stderr)

    def test_invalid_job_shapes_and_indices(self):
        changes = ({'prompt': ''}, {'prompt': 12}, {'aspect_ratio': '3:4'}, {'aspect_ratio': []},
            {'references': []}, {'references': [None]}, {'references': [{**self.refs[0], 'index': True}]},
            {'references': [self.refs[0], self.refs[0]]}, {'references': [{**self.refs[0], 'index': 2}]},
            {'references': [{**self.refs[0], 'sha256': 'invalid'}]}, {'references': [{**self.refs[0], 'role': ''}]})
        for change in changes:
            with self.subTest(change=change):
                self.write_job(**change)
                self.assertEqual(self.invoke()[0], 2)
        self.job.write_text('[]')
        self.assertEqual(self.invoke()[0], 2)
        self.urlopen.assert_not_called()

    def test_invalid_timeout_and_model(self):
        for option, value in (('--timeout', '0'), ('--timeout', '-1'), ('--timeout', 'nan'), ('--timeout', 'inf'), ('--model', '')):
            self.assertEqual(self.invoke(extra=[option, value])[0], 2)
        self.urlopen.assert_not_called()

    def test_relative_reference_paths_are_relative_to_job(self):
        self.write_job(references=[{**ref, 'path': Path(ref['path']).name} for ref in self.refs])
        self.urlopen.return_value = self.response(self.payload('openrouter'))
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(self.sidecar()['references'], self.refs)

    def test_cli_argument_lists_instruction_and_defaults(self):
        for backend in ('codex', 'agy'):
            for override in (None, 'agent-model'):
                with self.subTest(backend=backend, override=override):
                    out = self.root/f'{backend}-{override}'/'image.png'
                    captured = {}
                    def agent(args, **kwargs):
                        captured['args'], captured['kwargs'] = args, kwargs
                        out.write_bytes(self.image(fmt='JPEG'))
                        if backend == 'codex': Path(args[args.index('-o')+1]).write_text('Created image')
                        return SimpleNamespace(returncode=0, stdout='Created image', stderr='')
                    self.run.side_effect = agent
                    with patch.dict(os.environ, {}, clear=True):
                        code, stdout, stderr = self.invoke(backend, ['--model', override] if override else (), out)
                    self.assertEqual((code, stdout, stderr), (0, f'{out}\n', ''))
                    args = captured['args']
                    instruction = args[-1] if backend == 'codex' else args[2]
                    self.assertEqual(captured['kwargs'], {'stdin': subprocess.DEVNULL, 'capture_output': True, 'text': True, 'timeout': 900})
                    self.assertIn('already authorized', instruction)
                    if backend == 'codex':
                        expected = ['codex', 'exec', '--skip-git-repo-check', '-s', 'workspace-write', '-c', 'approval_policy="never"',
                            '-c', 'model_reasoning_effort="low"', '-C', str(out.parent)]
                        for ref in self.refs: expected += ['-i', ref['path']]
                        expected += ['-o', args[args.index('-o')+1]]
                        if override: expected += ['-m', override]
                        expected += [instruction]
                    else:
                        expected = ['agy', '-p', instruction, '--dangerously-skip-permissions', '--add-dir', str(out.parent), '--add-dir', str(self.root)]
                        if override: expected += ['--model', override]
                    self.assertEqual(args, expected)
                    self.assertIn(self.prompt, instruction)
                    self.assertIn('built-in image generation tool', instruction)
                    self.assertIn('REFUSED:', instruction)
                    self.assertIn('Do not reword the prompt', instruction)
                    self.assertIn('Write no other files', instruction)
                    self.assertIn(str(out), instruction)
                    self.assertIn('2:3', instruction)
                    positions = [instruction.index(f'{ref["index"]}. {ref["role"]}: {ref["path"]}') for ref in self.refs]
                    self.assertEqual(positions, sorted(positions))
                    with Image.open(out) as image: self.assertEqual(image.format, 'PNG')
                    record = self.sidecar(out)
                    self.assertEqual(record['last_message'], 'Created image')
                    self.assertEqual(record['model'], override)
                    self.assertEqual(record['references'], self.refs)
                    self.assertIsNone(record['http_status'])
        self.urlopen.assert_not_called()

    def test_cli_refused_and_missing_output(self):
        for backend in ('codex', 'agy'):
            for refused in (True, False):
                with self.subTest(backend=backend, refused=refused):
                    message = 'REFUSED: safety restriction' if refused else 'No tool available'
                    def agent(args, **kwargs):
                        if backend == 'codex': Path(args[args.index('-o')+1]).write_text(message)
                        return SimpleNamespace(returncode=1, stdout=message, stderr='stderr details')
                    self.run.side_effect = agent
                    out = self.root/f'{backend}-{refused}.png'
                    code, stdout, stderr = self.invoke(backend, output=out)
                    self.assertEqual((code, stdout), (3 if refused else 2, ''))
                    self.assertIn(message, stderr)
                    self.assertEqual(self.sidecar(out)['last_message'], message)

    def test_cli_timeout_and_missing_executable(self):
        for backend in ('codex', 'agy'):
            for i, error in enumerate((subprocess.TimeoutExpired(backend, 7, output=b'partial output'), FileNotFoundError('missing executable'))):
                self.run.side_effect = error
                out = self.root/f'{backend}-error-{i}.png'
                code, _, stderr = self.invoke(backend, ['--timeout', '7', '--env-file', str(self.root/'not-read')], out)
                self.assertEqual(code, 2)
                self.assertIn('partial output' if i == 0 else 'missing executable', stderr)
                self.assertEqual(self.run.call_args.kwargs['timeout'], 7)

    def test_cli_invalid_image(self):
        for backend in ('codex', 'agy'):
            out = self.root/f'invalid-{backend}.png'
            def agent(args, **kwargs):
                out.write_bytes(b'not an image')
                return SimpleNamespace(returncode=0, stdout='Done', stderr='')
            self.run.side_effect = agent
            code, _, stderr = self.invoke(backend, output=out)
            self.assertEqual(code, 2)
            self.assertIn('not a valid image', stderr)

    def test_cli_refusal_with_invalid_output(self):
        for backend in ('codex', 'agy'):
            out = self.root/f'invalid-refused-{backend}.png'
            def agent(args, **kwargs):
                out.write_bytes(b'no image')
                return SimpleNamespace(returncode=0, stdout='REFUSED: safety block', stderr='')
            self.run.side_effect = agent
            code, _, stderr = self.invoke(backend, output=out)
            self.assertEqual(code, 3)
            self.assertIn('safety block', stderr)

    def test_no_image_null_fields_are_refusals(self):
        for backend, payload in (('openrouter', {'data': None}), ('openai', {'data': None}),
            ('gemini', {'promptFeedback': None, 'candidates': None})):
            self.urlopen.return_value = self.response(payload)
            out = self.root/f'null-{backend}.png'
            self.assertEqual(self.invoke(backend, output=out)[0], 3)

    def test_refusal_and_escaped_error_keys_are_redacted(self):
        key = "secret-'quoted'-\\value"
        for backend, name in backends.KEYS.items():
            out = self.root/f'escaped-{backend}.png'
            with patch.dict(os.environ, {name: key}):
                reason = f'blocked by safety: {key} {key!r} {json.dumps(key)}'
                self.urlopen.return_value = self.response({'error': {'message': reason}})
                code, stdout, stderr = self.invoke(backend, output=out)
            self.assertEqual(code, 3)
            text = stdout+stderr+out.with_suffix('.render.json').read_text()
            for variant in (key, repr(key)[1:-1], json.dumps(key)[1:-1]): self.assertNotIn(variant, text)
            self.assertIn('[REDACTED]', stderr)

    def test_reference_mime_types_and_separate_cli_directories(self):
        for ref, fmt in zip(self.refs, ('PNG', 'JPEG', 'WEBP')):
            directory = self.root/f'directory-{ref["index"]}'
            directory.mkdir()
            path = directory/'reference.image'
            path.write_bytes(self.image(fmt=fmt))
            ref.update(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        self.write_job()
        self.urlopen.return_value = self.response(self.payload('gemini'))
        self.assertEqual(self.invoke('gemini')[0], 0)
        parts = json.loads(self.urlopen.call_args.args[0].data)['contents'][0]['parts']
        self.assertEqual([part['inline_data']['mime_type'] for part in parts[:-1]], ['image/png', 'image/jpeg', 'image/webp'])
        out = self.root/'cli-directories.png'
        def agent(args, **kwargs):
            out.write_bytes(self.image())
            return SimpleNamespace(returncode=0, stdout='Done', stderr='')
        self.run.side_effect = agent
        self.assertEqual(self.invoke('agy', output=out)[0], 0)
        args = self.run.call_args.args[0]
        self.assertEqual([args[i+1] for i, arg in enumerate(args) if arg == '--add-dir'],
            [str(out.parent)]+[str(Path(ref['path']).parent) for ref in self.refs])

    def test_api_output_created_during_request_is_not_overwritten(self):
        def request(*args, **kwargs):
            self.out.write_bytes(b'keep existing output')
            return self.response(self.payload('openrouter'))
        self.urlopen.side_effect = request
        self.assertEqual(self.invoke()[0], 2)
        self.assertEqual(self.out.read_bytes(), b'keep existing output')

    def test_invalid_cli_symlink_preserves_target(self):
        target = self.root/'original.png'
        original = self.image('yellow')
        target.write_bytes(original)
        def agent(args, **kwargs):
            self.out.symlink_to(target)
            return SimpleNamespace(returncode=0, stdout='Done', stderr='')
        self.run.side_effect = agent
        self.assertEqual(self.invoke('agy')[0], 2)
        self.assertEqual(target.read_bytes(), original)

if __name__ == '__main__': unittest.main()
