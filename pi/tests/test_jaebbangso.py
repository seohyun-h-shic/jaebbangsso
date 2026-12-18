"""재빵소 단위 테스트. OpenCV와 카메라 없이 돈다.

    python -m unittest discover -s booth/tests -v

인터넷 송출은 가짜 시계와 가짜 사이트로, 송출 콘솔은 가짜 카메라를 넣어 127.0.0.1의 빈 포트에서 확인한다.
"""
import argparse
import http.client
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import jaebbangso as jb  # noqa: E402

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeCamera:
    """송출 콘솔이 카메라에 묻는 것만 흉내 낸다. OpenCV를 쓰지 않는다."""

    FRAME = b'\xff\xd8' + b'jaebbangso-test-frame' * 40 + b'\xff\xd9'

    def __init__(self):
        self.enabled = True
        self.height, self.quality, self.crop, self.denoise = 720, 70, None, False

    def configure(self, height, quality, crop, denoise):
        self.height, self.quality, self.crop, self.denoise = height, quality, crop, denoise

    def source_size(self):
        return 1920, 1080

    def is_open(self):
        return self.enabled

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)

    def describe(self):
        return {'enabled': self.enabled, 'allowed': True, 'open': self.enabled, 'error': '', 'sample': False,
                'width': 1280, 'height': 720, 'sourceFps': 2.0, 'label': '가짜 카메라',
                'sourceWidth': 1920, 'sourceHeight': 1080}

    def snapshot(self, width=640):
        return self.FRAME if self.enabled else None


