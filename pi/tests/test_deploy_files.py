"""파이·노트북으로 옮기는 파일들의 형식 검사. 실제 파이·맥에서 실행하는 것을 대신하지는 못한다."""
import ast
import io
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

BOOTH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BOOTH))

import jaebbangso as jb  # noqa: E402
import setup_pi  # noqa: E402


def unit_values(text):
    """[Service] 같은 구역 이름 → [(키, 값), ...]"""
    sections, current = {}, None
    for row in text.splitlines():
        row = row.strip()
        if not row or row.startswith('#'):
            continue
        if row.startswith('['):
            current = sections.setdefault(row.strip('[]'), [])
        else:
            key, value = row.split('=', 1)
            current.append((key, value))
    return sections


class ServiceFileTests(unittest.TestCase):
    def setUp(self):
        self.text = (BOOTH / 'jaebbangso.service').read_text(encoding='utf-8')

    def test_template_matches_what_the_program_expects(self):
        service = unit_values(self.text)['Service']
        self.assertIn(('Environment', 'JAEBBANGSO_SERVICE=1'), service)       # 콘솔의 "다시 시작"이 이 값을 본다
        self.assertIn(('Restart', 'on-failure'), service)                     # 종료 코드 75 → 다시 켠다, 0 → 그대로 둔다
        self.assertNotIn(str(jb.RESTART_EXIT_CODE), dict(service).get('SuccessExitStatus', ''))
        self.assertNotIn(str(jb.RESTART_EXIT_CODE), dict(service).get('RestartPreventExitStatus', ''))
        self.assertEqual(unit_values(self.text)['Install'], [('WantedBy', 'multi-user.target')])

    def test_setup_fills_in_user_and_folder(self):
        text = setup_pi.unit_text(self.text, 'shic', '/home/shic/booth/')
        service = dict(unit_values(text)['Service'])
        self.assertEqual(service['User'], 'shic')
        self.assertEqual(service['WorkingDirectory'], '/home/shic/booth')
        self.assertEqual(service['ExecStart'], '/usr/bin/python3 /home/shic/booth/jaebbangso.py')
        self.assertNotIn('/home/pi', '\n'.join(row for row in text.splitlines() if not row.startswith('#')))
        self.assertTrue(text.endswith('\n'))
        self.assertNotIn('\r', text)
        # 고친 세 줄 말고는 그대로다
        changed = [a for a, b in zip(self.text.splitlines(), text.splitlines()) if a != b]
        self.assertEqual(len(changed), 3)

    def test_user_unit_drops_what_a_user_service_cannot_set(self):
        # sudo 없이 등록하는 사용자 단위(systemctl --user). User·SupplementaryGroups 가 남으면 켜지지 않는다.
        text = setup_pi.user_unit_text(self.text, 'shic', '/home/shic/jaebbangso')
        sections = unit_values(text)
        service = dict(sections['Service'])
        self.assertNotIn('User', service)
        self.assertNotIn('SupplementaryGroups', service)
        self.assertEqual(service['WorkingDirectory'], '/home/shic/jaebbangso')
        self.assertEqual(service['ExecStart'], '/usr/bin/python3 /home/shic/jaebbangso/jaebbangso.py')
        self.assertIn(('Environment', 'JAEBBANGSO_SERVICE=1'), sections['Service'])   # 콘솔의 "다시 시작"
        self.assertIn(('Restart', 'on-failure'), sections['Service'])
        self.assertEqual(sections['Install'], [('WantedBy', 'default.target')])
        self.assertNotIn('network-online', '\n'.join(row for row in text.splitlines() if not row.startswith('#')))
        self.assertNotIn('multi-user', '\n'.join(row for row in text.splitlines() if not row.startswith('#')))
        self.assertTrue(text.endswith('\n'))
        with self.assertRaises(ValueError):
            setup_pi.user_unit_text(self.text, 'shic', '/home/shic/my booth')

    def test_setup_refuses_paths_and_users_it_cannot_register(self):
        for user, folder in (('pi', '/home/pi/my booth'), ('pi', '/home/pi/재빵소'), ('pi', 'relative/path'),
                             ('pi', '/home/pi/a;rm -rf'), ('pi user', '/home/pi/x'), ('root\nUser=x', '/home/pi/x')):
            with self.assertRaises(ValueError, msg=(user, folder)):
                setup_pi.unit_text(self.text, user, folder)
        with self.assertRaises(ValueError):
            setup_pi.unit_text('[Service]\nUser=pi\n', 'pi', '/home/pi/x')      # 줄이 빠진 파일

    @unittest.skipIf(sys.platform.startswith('linux'), '파이가 아닌 곳에서만 확인한다')
    def test_setup_does_nothing_outside_the_pi(self):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(setup_pi.main([]), 2)
        self.assertIn('라즈베리 파이', out.getvalue())


