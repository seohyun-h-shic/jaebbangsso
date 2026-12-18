#!/usr/bin/env python3
"""재빵소 파이 준비: 필요한 것을 설치하고 자동 실행을 등록한다. 파이에서 최초 1회 실행한다.

    python3 setup_pi.py            설치하고 등록한 뒤 바로 켠다
    python3 setup_pi.py --check    아무것도 바꾸지 않고 점검만 한다
    python3 setup_pi.py --remove   자동 실행을 없앤다 (파일은 지우지 않는다)

jaebbangso.py, jaebbangso.service 와 같은 폴더에 두고, sudo 없이 실행한다.
관리자 권한이 필요한 단계에서만 sudo 가 비밀번호를 물을 수 있다.
"""
from __future__ import annotations

import argparse
import getpass
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

UNIT = 'jaebbangso'
UNIT_PATH = f'/etc/systemd/system/{UNIT}.service'
PYTHON = '/usr/bin/python3'                 # apt 로 설치한 OpenCV 는 시스템 파이썬에 들어간다
CONSOLE = 'http://127.0.0.1:8081/status.json'
SAFE_PATH = re.compile(r'/[A-Za-z0-9._/@+-]+')
SAFE_USER = re.compile(r'[a-z_][a-z0-9_-]*')


def unit_text(template, user, folder, python=PYTHON):
    """jaebbangso.service 의 User 와 경로를 이 파이에 맞게 바꾼 내용을 돌려준다."""
    if not SAFE_USER.fullmatch(user):
        raise ValueError(f'사용자 이름에 쓸 수 없는 글자가 있습니다: {user}')
    if not SAFE_PATH.fullmatch(folder) or not SAFE_PATH.fullmatch(python):
        raise ValueError(f'폴더 경로에 빈칸이나 한글이 있으면 등록할 수 없습니다: {folder}\n'
                         '  예: /home/pi/jaebbangso 처럼 영문 폴더로 옮긴 뒤 다시 실행하세요.')
    folder = folder.rstrip('/')
    replaced = {'User': f'User={user}', 'WorkingDirectory': f'WorkingDirectory={folder}',
                'ExecStart': f'ExecStart={python} {folder}/jaebbangso.py'}
    rows, seen = [], set()
    for row in template.splitlines():
        key = row.split('=', 1)[0]
        if key in replaced and '=' in row:
            rows.append(replaced[key])
            seen.add(key)
        else:
            rows.append(row)
    if seen != set(replaced):
        raise ValueError('jaebbangso.service 의 형식이 예상과 다릅니다. 파일을 다시 받아 주세요.')
    return '\n'.join(rows) + '\n'


def user_unit_text(template, user, folder, python=PYTHON):
    """sudo 없이 등록하는 사용자 단위(systemctl --user)용 내용.

    사용자 단위는 이미 그 사용자로 돌기 때문에 User·SupplementaryGroups 를 쓸 수 없고(쓰면 켜지지 않는다),
    multi-user.target·network-online.target 도 없다. 그 줄만 빼고 바꾼다.
    """
    rows = []
    for row in unit_text(template, user, folder, python).splitlines():
        if row.startswith(('User=', 'SupplementaryGroups=', 'Wants=network-online', 'After=network-online')):
            continue
        rows.append('WantedBy=default.target' if row == 'WantedBy=multi-user.target' else row)
    text = '\n'.join(rows) + '\n'
    if 'WantedBy=default.target' not in rows:
        raise ValueError('jaebbangso.service 의 형식이 예상과 다릅니다. 파일을 다시 받아 주세요.')
    return text


def user_unit_path():
    return os.path.join(os.path.expanduser('~'), '.config', 'systemd', 'user', f'{UNIT}.service')


def run(command, quiet=False):
    """명령을 실행하고 성공했는지 돌려준다."""
    if not quiet:
        print('  $ ' + ' '.join(command), flush=True)
    try:
        return subprocess.run(command, check=False, stdout=subprocess.DEVNULL if quiet else None,
                              stderr=subprocess.DEVNULL if quiet else None).returncode == 0
    except OSError as problem:
        if not quiet:
            print(f'    실행하지 못했습니다: {problem}')
        return False


def output(command):
    try:
        done = subprocess.run(command, check=False, capture_output=True, text=True, timeout=10)
        return done.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def has_opencv():
    return run([PYTHON, '-c', 'import cv2, numpy'], quiet=True)


def usb_cameras(root='/sys/class/video4linux'):
    """USB로 꽂은 카메라의 /dev/video* 목록.

    파이 5는 카메라가 없어도 내장 장치(/dev/video19 이후)가 늘 보여서, /dev/video* 가 있다는 것만으로는 알 수 없다.
    """
    found = []
    for node in glob.glob(os.path.join(root, 'video*')):
        number = os.path.basename(node)[5:]
        if number.isdigit() and '/usb' in os.path.realpath(os.path.join(node, 'device')):
            found.append(int(number))
    return [f'/dev/video{number}' for number in sorted(found)]


