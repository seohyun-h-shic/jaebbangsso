"""qr.html 이 만든 QR을 실제로 판독해 본다.

    python -m unittest discover -s booth/tests -v

헤드리스 크롬(또는 엣지)으로 qr.html 파일을 그대로 열고, 화면에 그려진 QR(SVG)을 꺼내
OpenCV의 QR 판독기로 읽어 입력한 주소와 같은지 확인한다.
크롬·엣지나 OpenCV가 없으면 건너뛴다(만드는 PC에서만 돌리는 테스트다).
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote

BOOTH = Path(__file__).resolve().parents[1]
PAGE = BOOTH / 'qr.html'

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = None


def find_browser():
    candidates = [
        Path(os.environ.get('LOCALAPPDATA', '')) / 'Google/Chrome/Application/chrome.exe',
        Path(os.environ.get('ProgramFiles', '')) / 'Google/Chrome/Application/chrome.exe',
        Path(os.environ.get('ProgramFiles(x86)', '')) / 'Microsoft/Edge/Application/msedge.exe',
        Path(os.environ.get('ProgramFiles', '')) / 'Microsoft/Edge/Application/msedge.exe',
        Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),        # 맥
        Path('/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'),
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    for name in ('chromium', 'chromium-browser', 'google-chrome', 'microsoft-edge'):
        found = shutil.which(name)
        if found:
            return found
    return None


BROWSER = find_browser()


def host_of_length(length):
    """영문·숫자로 된 길이 length 의 호스트명."""
    letters = 'jaebbangso0123456789breadcam'
    labels, left = [], length
    while left > 0:
        size = min(20, left)
        if left - size == 1:                    # 마지막에 점 하나만 남지 않게
            size -= 1
        labels.append((letters * 2)[len(labels):len(labels) + size])
        left -= size + 1
    return '.'.join(labels)


@unittest.skipUnless(BROWSER and cv2 is not None, '크롬·엣지 또는 OpenCV가 없어 QR 판독 테스트를 건너뜁니다')
class QrTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.profile = tempfile.mkdtemp(prefix='jaebbangso-qr-')

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.profile, ignore_errors=True)

    def open_page(self, fragment):
        url = PAGE.as_uri() + ('#' + quote(fragment, safe=':/.-') if fragment else '')
        done = subprocess.run(
            [BROWSER, '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
             '--disable-extensions', '--user-data-dir=' + self.profile, '--virtual-time-budget=2000', '--dump-dom', url],
            capture_output=True, timeout=90, check=False)
        return done.stdout.decode('utf-8', 'replace')

    def modules(self, dom):
        """화면의 QR(SVG)을 칸 배열로 되돌린다. (칸 배열, 버전, 어두운 색, 밝은 색)"""
        match = re.search(r'id="qrBox"[^>]*>(<svg.*?</svg>)', dom, re.S)
        self.assertIsNotNone(match, 'QR이 그려지지 않았습니다')
        svg = match.group(1)
        total = int(re.search(r'viewBox="0 0 (\d+) \1"', svg).group(1))
        light = re.search(r'<rect[^>]*fill="(#[0-9a-f]{6})"', svg).group(1)
        dark = re.search(r'<path[^>]*fill="(#[0-9a-f]{6})"', svg).group(1)
        grid = np.zeros((total, total), dtype=bool)
        for x, y, run in re.findall(r'M(\d+) (\d+)h(\d+)v1h-\d+z', re.search(r'<path d="([^"]+)"', svg).group(1)):
            grid[int(y), int(x):int(x) + int(run)] = True
        return grid, int(re.search(r'data-version="(\d+)"', svg).group(1)), dark, light

    def decode(self, grid, dark, light, scale=8, strict=False):
        """화면과 같은 색으로 그림을 만들어 판독한다.

        OpenCV의 기본 판독기가 무늬를 찾지 못하면(긴 주소 일부) 다른 판독기(Aruco 방식)로 한 번 더 읽는다.
        strict 이면 기본 판독기만 쓴다.
        """
        to_bgr = lambda color: [int(color[i:i + 2], 16) for i in (5, 3, 1)]
        image = np.empty(grid.shape + (3,), dtype=np.uint8)
        image[:] = to_bgr(light)
        image[grid] = to_bgr(dark)
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        text = cv2.QRCodeDetector().detectAndDecode(image)[0]
        if not text and not strict and hasattr(cv2, 'QRCodeDetectorAruco'):
            text = cv2.QRCodeDetectorAruco().detectAndDecode(image)[0]
        return text

    def check(self, typed, expected, version, strict=False):
        dom = self.open_page(typed)
        grid, shown_version, dark, light = self.modules(dom)
        self.assertEqual(shown_version, version)
        self.assertEqual(grid.shape[0], 17 + 4 * version + 8)            # 둘레의 빈 칸 4개씩
        self.assertFalse(grid[:4].any() or grid[-4:].any() or grid[:, :4].any() or grid[:, -4:].any())
        self.assertEqual((dark, light), ('#1f3329', '#fff8ec'))
        self.assertEqual(self.decode(grid, dark, light, strict=strict), expected)
        shown = re.search(r'id="addressText">([^<]*)<', dom).group(1)
        self.assertEqual(shown, expected.replace('http://', '').rstrip('/'))

    def test_ip_addresses_are_normalized_and_readable(self):
        # 실제로 쓰는 형태. 기본 판독기로만 읽는다.
        self.check('10.20.30.40', 'http://10.20.30.40/', 2, strict=True)      # 포트를 덧붙이지 않는다
        self.check('10.20.30.40:8080', 'http://10.20.30.40:8080/', 3, strict=True)
        self.check('http://10.20.30.40:8080/', 'http://10.20.30.40:8080/', 3, strict=True)
        self.check('192.168.45.185:8080', 'http://192.168.45.185:8080/', 3, strict=True)
        self.check('172.16.0.9:9000', 'http://172.16.0.9:9000/', 3, strict=True)
        self.check('10.0.0.5:8090', 'http://10.0.0.5:8090/', 3, strict=True)
        self.check('100.64.1.2', 'http://100.64.1.2/', 2, strict=True)

    def test_the_site_address_is_the_default(self):
        # 학생은 사이트에서만 본다. 처음 열면 사이트 주소가 들어가 있고, 그대로 만들면 그 주소가 QR이 된다.
        self.assertIn('value="https://jaebbangsso.vercel.app"', PAGE.read_text(encoding='utf-8'))
        self.check('https://jaebbangsso.vercel.app', 'https://jaebbangsso.vercel.app/', 3, strict=True)

    def test_every_version_from_1_to_10(self):
        # 주소 길이(바이트)로 버전이 정해진다. 오류 정정 Q의 한계: 11, 20, 32, 46, 60, 74, 86, 108, 130, 151
        for version, length in ((1, 11), (2, 20), (3, 32), (4, 46), (5, 60), (6, 74), (7, 86), (8, 108), (9, 130), (10, 150)):
            with self.subTest(version=version):
                host = host_of_length(length - len('http:///'))
                self.check(host, f'http://{host}/', version)

    def test_bad_addresses_make_no_qr(self):
        for typed in ('javascript:alert(1)', 'ftp://10.0.0.1/', 'http://user:pw@10.0.0.1/', '10.0.0.999', 'a b', 'x' * 180 + '.kr'):
            with self.subTest(typed=typed):
                dom = self.open_page(typed)
                self.assertNotIn('<svg', re.search(r'id="qrBox"[^>]*>(.*?)</div>', dom, re.S).group(1))
                self.assertRegex(dom, r'id="posterView"[^>]*hidden')

    def test_public_ip_needs_a_second_confirmation(self):
        dom = self.open_page('8.8.8.8')                 # 학교 Wi-Fi 안의 주소가 아니다: 바로 만들지 않는다
        self.assertRegex(dom, r'id="posterView"[^>]*hidden')

    def test_prints_on_one_a4_page(self):
        target = Path(self.profile) / 'print.pdf'
        subprocess.run(
            [BROWSER, '--headless=new', '--disable-gpu', '--no-first-run', '--disable-extensions',
             '--user-data-dir=' + self.profile, '--no-pdf-header-footer', '--print-to-pdf=' + str(target),
             PAGE.as_uri() + '#192.168.45.185:8080'],
            capture_output=True, timeout=90, check=False)
        pdf = target.read_bytes()
        self.assertEqual(len(re.findall(rb'/Type\s*/Page[^s]', pdf)), 1)
        box = [float(n) for n in re.search(rb'/MediaBox\s*\[([^\]]*)\]', pdf).group(1).split()]
        self.assertAlmostEqual(box[2], 595, delta=1)                     # A4 세로: 595 × 842 pt
        self.assertAlmostEqual(box[3], 842, delta=1)

    def test_page_loads_nothing_from_outside(self):
        page = PAGE.read_text(encoding='utf-8')
        self.assertIn("default-src 'none'", page)
        body = re.sub(r'/\* <jua-font> \*/.*?/\* </jua-font> \*/', '', page, flags=re.S)
        self.assertEqual(re.findall(r'(?:src|href)="(?!data:)[^"]*"', body), [])
        urls = set(re.findall(r'https?://[^\s"\'`<)\\]*', body))
        # SVG 이름공간, 주소 검사에 쓰는 글자, 처음에 넣어 두는 학생용 사이트 주소(글자일 뿐 불러오지 않는다)
        allowed = {'http://www.w3.org/2000/svg', 'http://', 'https://', 'https://jaebbangsso.vercel.app'}
        self.assertLessEqual(urls, allowed, urls - allowed)
        for word in ('localStorage', 'sessionStorage', 'indexedDB', 'document.cookie', 'XMLHttpRequest', 'innerHTML', 'eval('):
            self.assertNotIn(word, body)
        # 통신은 송출 콘솔에서 열렸을 때 같은 사이트의 /status.json 을 읽는 것 하나뿐이다
        self.assertEqual(re.findall(r'fetch\(([^,)]*)', body), ["'/status.json'"])
        self.assertIn("connect-src 'self'", page)
        self.assertIn("location.pathname === '/qr'", body)
        self.assertNotIn('type="password"', body)


if __name__ == '__main__':
    unittest.main()