class ConsoleTests(unittest.TestCase):
    """파이가 여는 서버는 송출 콘솔 하나다. 이 기기(127.0.0.1)에서만 열린다."""

    def setUp(self):
        args = argparse.Namespace(admin_port=0)
        self.camera = FakeCamera()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.settings_path = str(Path(self.folder.name) / 'jaebbangso.json')
        self.built = jb.build(args, self.camera, settings_path=self.settings_path)
        self.app, self.admin = self.built
        self.admin_port = self.admin.server_address[1]
        threading.Thread(target=self.admin.serve_forever, kwargs={'poll_interval': .05}, daemon=True).start()

    def tearDown(self):
        self.app.stopping.set()
        self.admin.shutdown()
        self.admin.server_close()

    def request(self, method, path, headers=None, body=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.admin_port, timeout=5)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, dict((k.lower(), v) for k, v in response.getheaders()), response.read()
        finally:
            connection.close()

    def console(self, method, path, data=None, raw=None):
        body = raw if raw is not None else (json.dumps(data).encode() if data is not None else b'')
        headers = {'Content-Length': str(len(body)), 'Origin': f'http://127.0.0.1:{self.admin_port}'}
        status, headers, body = self.request(method, path, headers, body or None)
        return status, headers, body

    # ── 여는 포트 ──

    def test_only_the_console_is_opened_and_only_on_this_machine(self):
        self.assertEqual(len(self.built), 2)                         # 앱과 콘솔 서버 하나. 방문자용 서버(8080)는 없다
        self.assertEqual(self.admin.server_address[0], '127.0.0.1')
        source = Path(jb.__file__).read_text(encoding='utf-8')
        self.assertEqual(source.count('LimitedServer(('), 1)         # 서버를 만드는 곳은 build 한 곳뿐이다
        for gone in ('0.0.0.0', 'stream.mjpg', 'multipart/x-mixed-replace', 'libx264', 'import av', '/api/device/segment'):
            self.assertNotIn(gone, source, gone)
        for name in ('PublicHandler', 'SessionTable', 'Limits', 'INDEX_HTML', 'APP_JS', 'LiveStream', 'LiveSegmenter', 'split_boxes'):
            self.assertFalse(hasattr(jb, name), name)

    def test_visitor_screen_and_stream_paths_are_gone(self):
        for path in ('/stream.mjpg', '/stream.mjpg?t=' + 'a' * 32, '/app.js', '/api/status', '/api/session?t=' + 'a' * 32, '/admin',
                     '/' + 'a' * 600):
            self.assertEqual(self.console('GET', path)[0], 404, path)
        self.assertEqual(self.console('POST', '/api/watch')[0], 404)
        page = self.console('GET', '/')[2].decode() + self.console('GET', '/console.js')[2].decode()
        for gone in ('watchSeconds', 'cooldownSeconds', 'dailySeconds', 'maxViewers', 'sessionMib', 'maxFps', 'fViewers', 'stream'):
            self.assertNotIn(gone, page, gone)

    def test_security_headers(self):
        status, headers, body = self.console('GET', '/')
        self.assertEqual(status, 200)
        self.assertEqual(headers['x-content-type-options'], 'nosniff')
        self.assertEqual(headers['cache-control'], 'no-store')
        self.assertIn("frame-ancestors 'none'", headers['content-security-policy'])
        self.assertNotIn('access-control-allow-origin', headers)
        self.assertEqual(self.console('GET', '/nothing-here')[1]['content-security-policy'], jb.ADMIN_CSP)

    def test_admin_is_local_only_and_checks_host_and_origin(self):
        host = f'127.0.0.1:{self.admin_port}'
        status, headers, body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn('송출 콘솔', body.decode())
        self.assertIn("default-src 'none'", headers['content-security-policy'])
        self.assertIn("script-src 'self'", headers['content-security-policy'])
        # 다른 이름으로 들어온 요청(DNS 리바인딩)과 다른 사이트에서 보낸 요청은 막는다
        self.assertEqual(self.request('GET', '/', {'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.request('POST', '/camera/off', {'Content-Length': '0', 'Origin': 'http://evil.example'})[0], 403)
        self.assertTrue(self.camera.enabled)
        status, headers, _ = self.request('POST', '/camera/off', {'Content-Length': '0', 'Origin': 'http://' + host})
        self.assertEqual(status, 200)
        self.assertFalse(self.camera.enabled)
        self.assertEqual(self.request('POST', '/camera/on', {'Content-Length': '0'})[0], 200)
        self.assertTrue(self.camera.enabled)
        self.assertEqual(self.request('GET', '/snapshot.jpg')[2], FakeCamera.FRAME)
        # SSH로 다른 로컬 포트에 전달해도 열린다(포트 번호는 보지 않는다). 이름은 본다.
        self.assertEqual(self.request('GET', '/', {'Host': '127.0.0.1:18081'})[0], 200)
        self.assertEqual(self.request('GET', '/', {'Host': 'localhost:18081'})[0], 200)
        self.assertEqual(self.request('GET', '/', {'Host': '127.0.0.1.evil.example:8081'})[0], 403)
        # 다른 사이트의 페이지가 부른 요청은 받지 않는다. 주소창에 직접 친 것(none)과 콘솔 자신(same-origin)은 받는다.
        for site, expected in (('cross-site', 403), ('same-site', 403), ('none', 200), ('same-origin', 200)):
            self.assertEqual(self.request('GET', '/snapshot.jpg', {'Sec-Fetch-Site': site})[0], expected, site)
        self.assertEqual(self.request('POST', '/camera/off', {'Content-Length': '0', 'Sec-Fetch-Site': 'cross-site'})[0], 403)
        self.assertTrue(self.camera.enabled)

    # ── 송출 콘솔 ──

    def test_console_files_and_status(self):
        status, headers, body = self.console('GET', '/console.js')
        self.assertEqual(status, 200)
        self.assertIn('text/javascript', headers['content-type'])
        self.assertNotIn('localStorage', body.decode())
        self.assertNotIn('sessionStorage', body.decode())
        page = self.console('GET', '/')[2].decode()
        self.assertNotIn('type="url"', page)                     # 카메라 주소를 넣는 칸이 없다
        self.assertEqual(self.console('GET', '/font/jua.woff2')[2][:4], b'wOF2')
        state = json.loads(self.console('GET', '/status.json')[2])
        self.assertEqual(sorted(state), ['address', 'camera', 'ranges', 'service', 'settings', 'upload'])
        self.assertEqual(state['settings'], {'height': 720, 'quality': 70, 'denoise': False, 'crop': None})
        self.assertEqual(state['ranges'], {'height': [240, 1080], 'quality': [30, 95]})
        self.assertFalse(state['service'])
        self.assertEqual(state['upload'], {'configured': False, 'message': ''})    # 설정 파일이 없으면 올리지 않는다

    def test_font_has_the_logo_letters(self):
        try:
            from fontTools.ttLib import TTFont
        except ImportError:
            self.skipTest('fonttools가 없어 글꼴 글자 검사를 건너뜁니다')
        import io
        have = set(TTFont(io.BytesIO(jb.FONT_WOFF2)).getBestCmap())
        self.assertTrue(set(map(ord, '재빵소')) <= have)           # 송출 콘솔의 로고에 쓰는 글자

    def test_console_shows_upload_state_without_the_token(self):
        token = 'console-must-not-show-this-token'
        site = FakeSite()
        site.want = True
        self.app.uploader = jb.Uploader(UploadCamera(), 'https://site.example/api/device/frame', token, opener=site)
        with mock.patch('builtins.print'):
            self.app.uploader.step()
        body = self.console('GET', '/status.json')[2].decode()
        upload = json.loads(body)['upload']
        self.assertEqual((upload['configured'], upload['site'], upload['phase'], upload['reason'], upload['photos']),
                         (True, 'https://site.example/', 'ok', '', 1))
        self.assertNotIn(token, body)
        self.assertNotIn(token, self.console('GET', '/')[2].decode() + self.console('GET', '/console.js')[2].decode())

    def test_address_says_where_visitors_go_and_where_the_pi_is(self):
        announcer = jb.Announcer(8081, 'https://site.example/')
        with mock.patch.object(jb, 'find_address', return_value=('10.20.30.40', 'wlan0')), \
                mock.patch.object(jb, 'find_ssid', return_value='school'), mock.patch('builtins.print') as shown:
            announcer.check()
        self.assertEqual(announcer.current, {'url': 'https://site.example/', 'ip': '10.20.30.40', 'ifname': 'wlan0', 'ssid': 'school'})
        printed = shown.call_args[0][0]
        self.assertIn('https://site.example/', printed)
        self.assertIn('10.20.30.40', printed)
        self.assertNotIn(':8080', printed)                       # 파이가 Wi-Fi 쪽으로 여는 주소는 없다
        self.app.announcer = announcer
        self.assertEqual(json.loads(self.console('GET', '/status.json')[2])['address']['url'], 'https://site.example/')

    def test_qr_page_is_the_same_file_as_qr_html(self):
        status, headers, body = self.console('GET', '/qr')
        self.assertEqual(status, 200)
        self.assertEqual(body, (Path(jb.__file__).parent / 'qr.html').read_bytes())   # 다르면 tools/embed_qr.py 를 다시 실행한다
        self.assertIn("connect-src 'self'", headers['content-security-policy'])
        self.assertIn("default-src 'none'", headers['content-security-policy'])

    def test_settings_are_checked_applied_and_saved(self):
        status, _, body = self.console('POST', '/settings', {'height': 540, 'denoise': True, 'crop': [320, 0, 1280, 1080]})
        self.assertEqual(status, 200, body)
        self.assertTrue(json.loads(body)['saved'])
        self.assertEqual((self.camera.height, self.camera.denoise, self.camera.crop), (540, True, (320, 0, 1280, 1080)))
        self.assertEqual(self.camera.quality, 70)                                      # 보내지 않은 값은 그대로다
        saved = json.loads(Path(self.settings_path).read_text(encoding='utf-8'))
        self.assertEqual(saved, {'height': 540, 'quality': 70, 'denoise': True, 'crop': [320, 0, 1280, 1080]})
        self.assertEqual(jb.load_settings(self.settings_path), saved)
        # 영역을 없앤다
        self.assertEqual(self.console('POST', '/settings', {'crop': None})[0], 200)
        self.assertIsNone(self.camera.crop)

    def test_bad_settings_change_nothing(self):
        bad = ({'height': 100}, {'height': 2000}, {'quality': '70'}, {'height': 720.5}, {'quality': True},
               {'denoise': 1}, {'crop': [0, 0, 8, 8]}, {'crop': [-2, 0, 100, 100]},
               {'crop': [1000, 0, 1000, 500]}, {'crop': [0, 0, 100]}, {'cameraUrl': 'http://10.0.0.9/stream'},
               {'port': 9000}, {'watchSeconds': 90}, {'maxFps': 15}, {'maxViewers': 6}, [1, 2], 'text')
        for data in bad:
            status, _, body = self.console('POST', '/settings', data)
            self.assertEqual(status, 400, data)
            self.assertTrue(json.loads(body)['message'])
        self.assertEqual(self.console('POST', '/settings', raw=b'{not json')[0], 400)
        self.assertEqual(self.console('POST', '/settings', raw=b'{"height": 720' + b' ' * 5000 + b'}')[0], 413)
        self.assertEqual(self.app.settings()['height'], 720)
        self.assertFalse(Path(self.settings_path).exists())
        # 다른 사이트에서 보낸 요청은 받지 않는다
        headers = {'Content-Length': '14', 'Origin': 'http://evil.example'}
        self.assertEqual(self.request('POST', '/settings', headers, b'{"height":480}')[0], 403)
        self.assertEqual(self.app.settings()['height'], 720)

    def test_quit_and_restart(self):
        status, _, body = self.console('POST', '/restart')
        self.assertEqual(status, 409)                                                 # 자동 실행으로 켠 것이 아니면 거절
        self.assertFalse(self.app.quit.is_set())
        self.app.service = True
        # 서버는 응답을 먼저 보내고 나서 종료 표시를 켠다. 응답을 받은 직후에는 아직 꺼져 있을 수 있어 잠깐 기다린다
        # (파이의 Python 3.13에서 바로 확인하면 실패했다).
        self.assertEqual(self.console('POST', '/restart')[0], 200)
        self.assertTrue(self.app.quit.wait(2))
        self.assertEqual(self.app.exit_code, jb.RESTART_EXIT_CODE)
        self.app.quit.clear()
        self.assertEqual(self.console('POST', '/quit')[0], 200)
        self.assertTrue(self.app.quit.wait(2))
        self.assertEqual(self.app.exit_code, 0)


class SettingsFileTests(unittest.TestCase):
    def test_missing_and_broken_files_fall_back_to_defaults(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch('builtins.print'):
            path = Path(folder) / 'jaebbangso.json'
            self.assertEqual(jb.load_settings(str(path)), {})
            for text in ('{broken', '[1, 2]', '{"height": 5}', '{"unknown": 1}'):
                path.write_text(text, encoding='utf-8')
                self.assertEqual(jb.load_settings(str(path)), {}, text)
            path.write_text('{"height": 480, "crop": [0, 0, 640, 480]}', encoding='utf-8')
            self.assertEqual(jb.load_settings(str(path)), {'height': 480, 'crop': [0, 0, 640, 480]})

    def test_settings_saved_by_the_old_program_keep_what_still_exists(self):
        # 방문자 화면(8080)이 있던 때의 프로그램이 저장한 파일. 없어진 항목은 버리고 나머지는 살린다.
        old = {'watchSeconds': 60, 'cooldownSeconds': 30, 'dailySeconds': 300, 'maxViewers': 6, 'sessionMib': 64,
               'height': 540, 'quality': 60, 'maxFps': 15, 'denoise': True, 'crop': [192, 216, 1152, 540]}
        with tempfile.TemporaryDirectory() as folder, mock.patch('builtins.print') as shown:
            path = Path(folder) / 'jaebbangso.json'
            path.write_text(json.dumps(old), encoding='utf-8')
            saved = jb.load_settings(str(path))
            self.assertEqual(saved, {'height': 540, 'quality': 60, 'denoise': True, 'crop': [192, 216, 1152, 540]})
            shown.assert_not_called()                                                 # 기본값으로 떨어졌다는 안내가 없다
            args = jb.parse_args([])
            jb.use_saved_settings(args, saved)
            self.assertEqual((args.height, args.quality, args.denoise, args.crop), (540, 60, True, (192, 216, 1152, 540)))
            # 없어진 항목의 값이 이상해도 나머지를 살린다
            path.write_text(json.dumps({**old, 'maxFps': 'fast', 'watchSeconds': -1}), encoding='utf-8')
            self.assertEqual(jb.load_settings(str(path))['height'], 540)

    def test_command_options_come_before_the_saved_file(self):
        saved = {'height': 480, 'quality': 60, 'denoise': True, 'crop': [0, 0, 640, 480]}
        args = jb.parse_args(['--quality', '90'])
        self.assertEqual(args.given, {'quality'})
        jb.use_saved_settings(args, saved)
        self.assertEqual((args.height, args.quality, args.denoise, args.crop), (480, 90, True, (0, 0, 640, 480)))

    def test_option_ranges_match_the_console_ranges(self):
        for key, (low, high, default) in jb.SETTING_RANGES.items():
            option = '--' + jb.SETTING_OPTIONS[key].replace('_', '-')
            self.assertEqual(getattr(jb.parse_args([option, str(low)]), jb.SETTING_OPTIONS[key]), low)
            self.assertEqual(getattr(jb.parse_args([option, str(high)]), jb.SETTING_OPTIONS[key]), high)
            self.assertEqual(getattr(jb.parse_args([]), jb.SETTING_OPTIONS[key]), default)


class OptionTests(unittest.TestCase):
    def test_defaults_match_the_plan(self):
        args = jb.parse_args([])
        self.assertEqual((args.admin_port, args.camera_index), (8081, 0))
        self.assertEqual((args.height, args.quality, args.denoise, args.crop), (720, 70, False, None))
        self.assertFalse(args.sample)
        self.assertFalse(hasattr(args, 'port'))                  # 방문자용 포트는 없다

    def test_options_of_the_old_program_are_accepted_and_ignored(self):
        # 예전 실행 줄(자동 실행 파일을 손으로 고친 경우 등)이 그대로 넘겨도 멈추지 않는다.
        old = ['--port', '8080', '--watch-seconds', '90', '--cooldown', '30', '--daily-seconds', '300',
               '--max-viewers', '6', '--session-mib', '64', '--max-fps', '15']
        with mock.patch('builtins.print') as shown:
            args = jb.parse_args(old + ['--height', '540', '--admin-port', '8081'])
        self.assertEqual((args.height, args.quality, args.admin_port), (540, 70, 8081))
        self.assertEqual(args.given, {'height'})
        self.assertFalse(hasattr(args, 'port'))
        self.assertIn('무시', shown.call_args[0][0])
        with mock.patch('builtins.print') as shown:
            jb.parse_args([])
        shown.assert_not_called()

    def test_crop(self):
        self.assertEqual(jb.parse_args(['--crop', '320,0,1280,1080']).crop, (320, 0, 1280, 1080))
        with self.assertRaises(argparse.ArgumentTypeError):
            jb.parse_crop('1,2,3')
        with self.assertRaises(argparse.ArgumentTypeError):
            jb.parse_crop('-1,0,100,100')

    def test_module_does_not_need_opencv(self):
        self.assertIsNone(jb.cv2)                       # 불러오기만 해서는 OpenCV를 쓰지 않는다


class FakeCapture:
    def __init__(self):
        self.props, self.grabs = {}, 0

    def isOpened(self):
        return True

    def set(self, prop, value):
        self.props[prop] = value
        return True

    def get(self, prop):
        return self.props.get(prop, 0)

    def grab(self):
        self.grabs += 1
        return True

    def release(self):
        pass


class FakeCv2:
    CAP_V4L2, CAP_ANY = 200, 0
    CAP_PROP_FRAME_WIDTH, CAP_PROP_FRAME_HEIGHT, CAP_PROP_FPS, CAP_PROP_FOURCC, CAP_PROP_BUFFERSIZE = 3, 4, 5, 6, 38

    def __init__(self):
        self.capture, self.backend = FakeCapture(), None

    @staticmethod
    def VideoWriter_fourcc(*letters):
        return ''.join(letters)

    def VideoCapture(self, index, backend):
        self.backend = backend
        return self.capture


class CameraPowerTests(unittest.TestCase):
    """사이트가 닫혀 있는 동안에는 카메라 장치를 열지 않는다."""

    class Source:
        label = '가짜 카메라'
        opened = closed = 0

        def read(self):
            import numpy
            time.sleep(0.01)
            return numpy.zeros((90, 160, 3), dtype=numpy.uint8)

        def flush(self):
            pass

        def close(self):
            type(self).closed += 1

    def wait_for(self, check, seconds=3.0):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if check():
                return True
            time.sleep(0.02)
        return False

    @unittest.skipUnless(HAVE_NUMPY, 'numpy가 없으면 건너뛴다')
    def test_device_opens_only_while_allowed(self):
        source = self.Source
        source.opened = source.closed = 0

        def opener():
            source.opened += 1
            return source()

        camera = jb.Camera(0, False)
        camera._open = opener
        camera.set_allowed(False)                     # 인터넷 송출을 쓰면 이렇게 시작한다
        patcher = mock.patch('builtins.print')
        patcher.start()
        self.addCleanup(patcher.stop)
        camera.start()
        self.addCleanup(camera.close)
        time.sleep(0.3)
        self.assertEqual((source.opened, camera.latest(), camera.describe()['allowed']), (0, None, False))
        camera.set_allowed(True)                      # 사이트가 열렸다
        self.assertTrue(self.wait_for(lambda: camera.latest() is not None))
        self.assertEqual((source.opened, source.closed), (1, 0))
        camera.set_allowed(False)                     # 사이트가 닫혔다: 장치를 닫는다
        self.assertTrue(self.wait_for(lambda: source.closed == 1))
        self.assertIsNone(camera.latest())
        self.assertFalse(camera.is_open())


class CameraPaceTests(unittest.TestCase):
    """이어지는 영상을 만들지 않는다. 가장 새 화면 한 장만 메모리에 두고, 0.5초에 한 장만 받는다."""

    @unittest.skipUnless(HAVE_NUMPY, 'numpy가 없으면 건너뛴다')
    def test_camera_is_read_about_twice_a_second_whoever_watches(self):
        reads = []

        class Source:
            label = '가짜 카메라'

            def read(self):
                import numpy
                reads.append(time.monotonic())
                return numpy.zeros((90, 160, 3), dtype=numpy.uint8)

            def flush(self):
                pass

            def close(self):
                pass

        camera = jb.Camera(0, False)
        camera._open = Source
        with mock.patch('builtins.print'):
            camera.start()
            self.addCleanup(camera.close)
            time.sleep(1.3)
            count = len(reads)
        self.assertTrue(2 <= count <= 4, count)       # 0, 0.5, 1.0초 (30 FPS 카메라라면 39장을 읽었을 시간이다)
        self.assertEqual(camera.describe()['sourceFps'], 2.0)
        self.assertIsNotNone(camera.latest())

    def test_camera_has_no_stream_for_viewers(self):
        camera = jb.Camera(0, False)
        for gone in ('add_viewer', 'remove_viewer', 'wait_frame', 'hold', 'release', 'public_stream', 'thumbnail', 'difference'):
            self.assertFalse(hasattr(camera, gone), gone)
        self.assertEqual(sorted(camera.describe()), ['allowed', 'enabled', 'error', 'height', 'label', 'open', 'sample',
                                                     'sourceFps', 'sourceHeight', 'sourceWidth', 'width'])


class CameraSourceTests(unittest.TestCase):
    """진짜 카메라 없이, 카메라에 무엇을 요청하는지만 본다."""

    def open(self, platform):
        fake = FakeCv2()
        with mock.patch.object(jb, 'cv2', fake), mock.patch.object(jb.sys, 'platform', platform):
            source = jb.CameraSource(0)
            source.flush()
        return fake, source

    def test_pi_keeps_several_buffers_so_frames_are_not_dropped(self):
        # 버퍼 1개로는 파이 5 + Brio 300에서 30 FPS 카메라가 15 FPS로 읽혔다(2026-12-14 실측).
        fake, source = self.open('linux')
        self.assertEqual(fake.backend, FakeCv2.CAP_V4L2)
        self.assertGreaterEqual(fake.capture.props[FakeCv2.CAP_PROP_BUFFERSIZE], 3)
        self.assertEqual(fake.capture.props[FakeCv2.CAP_PROP_FOURCC], 'MJPG')
        self.assertEqual((fake.capture.props[3], fake.capture.props[4], fake.capture.props[5]), (1920, 1080, 30))
        # 쉬었다 읽을 때는 버퍼에 쌓인 묵은 프레임을 모두 버린다.
        self.assertEqual(fake.capture.grabs, fake.capture.props[FakeCv2.CAP_PROP_BUFFERSIZE])
        self.assertEqual(source.device_fps, 30.0)

    def test_other_systems_keep_one_buffer(self):
        fake, _ = self.open('darwin')
        self.assertEqual(fake.backend, FakeCv2.CAP_ANY)
        self.assertEqual(fake.capture.props[FakeCv2.CAP_PROP_BUFFERSIZE], 1)
        self.assertEqual(fake.capture.grabs, 1)


class UploadCamera:
    """인터넷 송출이 카메라에 묻는 것만 흉내 낸다. 화면은 숫자 하나다."""

    def __init__(self):
        self.frame = 10
        self.sample = False
        self.quality = 70
        self.sizes = {}             # 품질별 사진 크기(바이트). 없으면 1000
        self.encoded = 0            # 사진을 만든 횟수

    def latest(self):
        return self.frame

    def encode(self, frame, quality=None):
        self.encoded += 1
        return b'J' * self.sizes.get(quality or self.quality, 1000), 1280, 720


class FakeSite:
    """urlopen 자리에 넣는 가짜 사이트. 받은 요청을 적어 두고 정해 둔 답을 준다.

    GET /api/status        열려 있는지, 송출 설정
    GET /api/device/frame  지금 보는 사람이 있는지(want)
    POST /api/device/frame 사진 또는 살아 있다는 알림(?heartbeat=1)
    """

    def __init__(self, clock=None):
        self.clock = clock
        self.requests = []
        self.open, self.reason = True, 'open'
        self.want = False           # 지금 보는 사람이 있는가
        self.ask_fail = None        # 보는 사람이 있는지 묻는 요청에 낼 예외
        self.fail = None            # 올리기 요청에 낼 예외
        self.over = False           # 오늘 송출 시간을 다 썼다고 답한다
        self.closed = False         # 사진을 받지 않고 사이트가 닫혔다고 답한다
        self.took = 0.0             # 사진 한 장을 받는 데 걸리는 시간(초). 가짜 시계를 그만큼 돌린다
        self.broadcast = None       # 관리 화면에서 정한 송출 설정. None 이면 답에 넣지 않는다
        self.change_in = None       # 몇 초 뒤에 열리거나 닫히는지. None 이면 답에 넣지 않는다

    def __call__(self, request, timeout=None):
        self.requests.append(request)
        if request.get_method() == 'GET' and '/api/status' in request.full_url:
            answer = {'open': self.open, 'reason': self.reason}
            if self.change_in is not None:
                answer.update(serverNow=1_800_000_000_000, nextChangeAt=1_800_000_000_000 + int(self.change_in * 1000))
            if self.broadcast is not None:
                answer['broadcast'] = self.broadcast
            return FakeResponse(answer)
        if request.get_method() == 'GET':
            if self.ask_fail:
                raise self.ask_fail
            return FakeResponse({'ok': True, 'want': self.want})
        if self.fail:
            raise self.fail
        if 'heartbeat=1' in request.full_url:
            return FakeResponse({'ok': True, 'heartbeat': True})
        if self.clock and self.took:
            self.clock.advance(self.took)
        if self.closed:
            return FakeResponse({'ok': True, 'closed': True})
        if self.over:
            return FakeResponse({'ok': True, 'over': True})
        return FakeResponse({'ok': True, 'bytes': len(request.data)})

    def posts(self):
        return [request for request in self.requests if request.get_method() == 'POST']

    def photos(self):
        return [request for request in self.posts() if 'heartbeat=1' not in request.full_url]

    def beats(self):
        return [request for request in self.posts() if 'heartbeat=1' in request.full_url]

    def asks(self):
        return [r for r in self.requests if r.get_method() == 'GET' and '/api/status' not in r.full_url]

    def statuses(self):
        return [r for r in self.requests if r.get_method() == 'GET' and '/api/status' in r.full_url]


class FakeResponse:
    def __init__(self, data):
        self.body = json.dumps(data).encode()

    def read(self, _=None):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class UploadTests(unittest.TestCase):
    URL = 'https://site.example/api/device/frame'
    TOKEN = 'test-device-token-0123456789'

    def setUp(self):
        self.clock = FakeClock()
        self.camera = UploadCamera()
        self.site = FakeSite(self.clock)
        self.uploader = jb.Uploader(self.camera, self.URL, self.TOKEN, opener=self.site,
                                    clock=self.clock, wall=lambda: 1_800_000_000.0 + self.clock())
        patcher = mock.patch('builtins.print')      # 안내 출력은 테스트 결과를 어지럽히지 않게 막는다
        patcher.start()
        self.addCleanup(patcher.stop)

    def step(self, seconds=0.0):
        self.clock.advance(seconds)
        return self.uploader.step()

    # ── 보는 사람이 있을 때만 1초에 한 장 ──

    def test_nobody_watching_means_no_photo_only_a_heartbeat_every_30_seconds(self):
        self.step()
        for _ in range(59):                           # 29.5초 동안 아무도 보지 않는다
            self.step(0.5)
        self.assertEqual((len(self.site.photos()), len(self.site.beats()), self.camera.encoded), (0, 1, 0))
        self.step(0.5)
        self.assertEqual((len(self.site.photos()), len(self.site.beats())), (0, 2))
        beat = self.site.beats()[0]
        self.assertTrue(beat.full_url.endswith('/api/device/frame?heartbeat=1'))
        self.assertEqual(beat.data, b'{}')
        self.assertIsNone(beat.get_header('X-camera'))               # 카메라는 켜져 있다
        state = self.uploader.describe()
        self.assertEqual((state['phase'], state['want'], state['photos'], state['beats']), ('ready', False, 0, 2))
        # 보는 사람이 있는지는 5초마다, 사진을 올리는 그 주소에 장치 토큰으로 묻는다
        asks = self.site.asks()
        self.assertEqual(len(asks), 7)
        self.assertEqual((asks[0].full_url, asks[0].get_header('Authorization'), asks[0].data), (self.URL, 'Bearer ' + self.TOKEN, None))

    def test_someone_watching_gets_a_photo_every_second(self):
        self.site.want = True
        self.assertEqual(self.step(), 1.0)
        photo = self.site.photos()[0]
        self.assertEqual(photo.full_url, self.URL)
        self.assertEqual(photo.get_header('Authorization'), 'Bearer ' + self.TOKEN)
        self.assertEqual(photo.get_header('Content-type'), 'image/jpeg')
        self.assertEqual((photo.get_header('X-frame-width'), photo.get_header('X-frame-height')), ('1280', '720'))
        self.assertEqual(photo.get_header('X-bread-sample'), 'false')
        self.assertEqual(photo.get_header('X-captured-at'), str(int((1_800_000_000.0 + 1000.0) * 1000)))
        self.assertEqual(photo.data, b'J' * 1000)
        state = self.uploader.describe()
        self.assertEqual((state['phase'], state['want'], state['photos'], state['kb'], state['secondsAgo']), ('ok', True, 1, 1, 0))
        for _ in range(9):                            # 화면이 그대로여도 1초마다 새로 올린다
            self.assertEqual(self.step(1.0), 1.0)
        self.assertEqual((len(self.site.photos()), self.camera.encoded, len(self.site.beats())), (10, 10, 0))
        self.assertEqual(len(self.site.asks()), 4)    # 올리는 중에는 3초마다 아직 보는 사람이 있는지 묻는다(0, 3, 6, 9초)

    def test_the_time_spent_uploading_is_taken_off_the_wait(self):
        self.site.want, self.site.took = True, 0.3
        self.assertAlmostEqual(self.step(), 0.7)      # 시작에서 다음 시작까지 1초
        self.site.took = 5.0
        self.assertAlmostEqual(self.step(0.7), 0.05)  # 오래 걸렸으면 거의 바로 다음 장

    def test_photos_stop_when_the_last_viewer_leaves_and_come_back_within_two_seconds(self):
        self.site.want = True
        self.step()
        self.step(1)
        self.step(1)
        self.site.want = False                        # 마지막 시청자가 나갔다
        self.step(1)                                  # 3초: 물어보니 아무도 없다
        self.assertEqual((len(self.site.photos()), self.uploader.describe()['phase']), (3, 'ready'))
        asked = len(self.site.asks())
        for _ in range(12):
            self.step(0.5)                            # 6초 더
        self.assertEqual(len(self.site.photos()), 3)
        self.assertEqual(len(self.site.asks()), asked + 3)           # 조금 전까지 봤으니 2초마다 묻는다
        self.site.want = True                         # 다시 누가 보기 시작했다
        self.step(0.5)
        self.step(0.5)
        self.step(0.5)
        self.step(0.5)
        self.assertEqual(len(self.site.photos()), 4)  # 2초 안에 다시 올라간다
        self.assertEqual(self.uploader.describe()['phase'], 'ok')

    def test_after_two_quiet_minutes_the_site_is_asked_every_five_seconds(self):
        self.site.want = True
        self.step()
        self.site.want = False
        for _ in range(250):
            self.step(0.5)                            # 125초
        asked = len(self.site.asks())
        for _ in range(40):
            self.step(0.5)                            # 20초
        self.assertEqual(len(self.site.asks()), asked + 4)

    def test_photos_stop_if_the_site_cannot_be_asked_for_ten_seconds(self):
        self.site.want = True
        self.step()
        self.site.ask_fail = OSError('timed out')     # 보는 사람이 있는지 더는 확인되지 않는다
        for _ in range(11):
            self.step(1)                              # 11초까지는 올린다(마지막으로 답을 들은 지 10초 안에 물은 것까지)
        self.assertEqual(len(self.site.photos()), 12)
        for _ in range(5):
            self.step(1)
        self.assertEqual(len(self.site.photos()), 12)
        self.assertEqual((self.uploader.describe()['phase'], self.uploader.describe()['want']), ('ready', False))
        self.site.ask_fail = None
        for _ in range(3):
            self.step(1)
        self.assertGreater(len(self.site.photos()), 12)              # 다시 확인되면 이어서 올린다

    def test_daily_time_used_up_means_a_quiet_minute(self):
        self.site.want, self.site.over = True, True
        self.assertEqual(self.step(), 5.0)            # 사진을 보냈더니 오늘 시간을 다 썼다는 답이 왔다
        state = self.uploader.describe()
        self.assertEqual((state['phase'], state['photos'], state['want']), ('over', 0, False))
        for _ in range(11):
            self.step(5)                              # 55초 동안은 묻지도 올리지도 않고, 살아 있다고만 알린다
        self.assertEqual((len(self.site.asks()), len(self.site.photos()), len(self.site.beats())), (1, 1, 2))
        self.assertEqual(self.uploader.describe()['phase'], 'over')
        self.site.over = False                        # 날이 바뀌었거나 관리자가 시간을 늘렸다
        self.step(5)                                  # 60초 뒤 다시 묻고, 보는 사람이 있으면 올린다
        self.assertEqual((len(self.site.asks()), self.uploader.describe()['phase'], self.uploader.describe()['photos']), (2, 'ok', 1))

    def test_site_that_closed_meanwhile_is_checked_at_once_and_the_camera_goes_off(self):
        power = []
        self.uploader.on_power = power.append
        self.site.want, self.site.closed = True, True
        self.assertEqual(self.step(), 0.2)            # 사진을 보냈더니 사이트가 닫혔다는 답이 왔다
        self.assertEqual((power, len(self.site.statuses())), ([True], 1))
        self.site.open, self.site.reason = False, 'in_class'
        self.step(0.2)                                # 1분을 기다리지 않고 곧바로 사이트 상태를 다시 확인한다
        self.assertEqual((power, len(self.site.statuses())), ([True, False], 2))
        state = self.uploader.describe()
        self.assertEqual((state['phase'], state['reason'], state['photos'], state['want']), ('closed', 'in_class', 0, False))
        self.assertEqual(self.site.posts()[-1].get_header('X-camera'), 'off')

    # ── 방송 끔, 사이트 닫힘 ──

    def test_nothing_goes_up_while_broadcast_is_off(self):
        self.site.want = True
        self.camera.frame = None                      # 콘솔에서 방송을 껐거나 카메라가 멈췄다
        self.step()
        self.step(60)
        self.assertEqual((self.site.posts(), self.site.asks()), ([], []))   # 사이트가 열려 있는지는 묻지만, 그 밖에는 없다
        self.assertEqual(self.uploader.describe()['phase'], 'idle')
        self.camera.frame = 10                        # 다시 켜면 바로 묻고 올린다
        self.step(1)
        self.assertEqual(len(self.site.photos()), 1)

    def test_nothing_goes_up_while_the_site_is_closed(self):
        self.site.want = True
        self.site.open, self.site.reason = False, 'closed_hours'
        self.step()
        self.step(30)
        beats = self.site.posts()                     # 사진은 없고 "카메라 끄고 대기 중" 신호 하나뿐이다
        self.assertEqual([(b.get_header('X-camera'), 'heartbeat=1' in b.full_url) for b in beats], [('off', True)])
        self.assertEqual(self.site.asks(), [])        # 닫혀 있는 동안에는 보는 사람이 있는지도 묻지 않는다
        state = self.uploader.describe()
        self.assertEqual((state['phase'], state['reason'], state['photos']), ('closed', 'closed_hours', 0))
        self.site.open = True                         # 1분 뒤 다시 확인해 열렸으면 바로 묻고 올린다
        self.step(31)
        self.assertEqual(self.site.posts()[-1].get_header('Content-type'), 'image/jpeg')
        self.assertEqual(self.uploader.describe()['phase'], 'ok')

    def test_reopened_site_hears_from_the_pi_at_once_even_with_nobody_watching(self):
        self.site.open, self.site.reason = False, 'closed_hours'
        self.step()
        self.site.open = True
        self.step(60)
        last = self.site.posts()[-1]
        self.assertTrue('heartbeat=1' in last.full_url and last.get_header('X-camera') is None)
        self.assertEqual((self.uploader.describe()['phase'], len(self.site.photos())), ('ready', 0))

    def test_camera_device_follows_the_site(self):
        power = []
        self.uploader.on_power = power.append
        self.site.open, self.site.reason = False, 'camera_off'
        self.step()                                   # 닫혀 있다: 카메라를 끈다
        self.assertEqual(power, [False])
        self.step(30)
        self.assertEqual(power, [False])              # 같은 말을 되풀이하지 않는다
        self.site.open = True
        self.step(31)                                 # 관리자가 켰다: 1분 안에 카메라를 켠다
        self.assertEqual(power, [False, True])
        self.site.open, self.site.reason = False, 'closed_hours'
        self.step(60)                                 # 운영 시간이 끝났다
        self.assertEqual(power, [False, True, False])

    def test_camera_goes_off_at_the_minute_the_site_announced(self):
        power = []
        self.uploader.on_power = power.append
        self.site.change_in = 20                      # 20초 뒤 수업 시작이라고 사이트가 알려 줬다
        self.step()
        self.assertEqual(power, [True])
        self.site.change_in = None
        self.step(19)
        self.assertEqual(power, [True])
        asked = len(self.site.requests)
        self.site.open, self.site.reason = False, 'in_class'
        self.step(1)                                  # 그 시각: 사이트에 묻기 전에 먼저 끈다
        self.assertEqual(power, [True, False])
        self.assertEqual(len(self.site.requests), asked + 1)          # 대기 신호 하나뿐, 아직 묻지 않았다
        self.assertEqual(self.uploader.describe()['reason'], 'scheduled')
        wait = self.step(1)
        self.assertLessEqual(wait, 2.0)               # 다시 물을 때에 맞춰 깬다
        self.step(2)                                  # 3초 뒤 사이트에 확인한다(CDN 의 묵은 답을 피하는 주소로)
        gets = self.site.statuses()
        self.assertEqual(len(gets), 2)
        self.assertRegex(gets[-1].full_url, r'^https://site\.example/api/status\?pi=\d+$')
        self.assertEqual((power, self.uploader.describe()['reason']), ([True, False], 'in_class'))

    def test_camera_comes_back_when_the_site_says_the_break_started(self):
        power = []
        self.uploader.on_power = power.append
        self.site.open, self.site.reason, self.site.change_in = False, 'in_class', 12
        self.step()                                   # 수업 중: 12초 뒤 쉬는 시간
        self.assertEqual(power, [False])
        self.site.change_in = None
        self.assertLessEqual(self.step(8), 4.0)       # 5초씩 자다가도 열릴 시각에 맞춰 깬다
        self.site.open = True
        self.step(4)                                  # 그 시각: 켜는 것은 사이트의 답을 듣고 나서다
        self.assertEqual(power, [False])
        self.step(3)
        self.assertEqual(power, [False, True])

    def test_a_wrong_guess_is_corrected_by_the_site(self):
        power = []
        self.uploader.on_power = power.append
        self.site.change_in = 10
        self.step()
        self.site.change_in = None                    # 그 사이 관리자가 시간표를 껐다: 사이트는 계속 열려 있다
        self.step(10)
        self.assertEqual(power, [True, False])
        self.step(3)
        self.assertEqual(power, [True, False, True])

    def test_camera_stays_off_until_the_site_answers(self):
        power = []
        self.uploader.on_power = power.append
        real, self.uploader.opener = self.uploader.opener, mock.Mock(side_effect=OSError('인터넷 없음'))
        self.step()                                   # 막 켜졌는데 인터넷이 아직 없다
        self.assertEqual((power, self.uploader.describe()['phase']), ([], 'wait'))
        self.step(5)
        self.assertEqual(self.uploader.opener.call_count, 1)      # 10초마다 다시 묻는다
        self.step(5)
        self.assertEqual(self.uploader.opener.call_count, 2)
        self.uploader.opener = real
        self.step(10)                                 # 사이트가 열려 있다고 답한 뒤에야 켠다
        self.assertEqual(power, [True])
        self.assertEqual((len(self.site.beats()), len(self.site.photos())), (1, 0))   # 보는 사람이 없으니 알림만

    def test_standby_signal_goes_out_every_five_minutes_while_closed(self):
        self.site.open, self.site.reason = False, 'closed_hours'
        self.step()
        for _ in range(59):
            self.step(5)                              # 4분 55초
        self.assertEqual(len(self.site.posts()), 1)
        self.step(5)
        self.assertEqual(len(self.site.posts()), 2)
        self.assertTrue(all(b.get_header('X-camera') == 'off' for b in self.site.posts()))

    # ── 실패 ──

    def test_rejected_token_is_reported_and_retried_slowly(self):
        self.site.fail = jb.HTTPError(self.URL, 403, 'Forbidden', {}, None)
        self.assertEqual(self.step(), 5.0)
        self.assertEqual(self.step(5), 10.0)
        state = self.uploader.describe()
        self.assertEqual(state['phase'], 'error')
        self.assertIn('토큰', state['message'])
        self.site.fail = None
        self.step(10)
        self.assertEqual(self.uploader.describe()['phase'], 'ready')
        self.site.ask_fail = jb.HTTPError(self.URL, 401, 'Unauthorized', {}, None)    # 묻는 요청을 거절해도 알린다
        self.assertEqual(self.step(5), 5.0)
        self.assertIn('토큰', self.uploader.describe()['message'])

    def test_site_that_does_not_answer_the_question_gets_no_photo(self):
        # 예전 사이트(묻는 요청을 모른다, 405)나 잠깐의 오류에는 사진을 올리지 않고 알림만 보낸다.
        self.site.want = True
        self.site.ask_fail = jb.HTTPError(self.URL, 405, 'Method Not Allowed', {}, None)
        self.step()
        self.step(10)
        self.assertEqual((len(self.site.photos()), len(self.site.beats()), self.uploader.describe()['phase']), (0, 1, 'ready'))

    def test_network_failure_is_reported_and_the_next_try_goes_up(self):
        self.site.want = True
        self.site.fail = OSError('network down')
        self.assertEqual(self.step(), 5.0)
        self.assertIn('인터넷', self.uploader.describe()['message'])
        self.site.fail = None
        self.step(5)
        self.assertEqual((self.uploader.describe()['photos'], self.uploader.describe()['phase']), (1, 'ok'))

    def test_too_large_photo_is_made_smaller(self):
        self.site.want = True
        self.camera.sizes = {70: jb.UPLOAD_MAX_BYTES + 1, 60: 2000}
        self.step()
        self.assertEqual(len(self.site.photos()[0].data), 2000)

    def test_status_never_carries_the_token(self):
        self.site.want = True
        self.step()
        state = self.uploader.describe()
        self.assertEqual(sorted(state), ['beats', 'configured', 'kb', 'message', 'phase', 'photos', 'reason', 'remote',
                                         'secondsAgo', 'site', 'want'])
        self.assertNotIn(self.TOKEN, json.dumps(state))

    # ── 사이트 관리 화면에서 정한 송출 설정 ──

    REMOTE = {'height': 480, 'quality': 60, 'crop': [10, 20, 60, 50], 'dailyMinutes': 45, 'revision': 77}
    CLEAN = {'height': 480, 'quality': 60, 'crop': [10, 20, 60, 50], 'revision': 77}

    def test_settings_saved_while_the_camera_was_off_apply_when_it_comes_back(self):
        applied = []

        def on_config(remote):
            if self.camera.frame is None:
                return False                          # 카메라가 꺼져 있어 화면 크기를 모른다
            applied.append(remote['revision'])
            return True

        self.uploader.on_config = on_config
        self.site.want = True
        self.site.broadcast = dict(self.REMOTE)
        self.camera.frame = None
        self.step()
        self.assertEqual(applied, [])
        self.camera.frame = 10
        self.assertEqual(self.step(1), 1.0)           # 화면이 나오자마자 적용하고, 그 전 설정으로는 올리지 않는다
        self.assertEqual((applied, self.site.posts()), ([77], []))
        self.step(1)
        self.assertEqual(self.site.photos()[-1].get_header('X-broadcast-applied'), '77')

    def test_site_settings_are_applied_once_and_reported(self):
        seen = []
        self.uploader.on_config = lambda remote: seen.append(remote) or True
        self.site.want = True
        self.site.broadcast = dict(self.REMOTE)
        self.assertEqual(self.step(), 1.0)             # 받아서 적용하고, 새 화면을 기다린다
        self.assertEqual(len(self.site.posts()), 0)
        self.assertEqual(seen, [self.CLEAN])           # 높이·품질·영역·번호만 넘어간다
        self.step(1)
        self.assertEqual(self.site.photos()[0].get_header('X-broadcast-applied'), '77')
        self.assertEqual(self.uploader.describe()['remote'], 77)
        self.step(60)                                   # 같은 번호를 다시 받아도 또 적용하지 않는다
        self.assertEqual(len(seen), 1)

    def test_heartbeat_also_reports_the_applied_settings(self):
        self.uploader.on_config = lambda remote: True
        self.site.broadcast = dict(self.REMOTE)
        self.step()
        self.step(1)                                    # 보는 사람이 없어도 적용한 번호는 알림에 실려 간다
        self.assertEqual(self.site.beats()[0].get_header('X-broadcast-applied'), '77')

    def test_site_settings_wait_until_they_can_be_applied(self):
        answers = [False, False, True]
        self.uploader.on_config = lambda remote: answers.pop(0)
        self.site.want = True
        self.site.broadcast = dict(self.REMOTE)
        self.step()                                     # 아직 적용하지 못했다: 예전 설정 그대로 올린다
        self.assertEqual(self.site.photos()[0].get_header('X-broadcast-applied'), '0')
        self.assertEqual(self.step(1), 1.0)             # 사이트에 다시 묻지 않고, 다음 차례에 다시 적용해 본다
        self.assertEqual(len(self.site.statuses()), 1)
        self.step(1)
        self.assertEqual(self.site.photos()[-1].get_header('X-broadcast-applied'), '77')

    def test_unsaved_or_broken_site_settings_change_nothing(self):
        seen = []
        self.uploader.on_config = lambda remote: seen.append(remote) or True
        self.site.want = True
        for broken in ({**self.REMOTE, 'revision': 0}, {**self.REMOTE, 'height': 5000}, {**self.REMOTE, 'quality': '70'},
                       {**self.REMOTE, 'crop': [0, 0, 5, 50]}, {**self.REMOTE, 'crop': [60, 0, 50, 50]},
                       {**self.REMOTE, 'revision': True}, 'https://evil.example/', []):
            self.site.broadcast = broken
            self.step(60)
        self.assertEqual(seen, [])
        self.assertEqual(self.site.photos()[-1].get_header('X-broadcast-applied'), '0')

    def test_a_failing_setting_does_not_stop_the_upload(self):
        def explode(remote):
            raise ValueError('영역이 화면 밖')
        self.uploader.on_config = explode
        self.site.want = True
        self.site.broadcast = dict(self.REMOTE)
        self.step()
        self.assertEqual(self.uploader.describe()['photos'], 1)
        self.assertEqual(self.uploader.applied, 0)

    def test_only_numbers_for_the_picture_are_read_from_the_site(self):
        # 예전 사이트가 보내던 항목(사진 간격, 변화 기준, 영상)과 새 항목(하루 송출 시간)은 있어도 보지 않는다.
        old = {'height': 720, 'quality': 70, 'intervalSeconds': 2, 'threshold': 3, 'crop': None, 'video': True,
               'videoFps': 15, 'videoKbps': 300, 'videoDailyMinutes': 60, 'revision': 9}
        self.assertEqual(jb.check_remote_config(old), {'height': 720, 'quality': 70, 'crop': None, 'revision': 9})
        self.assertEqual(jb.check_remote_config({**old, 'video': 'yes', 'intervalSeconds': 'x', 'url': 'https://evil.example/'}),
                         {'height': 720, 'quality': 70, 'crop': None, 'revision': 9})
        self.assertEqual(jb.check_remote_config(self.REMOTE), self.CLEAN)
        self.assertIsNone(jb.check_remote_config({'quality': 70, 'crop': None, 'revision': 9}))


class RemoteSettingsTests(unittest.TestCase):
    def setUp(self):
        self.camera = FakeCamera()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = str(Path(self.folder.name) / 'jaebbangso.json')
        self.app = jb.App(self.camera, settings_path=self.path)

    def test_percent_crop_becomes_pixels_of_the_camera_picture(self):
        remote = jb.check_remote_config({'height': 480, 'quality': 60, 'crop': [10, 20, 60, 50], 'dailyMinutes': 45, 'revision': 3})
        self.assertTrue(self.app.apply_remote(remote))
        self.assertEqual((self.camera.height, self.camera.quality, self.camera.crop), (480, 60, (192, 216, 1152, 540)))
        self.assertFalse(self.camera.denoise)           # 사이트에서 정하지 않는 값은 그대로다
        saved = json.loads(Path(self.path).read_text(encoding='utf-8'))
        self.assertEqual((saved['height'], saved['crop']), (480, [192, 216, 1152, 540]))

    def test_whole_picture_clears_the_crop(self):
        self.camera.crop = (0, 0, 100, 100)
        remote = jb.check_remote_config({'height': 720, 'quality': 70, 'crop': [0, 0, 100, 100], 'revision': 4})
        self.assertIsNone(remote['crop'])
        self.assertTrue(self.app.apply_remote(remote))
        self.assertIsNone(self.camera.crop)

    def test_crop_waits_for_the_camera_size(self):
        self.camera.source_size = lambda: (0, 0)
        remote = jb.check_remote_config({'height': 720, 'quality': 70, 'crop': [10, 10, 50, 50], 'revision': 5})
        self.assertFalse(self.app.apply_remote(remote))
        self.assertEqual(self.camera.height, 720)

    def test_edge_crops_stay_inside_the_picture(self):
        self.assertEqual(jb.crop_from_percent([90, 90, 10, 10], (1280, 720)), [1152, 648, 128, 72])
        self.assertEqual(jb.crop_from_percent([0, 0, 10, 10], (160, 120)), [0, 0, 16, 16])


class UploadFileTests(unittest.TestCase):
    def test_address_must_be_https(self):
        self.assertEqual(jb.check_upload_url('https://jaebbangso.vercel.app'), ('https://jaebbangso.vercel.app/api/device/frame', None))
        self.assertEqual(jb.check_upload_url('https://jaebbangso.vercel.app/api/device/frame/')[0], 'https://jaebbangso.vercel.app/api/device/frame')
        self.assertEqual(jb.check_upload_url('http://127.0.0.1:8795')[0], 'http://127.0.0.1:8795/api/device/frame')
        for bad in ('', 'http://jaebbangso.vercel.app', 'ftp://x.example', 'https://user:pw@x.example', 'https://x.example/?a=1', 'https://x.example:port'):
            self.assertIsNone(jb.check_upload_url(bad)[0], bad)

    def read(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / jb.UPLOAD_FILE
            if text is not None:
                path.write_text(text, encoding='utf-8')
            return jb.read_upload_file(str(path))

    def test_missing_file_means_no_upload(self):
        self.assertEqual(self.read(None), (None, None, None))

    def test_file_is_read(self):
        url, token, problem = self.read("# 주석\nBREAD_UPLOAD_URL=https://site.example/api/device/frame\nBREAD_DEVICE_TOKEN='abcdefgh12345678'\n")
        self.assertEqual((url, token, problem), ('https://site.example/api/device/frame', 'abcdefgh12345678', None))

    def test_bad_file_is_refused_with_a_reason(self):
        for text in ('BREAD_UPLOAD_URL=https://site.example\n', 'BREAD_UPLOAD_URL=https://site.example\nBREAD_DEVICE_TOKEN=has space\n',
                     'BREAD_DEVICE_TOKEN=abcdefgh12345678\n'):
            url, token, problem = self.read(text)
            self.assertIsNone(url)
            self.assertIsNone(token)
            self.assertTrue(problem)

    def test_set_upload_saves_only_a_token_the_site_accepts(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch('builtins.print'), \
                mock.patch('builtins.input', return_value=''), mock.patch.object(jb.getpass, 'getpass', return_value='abcdefgh12345678'):
            path = Path(folder) / jb.UPLOAD_FILE
            with mock.patch.object(jb, 'upload_post', side_effect=jb.HTTPError('u', 403, 'Forbidden', {}, None)):
                self.assertEqual(jb.set_upload(str(path)), 1)
            self.assertFalse(path.exists())
            with mock.patch.object(jb, 'upload_post', return_value={'ok': True}) as post:
                self.assertEqual(jb.set_upload(str(path)), 0)
            self.assertEqual(post.call_args[0][0], 'https://jaebbangsso.vercel.app/api/device/frame?heartbeat=1')
            self.assertEqual(jb.read_upload_file(str(path)), ('https://jaebbangsso.vercel.app/api/device/frame', 'abcdefgh12345678', None))
            if sys.platform != 'win32':
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)     # 본인만 읽는다


class FakeSocket:
    """연결을 흉내 낸다. blocked 에 든 주소는 기다린 시간만큼 가짜 시계를 돌리고 실패한다."""

    def __init__(self, book):
        self.book, self.timeout, self.closed = book, None, False

    def settimeout(self, seconds):
        self.timeout = seconds

    def connect(self, target):
        self.book['tried'].append(target[0])
        if target[0] in self.book['blocked']:
            self.book['waited'] += self.timeout
            raise TimeoutError('timed out')

    def close(self):
        self.closed = True


class ConnectTests(unittest.TestCase):
    """사이트 이름이 가리키는 서버 두 곳 중 한 곳이 막힌 망(2026-12-17 학교)에서의 연결."""

    SITE = ('site.example', 443)

    def setUp(self):
        self.book = {'tried': [], 'blocked': {'10.0.0.1'}, 'waited': 0.0}
        self.order = ['10.0.0.1', '10.0.0.2']
        for memory in (jb._reached, jb._unreached):
            memory.clear()
            self.addCleanup(memory.clear)
        for name, fake in (('getaddrinfo', lambda *a, **k: [(2, 1, 6, '', (ip, 443)) for ip in self.order]),
                           ('socket', lambda *a, **k: FakeSocket(self.book))):
            patch = mock.patch.object(jb.socket, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_blocked_server_costs_two_seconds_once_not_ten_every_time(self):
        sock = jb.connect_any(self.SITE, timeout=10)
        self.assertEqual(self.book['tried'], ['10.0.0.1', '10.0.0.2'])
        self.assertEqual(self.book['waited'], jb.UPLOAD_CONNECT_TIMEOUT)     # 막힌 곳에서 10초가 아니라 2초만 기다린다
        self.assertEqual(sock.timeout, 10)                                    # 연결된 뒤에는 원래 제한 시간
        for _ in range(5):                                                    # 다음부터는 닿은 곳으로 바로 간다
            jb.connect_any(self.SITE, timeout=10)
        self.assertEqual(self.book['tried'][2:], ['10.0.0.2'] * 5)
        self.assertEqual(self.book['waited'], jb.UPLOAD_CONNECT_TIMEOUT)

    def test_the_remembered_server_is_tried_first_only_while_it_still_answers(self):
        jb.connect_any(self.SITE, timeout=10)
        self.book['blocked'] = {'10.0.0.2'}               # 닿던 곳이 막히고 다른 곳이 열렸다
        self.book['tried'].clear()
        jb.connect_any(self.SITE, timeout=10)
        self.assertEqual(self.book['tried'], ['10.0.0.2', '10.0.0.1'])
        self.book['tried'].clear()
        jb.connect_any(self.SITE, timeout=10)
        self.assertEqual(self.book['tried'], ['10.0.0.1'])

    def test_a_server_that_did_not_answer_goes_last_when_the_name_points_elsewhere(self):
        """이름이 가리키는 서버 묶음은 수십 초마다 바뀐다. 닿았던 곳이 답에 없어도 막힌 곳을 먼저 시도하지 않는다."""
        jb.connect_any(self.SITE, timeout=10)             # 10.0.0.1 이 막혔음을 알게 된다
        clock = mock.patch.object(jb.time, 'monotonic', return_value=jb.time.monotonic() + 60)
        clock.start()
        self.addCleanup(clock.stop)
        for self.order in (['10.0.0.1', '10.0.0.3'], ['10.0.0.1', '10.0.0.2'], ['10.0.0.1', '10.0.0.4']):
            self.book['tried'].clear()
            jb.connect_any(self.SITE, timeout=10)
            self.assertEqual(self.book['tried'], self.order[1:])
        self.assertEqual(self.book['waited'], jb.UPLOAD_CONNECT_TIMEOUT)     # 기다린 것은 처음 한 번뿐이다
        clock.stop()
        later = mock.patch.object(jb.time, 'monotonic', return_value=jb.time.monotonic() + jb.UPLOAD_UNREACHED_SECONDS + 1)
        later.start()
        self.addCleanup(later.stop)
        self.order, self.book['blocked'] = ['10.0.0.1', '10.0.0.5'], set()   # 시간이 지나면 다시 순서대로 시도한다
        self.book['tried'].clear()
        jb.connect_any(self.SITE, timeout=10)
        self.assertEqual(self.book['tried'], ['10.0.0.1'])

    def test_no_server_reachable_is_an_error_and_nothing_is_remembered(self):
        self.book['blocked'] = {'10.0.0.1', '10.0.0.2'}
        with self.assertRaises(OSError):
            jb.connect_any(self.SITE, timeout=10)
        self.assertEqual(jb._reached, {})
        self.order = []
        with self.assertRaises(OSError):
            jb.connect_any(self.SITE, timeout=10)

    def test_the_uploader_connects_this_way_by_default(self):
        uploader = jb.Uploader(UploadCamera(), 'https://site.example/api/device/frame', 'abcdefgh12345678')
        self.assertIs(uploader.opener, jb.urlopen)
        handler = next(h for h in jb.urlopen.__self__.handlers if isinstance(h, jb._SiteHandler))
        connection = jb._SiteConnection('site.example', timeout=10, context=handler._context)
        self.assertIs(connection._create_connection, jb.connect_any)


if __name__ == '__main__':
    unittest.main()