def console_status(wait_seconds):
    """켜진 재빵소에게 상태를 묻는다. 답이 없으면 None."""
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            with urllib.request.urlopen(CONSOLE, timeout=2) as response:
                return json.load(response)
        except (OSError, ValueError):
            if time.monotonic() >= deadline:
                return None
            time.sleep(1)


def report(user, scope=''):
    """마지막 안내: 접속 주소, 카메라, 노트북에서 적을 주소. scope 는 사용자 단위일 때 '--user '."""
    status = console_status(20)
    print()
    if status is None:
        print('! 프로그램이 아직 답하지 않습니다. 아래로 이유를 확인하세요.')
        print(f'    systemctl {scope}status {UNIT}')
        print(f'    journalctl {scope}-u {UNIT} -n 30')
        return False
    address = status.get('address') or {}
    camera = status.get('camera') or {}
    url = address.get('url') or ''
    ip = address.get('ip') or ''
    print('재빵소가 켜졌습니다.')
    print('  학생 사이트      : ' + (url or '등록 안 됨 (python3 jaebbangso.py --set-upload)'))
    print('  파이 주소        : ' + (ip or '아직 없음 (Wi-Fi 연결을 확인하세요)'))
    print('  Wi-Fi            : ' + (address.get('ssid') or '확인하지 못함'))
    if camera.get('open'):
        print(f"  카메라           : 켜짐 ({camera.get('sourceWidth')}×{camera.get('sourceHeight')})")
    else:
        print('  카메라           : 아직 화면 없음' + (f" ({camera.get('error')})" if camera.get('error') else ''))
        print('                     USB 선을 확인하세요. 꽂으면 3초 안에 스스로 다시 연결합니다.')
    host = output(['hostname'])
    print()
    print('노트북의 console.command(맥) · console.cmd(Windows)에 적을 주소:')
    if ip:
        print(f'    {user}@{ip}')
    if host:
        print(f'    {user}@{host}.local   (주소가 바뀌어도 그대로 쓸 수 있다. 안 되면 위의 숫자 주소를 쓴다)')
    return True


def check_ssh(user):
    print()
    active = output(['systemctl', 'is-active', 'ssh']) == 'active' or output(['systemctl', 'is-active', 'sshd']) == 'active'
    if active:
        print('SSH: 켜져 있습니다.')
    else:
        print('! SSH가 꺼져 있습니다. 노트북에서 송출 콘솔을 열려면 켜야 합니다:')
        print('    sudo systemctl enable --now ssh')
    keys = os.path.expanduser('~/.ssh/authorized_keys')
    if not (os.path.isfile(keys) and os.path.getsize(keys) > 0):
        print('  노트북의 SSH 키가 아직 등록되지 않았습니다. README 2번의 "최초 1회 준비"를 따라 등록하면 비밀번호를 묻지 않습니다.')


def check_only(folder, user):
    print(f'폴더   : {folder}')
    print(f'사용자 : {user}')
    print('OpenCV : ' + ('있음' if has_opencv() else '없음 (설치 필요)'))
    cameras = usb_cameras()
    print('카메라 : ' + (', '.join(cameras[:4]) if cameras else '보이지 않음 (USB 선 확인)'))
    if os.path.isfile(user_unit_path()):
        enabled = output(['systemctl', '--user', 'is-enabled', UNIT]) or '등록 안 됨'
        active = output(['systemctl', '--user', 'is-active', UNIT]) or '꺼짐'
        linger = output(['loginctl', 'show-user', user, '-p', 'Linger', '--value'])
        print(f'자동 실행 : {enabled} / 지금 상태: {active}  (사용자 단위, 로그인 없이 켜기: {linger or "확인하지 못함"})')
    else:
        enabled = output(['systemctl', 'is-enabled', UNIT]) or '등록 안 됨'
        active = output(['systemctl', 'is-active', UNIT]) or '꺼짐'
        print(f'자동 실행 : {enabled} / 지금 상태: {active}')
    status = console_status(0)
    if status:
        print('학생 사이트 : ' + ((status.get('address') or {}).get('url') or '등록 안 됨'))
        print('파이 주소   : ' + ((status.get('address') or {}).get('ip') or '아직 없음'))
    check_ssh(user)
    return 0


def remove():
    print('자동 실행을 없앱니다.')
    path = user_unit_path()
    per_user, system = os.path.isfile(path), os.path.isfile(UNIT_PATH)
    if per_user:                                            # sudo 없이 등록한 것
        run(['systemctl', '--user', 'disable', '--now', UNIT])
        os.unlink(path)
        run(['systemctl', '--user', 'daemon-reload'])
    if system:
        run(['sudo', 'systemctl', 'disable', '--now', UNIT])
        run(['sudo', 'rm', '-f', UNIT_PATH])
        run(['sudo', 'systemctl', 'daemon-reload'])
    if not per_user and not system:
        print('등록된 자동 실행이 없습니다.')
        return 0
    print('없앴습니다. jaebbangso.py 와 저장된 설정(jaebbangso.json)은 그대로 있습니다.')
    return 0