class CameraListTests(unittest.TestCase):
    def test_only_usb_cameras_are_listed(self):
        # 파이 5는 카메라가 없어도 내장 장치(video19 이후)가 보인다. USB에 달린 것만 카메라로 센다.
        with tempfile.TemporaryDirectory() as root:
            base = Path(root)
            usb = base / 'devices/platform/axi/1000120000.pcie/usb1/1-1/1-1:1.0'
            soc = base / 'devices/platform/axi/1000880000.pisp_be'
            for folder in (usb, soc):
                folder.mkdir(parents=True)
            sysfs = base / 'class/video4linux'
            sysfs.mkdir(parents=True)
            for name, target in (('video10', usb), ('video0', usb), ('video1', usb), ('video19', soc), ('video20', soc)):
                (sysfs / name).mkdir()
                os.symlink(target, sysfs / name / 'device')
            (sysfs / 'videoX').mkdir()                                       # 번호가 아닌 이름은 건너뛴다
            self.assertEqual(setup_pi.usb_cameras(str(sysfs)), ['/dev/video0', '/dev/video1', '/dev/video10'])
            for name in ('video0', 'video1', 'video10'):
                os.unlink(sysfs / name / 'device')
            self.assertEqual(setup_pi.usb_cameras(str(sysfs)), [])           # 내장 장치만 남으면 "보이지 않음"
        self.assertEqual(setup_pi.usb_cameras('/nonexistent/video4linux'), [])


class FileFormatTests(unittest.TestCase):
    def test_line_endings_and_encoding(self):
        for name in ('jaebbangso.py', 'setup_pi.py', 'jaebbangso.service', 'console.command', 'qr.html'):
            data = (BOOTH / name).read_bytes()
            self.assertNotIn(b'\r', data, name)                               # 파이와 맥은 LF
            self.assertFalse(data.startswith(b'\xef\xbb\xbf'), name)
            data.decode('utf-8')
        cmd = (BOOTH / 'console.cmd').read_bytes()
        self.assertFalse(cmd.startswith(b'\xef\xbb\xbf'))                     # BOM이 있으면 첫 줄이 깨진다
        self.assertEqual(cmd.count(b'\n'), cmd.count(b'\r\n'))                # Windows 명령 파일은 CRLF
        self.assertTrue((BOOTH / 'console.command').read_bytes().startswith(b'#!/bin/bash\n'))

    def test_python_files_parse_as_python_3_9(self):
        for name in ('jaebbangso.py', 'setup_pi.py'):
            ast.parse((BOOTH / name).read_text(encoding='utf-8'), feature_version=(3, 9))

    def test_both_launchers_open_the_same_tunnel(self):
        mac = (BOOTH / 'console.command').read_text(encoding='utf-8')
        win = (BOOTH / 'console.cmd').read_text(encoding='utf-8')
        for text in (mac, win):
            self.assertIn('ExitOnForwardFailure=yes', text)
            self.assertRegex(text, r'-L "?127\.0\.0\.1:[$%]PORT%?:127\.0\.0\.1:[$%]REMOTE%?"? -- ')   # 노트북 안에서만 연다
            self.assertNotRegex(text, r'-L "?(0\.0\.0\.0|\*)')
            self.assertNotIn('StrictHostKeyChecking', text)                   # 호스트 키 확인을 끄지 않는다
            self.assertNotRegex(text, r'(?i)password|sshpass')
            self.assertIn('console-host.txt', text)
            self.assertIn('status.json', text)
        # 맥의 주소 검사는 글자 범위(A-Z)를 쓰지 않는다. en_US.UTF-8 에서 범위가 é·ô 같은 글자까지 통과시킨다.
        self.assertNotRegex(mac, r'\[!?[^\]\n]*[A-Za-z0-9]-[A-Za-z0-9]')
        self.assertEqual(re.findall(r'^PORT=(\d+)', mac, re.M), ['8081'])
        self.assertEqual(re.findall(r'^set "PORT=(\d+)"', win, re.M), ['8081'])


if __name__ == '__main__':
    unittest.main()