def install_for_user(text, user):
    """sudo 없이 사용자 단위로 등록한다. 성공했는지 돌려준다."""
    path = user_unit_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as file:
        file.write(text)
    print(f'  {path} 에 적었습니다.')
    for step in (['systemctl', '--user', 'daemon-reload'],
                 ['systemctl', '--user', 'enable', UNIT],
                 ['systemctl', '--user', 'restart', UNIT]):
        if not run(step):
            print('! 등록하지 못했습니다. 위의 오류를 확인하세요.')
            return False
    # 로그인하지 않아도(전원만 켜도) 사용자 단위가 켜지려면 linger 가 필요하다.
    if output(['loginctl', 'show-user', user, '-p', 'Linger', '--value']) != 'yes':
        if not run(['loginctl', 'enable-linger', user]):
            print('  ! 전원을 켠 뒤 이 사용자로 로그인되어야 프로그램이 켜집니다(자동 로그인이면 그대로 됩니다).')
    return True


def install(folder, user, per_user=False):
    with open(os.path.join(folder, f'{UNIT}.service'), encoding='utf-8') as file:
        template = file.read()
    text = user_unit_text(template, user, folder) if per_user else unit_text(template, user, folder)
    other = UNIT_PATH if per_user else user_unit_path()
    if os.path.isfile(other):
        print(f'! 이미 다른 방식으로 등록돼 있습니다: {other}')
        print('  같은 포트를 두 번 열 수 없습니다. 먼저 python3 setup_pi.py --remove 로 없앤 뒤 다시 실행하세요.')
        return 1

    print('1/3 OpenCV 확인')
    if has_opencv():
        print('  이미 있습니다.')
    else:
        print('  없어서 설치합니다. 인터넷이 필요하고 몇 분 걸릴 수 있습니다.')
        run(['sudo', 'apt-get', 'update'])
        if not run(['sudo', 'apt-get', 'install', '-y', 'python3-opencv', 'python3-numpy']) or not has_opencv():
            print('! OpenCV를 설치하지 못했습니다. 인터넷 연결을 확인한 뒤 다시 실행하세요.')
            return 1

    print('2/3 카메라 확인')
    cameras = usb_cameras()
    print('  ' + (', '.join(cameras[:4]) if cameras else '! 카메라가 보이지 않습니다. 등록은 계속합니다. USB 선을 꽂으면 스스로 연결합니다.'))

    if per_user:
        print('3/3 자동 실행 등록 (sudo 없이, 사용자 단위)')
        if not install_for_user(text, user):
            return 1
        ok = report(user, '--user ')
        check_ssh(user)
        return 0 if ok else 1

    print('3/3 자동 실행 등록')
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', newline='\n', suffix='.service', delete=False) as file:
        file.write(text)
        temporary = file.name
    try:
        steps = (['sudo', 'install', '-m', '644', '-o', 'root', '-g', 'root', temporary, UNIT_PATH],
                 ['sudo', 'systemctl', 'daemon-reload'],
                 ['sudo', 'systemctl', 'enable', UNIT],
                 ['sudo', 'systemctl', 'restart', UNIT])
        for step in steps:
            if not run(step):
                print('! 등록하지 못했습니다. 위의 오류를 확인하세요.')
                print('  sudo 비밀번호를 모르면 sudo 없이 등록할 수 있습니다:  python3 setup_pi.py --user')
                return 1
    finally:
        os.unlink(temporary)

    ok = report(user)
    check_ssh(user)
    return 0 if ok else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description='재빵소 파이 준비: 설치와 자동 실행 등록')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--check', action='store_true', help='아무것도 바꾸지 않고 점검만')
    group.add_argument('--remove', action='store_true', help='자동 실행을 없앤다')
    group.add_argument('--user', action='store_true', help='sudo 없이 이 사용자의 자동 실행으로 등록 (sudo 비밀번호를 모를 때)')
    args = parser.parse_args(argv)

    if not sys.platform.startswith('linux') or not shutil.which('systemctl'):
        print('이 파일은 라즈베리 파이(Raspberry Pi OS)에서 실행합니다.')
        return 2
    if os.geteuid() == 0:
        print('sudo 없이 실행하세요:  python3 setup_pi.py\n(필요한 단계에서만 스스로 sudo 를 씁니다)')
        return 2
    folder = os.path.dirname(os.path.abspath(__file__))
    user = getpass.getuser()
    for name in ('jaebbangso.py', f'{UNIT}.service'):
        if not os.path.isfile(os.path.join(folder, name)):
            print(f'{name} 이 같은 폴더에 없습니다. 세 파일을 같은 폴더에 두고 다시 실행하세요.')
            return 2
    try:
        if args.check:
            return check_only(folder, user)
        if args.remove:
            return remove()
        return install(folder, user, per_user=args.user)
    except ValueError as problem:
        print(f'! {problem}')
        return 2
    except KeyboardInterrupt:
        print('\n중단했습니다.')
        return 130


if __name__ == '__main__':
    sys.exit(main())
