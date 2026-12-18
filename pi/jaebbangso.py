#!/usr/bin/env python3
"""재빵소: 자판기 앞 카메라 화면을 학생 사이트로 1초에 한 장씩 올리는 파이용 단일 파일.

    python3 jaebbangso.py            실제 카메라
    python3 jaebbangso.py --sample   카메라 없이 테스트 영상으로 시험

- 인터넷 송출: 같은 폴더에 jaebbangso-upload.env 가 있으면 방문자용으로 자른 화면을 학생 사이트
  (jaebbangsso.vercel.app)로 올린다. 사이트가 열려 있고 지금 보는 사람이 있을 때만 1초에 사진 한 장씩 올린다.
  등록은 python3 jaebbangso.py --set-upload. 없으면 아무것도 내보내지 않는다.
- 송출 콘솔(127.0.0.1:8081): 이 파이에서만 열린다. 방송 시작·중지, 화질·영역, QR 안내 화면, 종료
  담당자 노트북에서는 console.command(맥)·console.cmd(Windows)가 SSH로 이 포트를 가져온다.
- 파이가 Wi-Fi 쪽으로 여는 포트는 없다. 이어지는 영상(MJPEG·H.264)은 만들지 않고, 교내용 방문자 화면도 없다.
- 녹화하지 않는다. 사진은 메모리에서만 다루고 파일로 남기지 않는다.

필요한 것: Python 3.9 이상, OpenCV, NumPy
    sudo apt install -y python3-opencv python3-numpy
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import zlib
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from http.client import HTTPSConnection
from urllib.request import HTTPSHandler, Request, build_opener

cv2 = None  # 실제로 카메라를 쓸 때만 불러온다. 송출 로직 테스트는 OpenCV 없이 돈다.
np = None

RETRY_SECONDS = 3          # 카메라를 열지 못하면 이 간격으로 다시 시도한다
CAPTURE_INTERVAL = 0.5     # 촬영 간격 (2 FPS). 1초에 한 장 올릴 사진과 콘솔 미리보기에는 이 정도면 충분하다
FRESH_SECONDS = 5          # 마지막 프레임이 이보다 오래되면 카메라가 꺼진 것으로 본다
ADDRESS_CHECK_SECONDS = 10
MAX_CONNECTIONS = 8        # 송출 콘솔이 동시에 받는 연결 수


# ───────────────────────── 카메라 ─────────────────────────

def load_opencv():
    global cv2, np
    if cv2 is None:
        import cv2 as _cv2
        import numpy as _np
        cv2, np = _cv2, _np


class CameraSource:
    """USB 웹캠. 한 번 열어 계속 읽는다."""

    BUFFERS = 4                  # 리눅스(V4L2)에서 카메라 프레임을 받아 둘 자리 수

    def __init__(self, index, width=1920, height=1080, fps=30):
        backend = cv2.CAP_V4L2 if sys.platform.startswith('linux') else cv2.CAP_ANY
        self.camera = cv2.VideoCapture(index, backend)
        if not self.camera.isOpened():
            self.camera.release()
            raise RuntimeError(f'카메라 {index}번을 열 수 없습니다')
        # 크기와 속도를 정하기 전에 압축 전송(MJPG)을 먼저 요청한다.
        self.camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        self.camera.set(cv2.CAP_PROP_FPS, fps)
        # 버퍼가 1개면 한 장을 처리하는 동안 다음 장을 받을 자리가 없어 하나 걸러 버려진다
        # (파이 5 + Brio 300 실측: 1개 15 FPS, 4개 30 FPS). 묵은 프레임은 flush 가 버린다.
        self.buffers = self.BUFFERS if backend == cv2.CAP_V4L2 else 1
        self.camera.set(cv2.CAP_PROP_BUFFERSIZE, self.buffers)
        device_fps = self.camera.get(cv2.CAP_PROP_FPS)
        self.device_fps = round(device_fps, 1) if device_fps and math.isfinite(device_fps) else 0.0
        self.label = f'카메라 {index}번'

    def read(self):
        ok, frame = self.camera.read()
        if not ok or frame is None:
            raise RuntimeError('카메라에서 화면을 읽지 못했습니다')
        return frame

    def flush(self):
        for _ in range(self.buffers):
            self.camera.grab()   # 쉬는 동안 버퍼마다 쌓인 묵은 프레임을 버린다

    def close(self):
        self.camera.release()


class SampleSource:
    """--sample 전용 합성 영상. 실제 카메라가 아니라는 표시가 화면에 들어간다."""

    def __init__(self, width=1280, height=720, fps=30):
        self.width, self.height, self.fps = width, height, fps
        self.number = 0
        self.next_at = 0.0
        self.device_fps = float(fps)
        self.label = '테스트 영상'
        base = np.full((height, width, 3), (36, 40, 27), dtype=np.uint8)
        cv2.rectangle(base, (0, int(height * .84)), (width, height), (26, 29, 20), -1)
        left, right, top, bottom = int(width * .33), int(width * .67), int(height * .07), int(height * .88)
        cv2.rectangle(base, (left, top), (right, bottom), (49, 54, 36), -1)
        cv2.rectangle(base, (left, top), (right, bottom), (78, 88, 61), 3)
        shelf_left, shelf_right = left + 30, right - 100
        for row in range(5):
            y = top + 40 + row * int(height * .13)
            cv2.rectangle(base, (shelf_left, y), (shelf_right, y + int(height * .11)), (60, 68, 45), -1)
            for col in range(4):
                if (row * 3 + col) % 5 == 2:
                    continue             # 빈 칸
                x = shelf_left + 18 + col * int((shelf_right - shelf_left) / 4)
                cv2.rectangle(base, (x, y + 14), (x + 50, y + int(height * .11) - 10), (143, 181, 232), -1)
        cv2.rectangle(base, (right - 80, top + 40), (right - 30, top + 190), (78, 88, 61), -1)
        self.base = base
        self.lamp = (right - 80, top + 215, right - 30, top + 245)

    def read(self):
        # 실제 카메라처럼 일정한 간격으로 프레임을 내놓는다 (처리에 걸린 시간만큼 덜 쉰다).
        now = time.monotonic()
        self.next_at = max(self.next_at + 1 / self.fps, now)
        time.sleep(self.next_at - now)
        self.number += 1
        frame = self.base.copy()
        glow = 150 + int(90 * math.sin(self.number / 12))
        x0, y0, x1, y1 = self.lamp
        cv2.rectangle(frame, (x0, y0), (x1, y1), (164, glow, 111), -1)
        x = 40 + (self.number * 9) % max(1, self.width - 120)
        cv2.circle(frame, (x, self.height - 50), 18, (120, 220, 255), -1)
        cv2.putText(frame, 'TEST VIDEO - NOT A REAL CAMERA', (30, 52), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, time.strftime('%H:%M:%S') + f'  #{self.number}', (30, 92), cv2.FONT_HERSHEY_SIMPLEX, .8, (200, 230, 215), 2, cv2.LINE_AA)
        return frame

    def flush(self):
        pass

    def close(self):
        pass


class Camera:
    """촬영 스레드 하나가 카메라를 소유한다. 실패하면 종료하지 않고 다시 연다.

    0.5초마다 한 장을 받아 메모리에 둔다(가장 새 화면 하나뿐이다). 사진(JPEG)은 올릴 때 Uploader 가 만든다.
    이어지는 영상은 만들지 않는다. 실제 카메라가 실패해도 테스트 영상으로 바꾸지 않는다.
    """

    def __init__(self, index=0, sample=False, height=720, quality=70, crop=None, denoise=False):
        self.index, self.sample = index, sample
        self.height, self.quality = height, quality
        self.crop, self.denoise = crop, denoise
        self.cond = threading.Condition()
        self.enabled = True
        self.allowed = True          # 사이트가 열려 있는지. 인터넷 송출을 쓰면 사이트가 열릴 때만 True 가 된다
        self.raw = None              # 내보낼 영역만 자른 화면
        self.full = None             # 자르기 전 화면. 송출 콘솔의 미리보기에만 쓴다
        self.raw_at = 0.0
        self.error = ''
        self.info = {'width': 0, 'height': 0, 'sourceFps': 0.0, 'label': '', 'sourceWidth': 0, 'sourceHeight': 0}
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self.run, name='camera', daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        with self.cond:
            self.cond.notify_all()
        self.thread.join(timeout=5)

    def set_enabled(self, enabled):
        with self.cond:
            self.enabled = bool(enabled)
            if not self.enabled:
                self.raw = None
                self.full = None
            self.cond.notify_all()
        self.wake.set()

    def set_allowed(self, allowed):
        """사이트가 닫혀 있으면(운영 시간 밖, 관리자가 끔) 카메라 장치 자체를 닫아 둔다."""
        with self.cond:
            self.allowed = bool(allowed)
            if not self.allowed:
                self.raw = None
                self.full = None
            self.cond.notify_all()
        self.wake.set()

    def configure(self, height, quality, crop, denoise):
        """송출 콘솔에서 화질과 영역을 바꾼다. 다음 화면부터 적용된다."""
        with self.cond:
            self.height, self.quality = height, quality
            self.crop, self.denoise = crop, denoise
            self.info.update(width=0, height=0)
        self.wake.set()

    def source_size(self):
        with self.cond:
            return self.info['sourceWidth'], self.info['sourceHeight']

    def is_open(self):
        with self.cond:
            return (self.enabled and self.allowed and self.raw is not None
                    and time.monotonic() - self.raw_at < FRESH_SECONDS)

    def describe(self):
        with self.cond:
            fresh = self.raw is not None and time.monotonic() - self.raw_at < FRESH_SECONDS
            return {'enabled': self.enabled, 'allowed': self.allowed,
                    'open': self.enabled and self.allowed and fresh, 'error': self.error,
                    'sample': self.sample, **self.info}

    def latest(self):
        """방문자용으로 자른 최신 화면. 방송이 꺼졌거나 카메라가 멈췄으면 None. 인터넷 송출이 쓴다."""
        with self.cond:
            fresh = (self.enabled and self.allowed and self.raw is not None
                     and time.monotonic() - self.raw_at < FRESH_SECONDS)
            return self.raw if fresh else None

    def encode(self, frame, quality=None):
        """올릴 사진 한 장(JPEG 바이트, 너비, 높이)을 만든다. 메모리에서만 만들고 파일로 쓰지 않는다."""
        return self._encode(frame, quality)

    def snapshot(self, width=640):
        """송출 콘솔용 정지 화면(자르기 전 전체)."""
        with self.cond:
            frame = self.full if self.full is not None else self.raw
        if frame is None:
            return None
        height = max(1, round(frame.shape[0] * width / frame.shape[1]))
        small = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
        ok, jpeg = cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 70])
        return jpeg.tobytes() if ok else None

    def _open(self):
        return SampleSource() if self.sample else CameraSource(self.index)

    def _crop(self, frame):
        crop = self.crop
        if not crop:
            return frame
        x, y, w, h = crop
        height, width = frame.shape[:2]
        x, y = min(max(0, x), width - 2), min(max(0, y), height - 2)
        return frame[y:min(height, y + h), x:min(width, x + w)]

    def _encode(self, frame, quality=None):
        height, width = frame.shape[:2]
        if height > self.height:
            width = max(2, round(width * self.height / height / 2) * 2)
            frame = cv2.resize(frame, (width, self.height), interpolation=cv2.INTER_AREA)
        if self.denoise:
            frame = cv2.bilateralFilter(frame, 5, 35, 35)
        ok, jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, quality or self.quality])
        if not ok:
            raise RuntimeError('JPEG 인코딩에 실패했습니다')
        return jpeg.tobytes(), frame.shape[1], frame.shape[0]

    def run(self):
        source = None
        last_error = None
        while not self.stop.is_set():
            if not (self.enabled and self.allowed):
                if source is not None:
                    with suppress(Exception):
                        source.close()
                    source = None
                    print('[카메라] 카메라를 껐습니다.', flush=True)
                self.wake.wait(CAPTURE_INTERVAL)
                self.wake.clear()
                continue
            try:
                if source is None:
                    source = self._open()
                    print(f'[카메라] {source.label} 연결됨', flush=True)
                full = source.read()
                if full is None or full.size == 0:
                    raise RuntimeError('카메라에서 빈 화면을 받았습니다')
                frame = self._crop(full)
                if frame.size == 0:
                    frame = full                 # 영역이 화면 밖이면 전체를 내보낸다
                self.error, last_error = '', None
            except Exception as error:  # noqa: BLE001 - 어떤 실패든 종료하지 않고 다시 연다
                self.error = str(error) or error.__class__.__name__
                if source is not None:
                    with suppress(Exception):
                        source.close()
                    source = None
                with self.cond:
                    self.raw = None
                    self.full = None
                    self.cond.notify_all()
                if self.error != last_error:
                    print(f'[카메라] {self.error}. {RETRY_SECONDS}초마다 다시 시도합니다.', flush=True)
                    last_error = self.error
                self.stop.wait(RETRY_SECONDS)
                continue

            now = time.monotonic()
            with self.cond:
                self.raw, self.full, self.raw_at = frame, full, now
                self.info['label'] = source.label
                self.info['sourceWidth'], self.info['sourceHeight'] = full.shape[1], full.shape[0]
                self.info['sourceFps'] = round(1 / CAPTURE_INTERVAL, 1)
                if not self.info['width']:
                    scale = min(1.0, self.height / frame.shape[0])
                    self.info['width'], self.info['height'] = round(frame.shape[1] * scale), round(frame.shape[0] * scale)
            self.wake.wait(CAPTURE_INTERVAL)     # 다음 장까지 쉰다. 그동안 쌓인 묵은 화면은 버린다
            self.wake.clear()
            with suppress(Exception):
                source.flush()
        if source is not None:
            with suppress(Exception):
                source.close()


# ───────────────────────── 접속 주소 안내 ─────────────────────────

def _run(command):
    try:
        # 출력이 파이의 언어 설정에 따라 바뀌지 않게 한다 (nmcli 의 yes/no 가 번역된다).
        done = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=3,
                              check=False, env={**os.environ, 'LC_ALL': 'C.UTF-8', 'LANGUAGE': 'C'})
        return done.stdout if done.returncode == 0 else ''
    except (OSError, subprocess.SubprocessError):
        return ''


def find_address():
    """(IPv4, 인터페이스 이름). wlan 으로 시작하는 인터페이스를 먼저 고른다."""
    found = []
    for row in _run(['ip', '-4', '-o', 'addr', 'show', 'scope', 'global']).splitlines():
        match = re.match(r'\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)/', row)
        if match:
            found.append((match.group(2), match.group(1)))
    found.sort(key=lambda item: (not item[1].startswith('wl'), item[1]))
    if found:
        return found[0]
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(('10.255.255.255', 1))     # 패킷을 보내지 않는다. 나가는 주소만 알아낸다
        return probe.getsockname()[0], ''
    except OSError:
        return '', ''
    finally:
        probe.close()


def find_ssid():
    name = _run(['iwgetid', '-r']).strip()
    if name:
        return name
    for row in _run(['nmcli', '-t', '-f', 'active,ssid', 'dev', 'wifi']).splitlines():
        if row.startswith('yes:'):
            return row[4:].replace('\\:', ':').replace('\\\\', '\\').strip()
    return ''


class Announcer:
    """시작할 때와 파이의 주소가 바뀔 때 주소를 크게 출력한다.

    url 은 방문자가 여는 주소(학생 사이트)다. 인터넷 송출을 등록하지 않았으면 비어 있다.
    송출 콘솔의 QR 안내 화면이 이 값으로 QR 을 만든다. 파이 자신은 Wi-Fi 쪽으로 여는 포트가 없다.
    """

    def __init__(self, admin_port, site=''):
        self.admin_port, self.site = admin_port, site
        self.current = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name='address', daemon=True)

    def snapshot(self):
        ip, ifname = find_address()
        return {'url': self.site, 'ip': ip, 'ifname': ifname, 'ssid': find_ssid()}

    def announce(self, changed=False):
        info = self.current or {}
        bar = '═' * 46
        rows = [bar, '  재빵소 실행 중' + ('  (파이의 주소가 바뀌었습니다)' if changed else '')]
        rows.append('  학생 사이트 ' + (info.get('url') or '등록 안 됨 (python3 jaebbangso.py --set-upload)'))
        if info.get('ip'):
            rows.append(f"  파이 주소   {info['ip']}" + (f" ({info['ifname']})" if info.get('ifname') else '')
                        + '  (노트북의 console 접속용)')
            rows.append(f"  Wi-Fi       {info.get('ssid') or '확인하지 못함'}")
        else:
            rows.append('  파이 주소   아직 없음. Wi-Fi 연결을 확인하세요.')
        rows += [f'  송출 콘솔   http://127.0.0.1:{self.admin_port}/  (이 파이에서만)', bar]
        print('\n' + '\n'.join(rows) + '\n', flush=True)

    def check(self):
        latest = self.snapshot()
        if latest != self.current:
            changed = self.current is not None and latest.get('ip') != self.current.get('ip')
            first = self.current is None
            self.current = latest
            if first or changed:
                self.announce(changed)

    def run(self):
        while not self.stop.wait(ADDRESS_CHECK_SECONDS):
            self.check()


# ───────────────────────── 인터넷 송출 ─────────────────────────
# 방문자용으로 자른 화면을 학생 사이트(Vercel)로 올린다. 설정 파일이 없으면 아무것도 내보내지 않는다.
# 받는 곳은 사이트의 /api/device/frame 하나다(Bearer 토큰). POST: 사진 또는 살아 있다는 알림, GET: 보는 사람이 있는지.
# 장치 토큰은 설정 파일과 이 프로그램의 메모리에만 있다. 송출 콘솔 화면으로 내보내지 않는다.

UPLOAD_FILE = 'jaebbangso-upload.env'    # 이 파일과 같은 폴더. Git 에 넣지 않는다
UPLOAD_DEFAULT_SITE = 'https://jaebbangsso.vercel.app'
UPLOAD_PATH = '/api/device/frame'
UPLOAD_AGENT = 'jaebbangso-pi'
UPLOAD_PHOTO_INTERVAL = 1.0     # 보는 사람이 있을 때 사진을 올리는 간격(초). 올리기 시작에서 다음 시작까지
UPLOAD_HEARTBEAT = 30.0         # 사진을 올리지 않는 동안 "살아 있음"만 알리는 간격(초)
UPLOAD_WANT_SENDING = 3.0       # 올리는 중에, 아직 보는 사람이 있는지 묻는 간격
UPLOAD_WANT_RECENT = 2.0        # 조금 전까지 보는 사람이 있었을 때 묻는 간격
UPLOAD_WANT_IDLE = 5.0          # 한동안 아무도 보지 않았을 때 묻는 간격
UPLOAD_WANT_RECENT_SECONDS = 120.0   # "조금 전"의 기준
UPLOAD_WANT_LOST = 10.0         # 올리는 중에 이만큼 답을 듣지 못하면 올리기를 멈춘다
UPLOAD_OVER_SECONDS = 60.0      # 오늘 송출 시간을 다 썼다는 답을 받은 뒤 다시 묻기까지
UPLOAD_STATUS_SECONDS = 60.0    # 사이트가 열려 있는지(운영 시간·관리자 설정) 확인하는 간격
UPLOAD_STATUS_RETRY = 10.0      # 아직 한 번도 확인하지 못했을 때(막 켜져 인터넷이 없을 때) 다시 묻는 간격
UPLOAD_CHANGE_CONFIRM = 3.0     # 사이트가 알려 준 전환 시각(수업 시작·쉬는 시간 등)이 지난 뒤 다시 묻기까지. 그 3배 뒤에 한 번 더 묻는다
UPLOAD_STANDBY_BEAT = 300.0     # 사이트가 닫혀 카메라를 꺼 둔 동안 "대기 중"을 알리는 간격
UPLOAD_MAX_BYTES = 512 * 1024   # 서버가 받는 사진 한 장의 최대 크기
UPLOAD_TIMEOUT = 10
UPLOAD_CONNECT_TIMEOUT = 2.0    # 사이트의 서버 한 곳에 연결을 기다리는 시간(초). 닿지 않으면 다음 서버로 넘어간다
UPLOAD_UNREACHED_SECONDS = 600.0     # 닿지 않은 서버를 이만큼 동안은 맨 나중에 시도한다
UPLOAD_BACKOFF = (5.0, 10.0, 30.0)
UPLOAD_TOKEN_PATTERN = re.compile(r'^[\x21-\x7e]{8,512}$')


def check_upload_url(text):
    """(올릴 주소, 오류). HTTPS만 받는다. 이 기기 안의 시험 서버(127.0.0.1)는 HTTP도 받는다."""
    try:
        parts = urlsplit(str(text or '').strip())
        host, _ = parts.hostname or '', parts.port
    except ValueError:
        return None, '사이트 주소의 형식이 올바르지 않습니다.'
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        return None, '사이트 주소의 형식이 올바르지 않습니다. 예: ' + UPLOAD_DEFAULT_SITE
    if parts.scheme != 'https' and not (parts.scheme == 'http' and host in ('127.0.0.1', 'localhost')):
        return None, '사이트 주소는 https:// 로 시작해야 합니다.'
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip('/') or UPLOAD_PATH, '', '')), None


def read_upload_file(path):
    """(올릴 주소, 장치 토큰, 오류). 파일이 없으면 셋 다 None 이다."""
    try:
        with open(path, encoding='utf-8') as file:
            rows = file.read().splitlines()
    except FileNotFoundError:
        return None, None, None
    except (OSError, UnicodeDecodeError) as problem:
        return None, None, f'{UPLOAD_FILE} 을 읽지 못했습니다 ({problem})'
    values = {}
    for row in rows:
        row = row.strip()
        if row and not row.startswith('#') and '=' in row:
            key, value = row.split('=', 1)
            values[key.strip()] = value.strip().strip('\'"')
    url, error = check_upload_url(values.get('BREAD_UPLOAD_URL', ''))
    if error:
        return None, None, error
    token = values.get('BREAD_DEVICE_TOKEN', '')
    if not UPLOAD_TOKEN_PATTERN.match(token):
        return None, None, '장치 토큰이 비었거나 쓸 수 없는 글자가 들어 있습니다.'
    return url, token, None


REMOTE_INT_RANGES = {'height': (240, 1080), 'quality': (30, 95)}


def check_remote_config(data):
    """사이트 관리 화면에서 정한 송출 설정을 검사한다. 쓸 수 없으면 None.

    받는 것은 숫자뿐이다(높이, 품질, 영역 %). 주소나 명령은 받지 않는다. 그 밖의 항목은 있어도 보지 않는다
    (예전 사이트가 보내던 사진 간격·변화 기준·영상 설정, 새 사이트의 하루 송출 시간).
    revision 이 0 이면 관리 화면에서 아직 저장한 적이 없는 것이므로 파이의 설정을 그대로 둔다.
    """
    if not isinstance(data, dict):
        return None
    revision = data.get('revision')
    if isinstance(revision, bool) or not isinstance(revision, int) or revision <= 0:
        return None
    clean = {'revision': revision}
    for key, (low, high) in REMOTE_INT_RANGES.items():
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            return None
        clean[key] = value
    crop = data.get('crop')
    if crop is not None:
        if (not isinstance(crop, list) or len(crop) != 4
                or any(isinstance(part, bool) or not isinstance(part, int) or not 0 <= part <= 100 for part in crop)):
            return None
        left, top, width, height = crop
        if width < 10 or height < 10 or left + width > 100 or top + height > 100:
            return None
        crop = None if (left, top, width, height) == (0, 0, 100, 100) else [left, top, width, height]
    clean['crop'] = crop
    return clean


def crop_from_percent(crop, source):
    """화면 전체에 대한 %(왼쪽, 위, 너비, 높이)를 카메라 화면의 픽셀 영역으로 바꾼다."""
    full_width, full_height = source
    left, top, width, height = crop
    x = min(round(full_width * left / 100), full_width - 16)
    y = min(round(full_height * top / 100), full_height - 16)
    w = min(max(16, round(full_width * width / 100)), full_width - x)
    h = min(max(16, round(full_height * height / 100)), full_height - y)
    return [x, y, w, h]


_reached = {}     # (이름, 포트) → 지난번에 연결된 서버 주소
_unreached = {}   # 서버 주소 → 연결하지 못한 때(time.monotonic). UPLOAD_UNREACHED_SECONDS 동안 맨 뒤로 미룬다


def connect_any(address, timeout=None, source_address=None, **_ignored):
    """이름이 가리키는 서버 여러 곳 가운데 닿는 곳에 연결한다(socket.create_connection 자리에 쓴다).

    사이트 이름은 서버 두 곳을 가리키는데, 학교 망에서 그중 한 곳이 막혀 있었다(2026-12-17). 표준 연결은 막힌 곳에서
    제한 시간(10초)을 다 기다린 뒤에야 다음 곳으로 넘어가, 1초마다 올려야 할 사진이 10초씩 밀렸다.
    여기서는 지난번에 닿은 곳부터 시도하고, 한 곳에서 UPLOAD_CONNECT_TIMEOUT 초만 기다린다.
    """
    found = socket.getaddrinfo(address[0], address[1], 0, socket.SOCK_STREAM)
    last, now = _reached.get(address), time.monotonic()
    # 지난번에 닿은 곳을 맨 앞에, 조금 전에 닿지 않은 곳을 맨 뒤에 둔다. 나머지 순서는 그대로.
    # (이름이 가리키는 서버 묶음이 수십 초마다 바뀌어, 닿았던 곳만 기억해서는 막힌 곳이 다시 먼저 걸렸다.)
    found.sort(key=lambda item: (item[4] != last, now - _unreached.get(item[4], -UPLOAD_UNREACHED_SECONDS) < UPLOAD_UNREACHED_SECONDS))
    wait = UPLOAD_CONNECT_TIMEOUT if timeout is None else min(timeout, UPLOAD_CONNECT_TIMEOUT)
    problem = OSError(f'{address[0]} 의 서버 주소를 찾지 못했습니다.')
    for family, kind, proto, _name, target in found:
        sock = None
        try:
            sock = socket.socket(family, kind, proto)
            sock.settimeout(wait)
            if source_address:
                sock.bind(source_address)
            sock.connect(target)
            sock.settimeout(timeout)
            _reached[address] = target
            _unreached.pop(target, None)
            return sock
        except OSError as error:
            problem = error
            _unreached[target] = now
            if sock is not None:
                sock.close()
    _reached.pop(address, None)
    raise problem


class _SiteConnection(HTTPSConnection):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._create_connection = connect_any


class _SiteHandler(HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_SiteConnection, request, context=self._context)


urlopen = build_opener(_SiteHandler()).open       # urllib 의 urlopen 과 같되, https 연결만 connect_any 로 한다


def _upload_call(request, opener):
    with opener(request, timeout=UPLOAD_TIMEOUT) as response:
        try:
            data = json.loads(response.read(65536).decode('utf-8'))
        except ValueError:
            data = {}
    return data if isinstance(data, dict) else {}


def upload_post(url, token, body, headers, opener=urlopen):
    """서버에 보내고 응답(JSON)을 돌려준다. 실패하면 HTTPError·OSError 가 난다."""
    return _upload_call(Request(url, data=body, method='POST', headers={
        'Authorization': 'Bearer ' + token, 'User-Agent': UPLOAD_AGENT, **headers}), opener)


def upload_ask(url, token, opener=urlopen):
    """지금 보는 사람이 있는지 서버에 묻는다(GET). 답(JSON)의 want 가 그것이다."""
    return _upload_call(Request(url, method='GET', headers={
        'Authorization': 'Bearer ' + token, 'User-Agent': UPLOAD_AGENT}), opener)


class Uploader:
    """보는 사람이 있을 때만 1초에 사진 한 장을 올린다. 없으면 30초마다 살아 있다고만 알린다.

    보는 사람이 있는지는 사이트에 몇 초마다 묻는다(GET, 답은 want 하나). 화면이 그대로여도 매번 가장 새 화면을 올린다.
    사진은 그때 메모리에서 만들어 보내고, 파이에는 남기지 않는다(사이트도 몇 초 뒤 지운다).
    송출 콘솔에서 방송을 끄면 올리지 않는다(사이트는 얼마 뒤 "연결 대기 중"으로 바뀐다).
    사이트가 닫혀 있으면(운영 시간 밖, 수업 시간, 휴교일, 관리자 화면에서 카메라 끔) 카메라를 끄고 1분마다 다시 확인한다.
    그때 사이트 관리 화면에서 정한 송출 설정(높이·품질·영역)도 함께 받아, 바뀌었으면 적용한다.
    오늘 송출 시간을 다 썼다는 답(over)을 받으면 1분 동안 묻지도 올리지도 않는다.
    """

    def __init__(self, camera, url, token, opener=urlopen, clock=time.monotonic, wall=time.time):
        self.camera, self.url, self.token = camera, url, token
        self.opener, self.clock, self.wall = opener, clock, wall
        parts = urlsplit(url)
        self.site = f'{parts.scheme}://{parts.netloc}/'
        self.status_url = urlunsplit((parts.scheme, parts.netloc, '/api/status', '', '')) if parts.path == UPLOAD_PATH else None
        self.lock = threading.Lock()
        self.info = {'configured': True, 'site': self.site, 'phase': 'wait', 'message': '', 'reason': '',
                     'want': False, 'kb': 0, 'photos': 0, 'beats': 0, 'remote': 0}
        self.on_config = None         # 받은 설정(높이·품질·영역)을 적용할 함수. 적용했으면 True 를 돌려준다
        self.on_power = None          # 사이트가 열리고 닫힐 때 카메라 장치를 켜고 끄는 함수
        self.powered = None           # on_power 로 마지막에 알린 값
        self.pending = None           # 받았지만 아직 적용하지 못한 사이트 설정(카메라가 꺼져 있었다)
        self.applied = 0              # 적용한 사이트 설정의 번호(revision). 0: 아직 없음
        self.settled = False          # 설정을 막 적용했다. 새 설정으로 찍힌 화면을 기다린다
        self.sent_wall = None
        self.want = False             # 지금 보는 사람이 있다고 사이트가 답했는가
        self.run_photos = 0           # 이번에 이어서 올린 사진 수(기록용)
        self.want_at = None           # 마지막으로 물은 때
        self.want_ok_at = None        # 마지막으로 답을 들은 때
        self.want_seen_at = None      # 마지막으로 "있다"는 답을 들은 때
        self.over_until = None        # 오늘 송출 시간을 다 썼다는 답을 받았으면, 다시 물어볼 때
        self.contact_at = None        # 마지막으로 사진이나 살아 있다는 알림을 보낸 때
        # None: 아직 모름. 확인될 때까지 카메라를 켜지 않고 기다린다. 확인할 주소가 없으면 열린 것으로 본다.
        self.server_open = None if self.status_url else True
        self.status_at = None
        self.change_at = None         # 사이트가 시계에 따라 열리거나 닫힐 다음 때(self.clock 기준). 모르면 None
        self.rechecks = []            # 그때가 지난 뒤 사이트에 다시 물을 때들
        self.failures = 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name='upload', daemon=True)

    def describe(self):
        """송출 콘솔에 보여 줄 상태. 토큰은 들어가지 않는다."""
        with self.lock:
            info = dict(self.info)
        info['secondsAgo'] = None if self.sent_wall is None else max(0, round(self.wall() - self.sent_wall))
        return info

    def _set(self, **changes):
        with self.lock:
            self.info.update(changes)

    def _check_server(self, now):
        if not self.status_url:
            return
        forced = False
        if self.change_at is not None and now >= self.change_at:
            # 사이트가 알려 준 전환 시각이 됐다(수업 시작, 쉬는 시간 시작, 운영 시간 끝 등).
            # 닫힐 차례면 답을 기다리지 않고 바로 카메라를 끄고, 열릴 차례면 사이트의 답을 듣고 켠다.
            self.change_at = None
            self.rechecks = [now + UPLOAD_CHANGE_CONFIRM, now + UPLOAD_CHANGE_CONFIRM * 3]
            if self.server_open is True:
                self.server_open = False
                self._set(reason='scheduled')
                self._power(False, '예정된 시각')
        if self.rechecks and now >= self.rechecks[0]:
            self.rechecks.pop(0)
            forced = True
        every = UPLOAD_STATUS_RETRY if self.server_open is None else UPLOAD_STATUS_SECONDS
        if not forced and self.status_at is not None and now - self.status_at < every:
            return
        self.status_at = now
        try:
            # 주소 끝의 숫자는 중간 저장소(CDN)의 몇 초 묵은 답이 아니라 지금의 답을 받기 위한 것이다.
            request = Request(f'{self.status_url}?pi={int(self.wall() * 1000)}', headers={'User-Agent': UPLOAD_AGENT})
            with self.opener(request, timeout=UPLOAD_TIMEOUT) as response:
                data = json.loads(response.read(65536).decode('utf-8'))
            is_open = bool(data.get('open'))
            reason = str(data.get('reason') or '')[:40]
            remote = check_remote_config(data.get('broadcast'))
        except (OSError, ValueError, AttributeError):
            return                    # 확인하지 못하면 앞의 판단을 그대로 둔다
        try:
            ahead = (float(data['nextChangeAt']) - float(data['serverNow'])) / 1000.0
        except (KeyError, TypeError, ValueError):
            ahead = 0.0
        self.change_at = now + ahead if 0.0 < ahead <= 86400.0 else None
        if remote and remote['revision'] != self.applied:
            self.pending = remote
            self._apply_remote(remote)
        if is_open and self.server_open is not True:
            self.contact_at = None    # 다시 열리면 살아 있다고 바로 알리고, 보는 사람이 있는지도 바로 묻는다
            self.want_at = None
        self.server_open = is_open
        self._set(reason='' if is_open else reason)
        self._power(is_open, reason)

    def _power(self, is_open, reason=''):
        """사이트가 열려 있을 때만 카메라 장치를 켠다."""
        if self.on_power is None or is_open == self.powered:
            return
        self.powered = is_open
        if not is_open:
            self.contact_at = None    # 껐다는 것을 사이트에 바로 알린다(관리 화면에 "파이 대기 중"으로 보인다)
        try:
            self.on_power(is_open)
        except Exception as problem:  # noqa: BLE001 - 송출을 멈추지 않는다
            print(f'[인터넷 송출] 카메라를 {"켜지" if is_open else "끄지"} 못했습니다. ({problem})', flush=True)
            return
        if is_open:
            print('[인터넷 송출] 사이트가 열려 있어 카메라를 켭니다.', flush=True)
        else:
            print(f'[인터넷 송출] 사이트가 닫혀 있어 카메라를 끕니다. ({reason or "사유 없음"})', flush=True)

    def _standby(self, now):
        """카메라를 꺼 둔 동안, 파이가 살아서 기다리고 있음을 가끔 알린다. 실패해도 넘어간다."""
        if self.contact_at is not None and now - self.contact_at < UPLOAD_STANDBY_BEAT:
            return
        self.contact_at = now
        with suppress(OSError, ValueError):
            upload_post(self.url + '?heartbeat=1', self.token, b'{}',
                        {'Content-Type': 'application/json', 'X-Camera': 'off',
                         'X-Captured-At': str(int(self.wall() * 1000)),
                         'X-Broadcast-Applied': str(self.applied)}, self.opener)

    def _apply_remote(self, remote):
        """사이트에서 받은 송출 설정을 적용한다. 지금 적용할 수 없으면 다음 확인 때 다시 해 본다."""
        try:
            done = True if self.on_config is None else bool(self.on_config(remote))
        except Exception as problem:  # noqa: BLE001 - 설정 하나 때문에 송출을 멈추지 않는다
            print(f'[인터넷 송출] 사이트 설정을 적용하지 못했습니다. ({problem})', flush=True)
            return
        if not done:
            return
        self.applied = remote['revision']
        self.settled = True
        self._set(remote=self.applied)
        print('[인터넷 송출] 사이트 관리 화면의 송출 설정을 적용했습니다.', flush=True)

    def _turn(self, want):
        """보는 사람이 생겼거나 없어졌다. 바뀔 때만 기록을 남긴다."""
        if want == self.want:
            return
        self.want = want
        self._set(want=want)
        if want:
            self.run_photos = 0
            print('[인터넷 송출] 보는 사람이 있어 1초에 사진 한 장씩 올립니다.', flush=True)
        else:
            print(f'[인터넷 송출] 사진 올리기를 멈춥니다. (이번에 {self.run_photos}장)', flush=True)

    def _quiet(self):
        """보는 사람이 없는 것으로 돌아간다(사이트가 닫혔거나 화면이 없다)."""
        self._turn(False)

    def _ask(self, now):
        """보는 사람이 있는지 사이트에 묻는다. 물을 때가 아니면 앞의 답을 그대로 둔다.

        토큰을 거절당한 것(401·403)은 그대로 올려 보내 알린다. 그 밖에 묻지 못한 것은 넘어가되,
        올리는 중인데 한동안 답을 듣지 못하면 올리기를 멈춘다(보는 사람 없이 계속 올리지 않게).
        """
        if self.want:
            every = UPLOAD_WANT_SENDING
        elif self.want_seen_at is not None and now - self.want_seen_at < UPLOAD_WANT_RECENT_SECONDS:
            every = UPLOAD_WANT_RECENT
        else:
            every = UPLOAD_WANT_IDLE
        if self.want_at is not None and now - self.want_at < every:
            return
        self.want_at = now
        try:
            want = bool(upload_ask(self.url, self.token, self.opener).get('want'))
        except HTTPError as problem:
            if problem.code in (401, 403):
                raise
            want = None
        except (OSError, ValueError):
            want = None
        if want is None:
            if self.want and (self.want_ok_at is None or now - self.want_ok_at >= UPLOAD_WANT_LOST):
                self._quiet()
            return
        self.want_ok_at = now
        if want:
            self.want_seen_at = now
        self._turn(want)

    def _beat(self, now, stamp):
        """사진을 올리지 않는 동안 30초마다 살아 있다고만 알린다."""
        if self.contact_at is not None and now - self.contact_at < UPLOAD_HEARTBEAT:
            return
        upload_post(self.url + '?heartbeat=1', self.token, b'{}',
                    {'Content-Type': 'application/json', 'X-Captured-At': stamp,
                     'X-Broadcast-Applied': str(self.applied)}, self.opener)
        self.contact_at = now
        self.sent_wall = self.wall()
        with self.lock:
            self.info['beats'] += 1

    def _encode(self, frame):
        quality = None
        while True:
            jpeg, width, height = self.camera.encode(frame, quality)
            if len(jpeg) <= UPLOAD_MAX_BYTES:
                return jpeg, width, height
            quality = (quality or self.camera.quality) - 10      # 너무 크면 품질을 낮춰 다시 만든다
            if quality < 30:
                raise ValueError('사진 한 장이 512 KB를 넘습니다. 송출 콘솔에서 사진 높이를 낮추십시오.')

    def _failed(self, message):
        delay = UPLOAD_BACKOFF[min(self.failures, len(UPLOAD_BACKOFF) - 1)]
        self.failures += 1
        if message != self.info['message']:
            print(f'[인터넷 송출] {message}', flush=True)
        self._set(phase='error', message=message)
        return delay

    def step(self):
        """한 번 돌고, 다음까지 쉴 시간(초)을 돌려준다."""
        now = self.clock()
        self._check_server(now)       # 카메라가 꺼져 있어도 사이트에는 묻는다. 열렸다는 답이 와야 카메라를 켠다
        if self.server_open is None:
            self._quiet()
            self._set(phase='wait', message='')
            return 2.0
        if self.server_open is False:
            self._quiet()
            self._set(phase='closed', message='')
            self._standby(now)
            # 열릴 시각이나 다시 물을 때가 가까우면 그때 맞춰 깬다.
            due = [at - now for at in [self.change_at, *self.rechecks[:1]] if at is not None]
            return max(0.2, min([5.0, *due]))
        frame = self.camera.latest()
        if frame is None:
            self._quiet()
            self.want_at = None       # 다시 켜지면 보는 사람이 있는지 바로 묻는다
            self._set(phase='idle', message='')
            return 1.0
        if self.pending is not None and self.pending['revision'] != self.applied:
            self._apply_remote(self.pending)      # 카메라가 꺼져 있어 미뤄 둔 설정을 지금 적용한다
        if self.settled:
            self.settled = False
            return 1.0                # 방금 바꾼 설정으로 찍힌 화면이 나올 때까지 잠깐 기다린다
        stamp = str(int(self.wall() * 1000))
        phase, message, delay = 'ready', '', 0.5
        try:
            if self.over_until is not None and now < self.over_until:
                # 오늘 송출 시간(사이트 관리 화면의 값)을 다 썼다. 그동안은 묻지도 올리지도 않는다.
                self._beat(now, stamp)
                phase, message = 'over', '오늘 송출 시간을 모두 썼습니다.'
                delay = max(0.2, min(5.0, self.over_until - now))
            else:
                self.over_until = None
                self._ask(now)
                if not self.want:
                    self._beat(now, stamp)        # 보는 사람이 없으면 사진은 올리지 않는다
                else:
                    jpeg, width, height = self._encode(frame)
                    data = upload_post(self.url, self.token, jpeg, {
                        'Content-Type': 'image/jpeg', 'X-Frame-Width': str(width), 'X-Frame-Height': str(height),
                        'X-Bread-Sample': 'true' if self.camera.sample else 'false', 'X-Captured-At': stamp,
                        'X-Broadcast-Applied': str(self.applied)}, self.opener)
                    size = len(jpeg)
                    del jpeg                      # 보낸 사진은 바로 버린다. 파이에는 남기지 않는다
                    if data.get('closed'):
                        # 사이트가 그사이 닫혔다(사진은 저장되지 않았다). 곧바로 사이트 상태를 다시 확인한다.
                        self._quiet()
                        self.status_at = None
                        delay = 0.2
                    elif data.get('over'):
                        self._quiet()
                        self.over_until = now + UPLOAD_OVER_SECONDS
                        phase, message, delay = 'over', '오늘 송출 시간을 모두 썼습니다.', 5.0
                        print('[인터넷 송출] 오늘 송출 시간을 모두 써서 사진을 올리지 않습니다.', flush=True)
                    else:
                        self.contact_at = now
                        self.sent_wall = self.wall()
                        self.run_photos += 1
                        with self.lock:
                            self.info['photos'] += 1
                            self.info['kb'] = round(size / 1024)
                        phase = 'ok'
                        # 시작에서 시작까지 1초가 되게, 만들고 올리는 데 걸린 시간만큼 덜 쉰다.
                        delay = max(0.05, UPLOAD_PHOTO_INTERVAL - (self.clock() - now))
        except HTTPError as problem:
            if problem.code in (401, 403):
                return self._failed('사이트가 장치 토큰을 거절했습니다 (403). --set-upload 로 다시 등록하십시오.')
            return self._failed(f'사이트가 받지 않았습니다 (응답 {problem.code}).')
        except OSError:
            return self._failed('사이트에 닿지 못했습니다. 파이의 인터넷 연결을 확인하십시오.')
        except ValueError as problem:
            return self._failed(str(problem))
        if self.failures:
            print('[인터넷 송출] 다시 이어집니다.', flush=True)
        self.failures = 0
        self._set(phase=phase, message=message)
        return delay

    def run(self):
        print(f'[인터넷 송출] {self.site} 로 올립니다. 보는 사람이 있을 때만 1초에 사진 한 장입니다.', flush=True)
        while not self.stop.is_set():
            try:
                delay = self.step()
            except Exception as problem:  # noqa: BLE001 - 어떤 실패든 종료하지 않고 다시 시도한다
                delay = self._failed(f'올리는 중 오류가 났습니다 ({problem}).')
            self.stop.wait(delay)


def set_upload(path):
    """--set-upload: 사이트 주소와 장치 토큰을 물어 저장한다. 토큰은 화면에 보이지 않는다."""
    print('인터넷 송출 등록. 장치 토큰은 사이트(Vercel)에 등록된 BREAD_DEVICE_TOKEN 값입니다.')
    try:
        site = input(f'사이트 주소 [{UPLOAD_DEFAULT_SITE}]: ').strip() or UPLOAD_DEFAULT_SITE
        url, error = check_upload_url(site)
        if error:
            print(error)
            return 1
        token = getpass.getpass('장치 토큰(입력해도 화면에 보이지 않습니다): ').strip()
    except (EOFError, KeyboardInterrupt):
        print('\n취소했습니다.')
        return 1
    if not UPLOAD_TOKEN_PATTERN.match(token):
        print('장치 토큰이 비었거나 쓸 수 없는 글자가 들어 있습니다. 저장하지 않았습니다.')
        return 1
    try:
        upload_post(url + '?heartbeat=1', token, b'{}', {'Content-Type': 'application/json'})    # 사진 없이 토큰만 확인
    except HTTPError as problem:
        print('사이트가 이 토큰을 거절했습니다 (403). 저장하지 않았습니다.' if problem.code in (401, 403)
              else f'사이트가 받지 않았습니다 (응답 {problem.code}). 저장하지 않았습니다.')
        return 1
    except OSError as problem:
        print(f'사이트에 닿지 못했습니다 ({problem}). 인터넷 연결을 확인하십시오. 저장하지 않았습니다.')
        return 1
    temporary = path + '.tmp'
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # 본인만 읽을 수 있게
    with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as file:
        file.write(f'BREAD_UPLOAD_URL={url}\nBREAD_DEVICE_TOKEN={token}\n')
    os.replace(temporary, path)
    print(f'토큰을 확인하고 저장했습니다: {path}')
    print('적용하려면 프로그램을 다시 시작하십시오: 송출 콘솔의 "다시 시작" 또는 systemctl --user restart jaebbangso')
    print('그만두려면 이 파일을 지우고 다시 시작하십시오.')
    return 0


# ───────────────────────── 서버 ─────────────────────────

COMMON_HEADERS = (
    ('Cache-Control', 'no-store'),
    ('X-Content-Type-Options', 'nosniff'),
    ('Referrer-Policy', 'no-referrer'),
    ('X-Frame-Options', 'DENY'),
)
ADMIN_CSP = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
             "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
# QR 안내 화면(qr.html)은 스크립트와 글꼴이 파일 안에 들어 있다
QR_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; img-src data:; "
          "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")

# 송출 콘솔에서 바꿀 수 있는 숫자 설정: 이름 → (최소, 최대, 기본값). 명령 옵션도 같은 범위를 쓴다.
SETTING_RANGES = {
    'height': (240, 1080, 720),
    'quality': (30, 95, 70),
}
SETTING_NAMES = {'height': '사진 높이', 'quality': '품질'}
# 교내용 방문자 화면과 이어지는 영상(MJPEG)을 없애면서 함께 없어진 설정. 저장 파일에 남아 있으면 읽을 때 버린다.
LEGACY_SETTINGS = ('watchSeconds', 'cooldownSeconds', 'dailySeconds', 'maxViewers', 'sessionMib', 'maxFps')
RESTART_EXIT_CODE = 75       # 송출 콘솔의 "다시 시작". systemd(Restart=on-failure)가 다시 켠다
MAX_SETTINGS_BYTES = 4096


def check_settings(data, source=None):
    """콘솔이나 저장 파일에서 온 설정을 검사한다. (정리한 값, 오류 문구)를 돌려준다."""
    if not isinstance(data, dict):
        return None, '설정 형식이 올바르지 않습니다.'
    clean = {}
    for key, value in data.items():
        if key in SETTING_RANGES:
            low, high, _ = SETTING_RANGES[key]
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                return None, f'{SETTING_NAMES[key]}: {low}~{high} 사이의 정수로 적어 주십시오.'
            clean[key] = value
        elif key == 'denoise':
            if not isinstance(value, bool):
                return None, '노이즈 제거는 켜기 또는 끄기여야 합니다.'
            clean[key] = value
        elif key == 'crop':
            if value is None:
                clean[key] = None
                continue
            if (not isinstance(value, (list, tuple)) or len(value) != 4
                    or any(isinstance(part, bool) or not isinstance(part, int) for part in value)):
                return None, '영역은 x, y, 너비, 높이 정수 네 개여야 합니다.'
            x, y, w, h = value
            if min(x, y) < 0 or min(w, h) < 16 or max(x, y, w, h) > 16384:
                return None, '영역은 x, y가 0 이상이고 너비와 높이가 16 이상이어야 합니다.'
            if source and source[0] and (x + w > source[0] or y + h > source[1]):
                return None, f'영역이 카메라 화면({source[0]}×{source[1]}) 밖으로 나갑니다.'
            clean[key] = [x, y, w, h]
        else:
            return None, '알 수 없는 설정 항목이 있습니다.'
    return clean, ''


def load_settings(path):
    """저장해 둔 설정을 읽는다. 없거나 깨졌으면 빈 값을 돌려준다(기본값으로 시작).

    예전 프로그램이 저장한 파일에는 지금은 없는 항목(시청 한도, 최대 FPS)이 들어 있다.
    그런 항목은 조용히 버리고 남은 항목(높이·품질·영역·노이즈 제거)은 그대로 살린다.
    """
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, encoding='utf-8') as file:
            data = json.load(file)
        if isinstance(data, dict):
            data = {key: value for key, value in data.items() if key not in LEGACY_SETTINGS}
        clean, error = check_settings(data)
    except (OSError, ValueError) as problem:
        clean, error = None, str(problem)
    if clean is None:
        print(f'[설정] {os.path.basename(path)} 를 읽지 못해 기본값으로 시작합니다. ({error})', flush=True)
        return {}
    return clean


class App:
    """송출 콘솔과 인터넷 송출이 함께 쓰는 것들."""

    def __init__(self, camera, announcer=None, settings_path=None):
        self.camera = camera
        self.announcer = announcer
        self.uploader = None                     # 인터넷 송출. 설정 파일이 있을 때만 main 이 넣는다
        self.upload_problem = ''
        self.settings_path = settings_path       # None 이면 파일로 저장하지 않는다
        self.settings_lock = threading.Lock()
        self.stopping = threading.Event()
        self.quit = threading.Event()            # 송출 콘솔의 종료·다시 시작
        self.exit_code = 0
        # 자동 실행(jaebbangso.service)으로 켜졌는지. 그 파일이 이 값을 넣어 준다. 이때만 "다시 시작"이 된다.
        self.service = os.environ.get('JAEBBANGSO_SERVICE') == '1'

    def settings(self):
        camera = self.camera
        return {'height': camera.height, 'quality': camera.quality,
                'denoise': bool(camera.denoise), 'crop': list(camera.crop) if camera.crop else None}

    def apply_settings(self, changes):
        """검사를 마친 값만 받는다. 적용하고, 저장 경로가 있으면 파일에 쓴다."""
        with self.settings_lock:
            merged = {**self.settings(), **changes}
            self.camera.configure(merged['height'], merged['quality'],
                                  tuple(merged['crop']) if merged['crop'] else None, merged['denoise'])
            saved = True
            if self.settings_path:
                try:
                    temporary = self.settings_path + '.tmp'
                    with open(temporary, 'w', encoding='utf-8', newline='\n') as file:
                        json.dump(merged, file, ensure_ascii=False, indent=2)
                        file.write('\n')
                    os.replace(temporary, self.settings_path)
                except OSError as problem:
                    saved = False
                    print(f'[설정] 저장하지 못했습니다. ({problem})', flush=True)
            return merged, saved

    def apply_remote(self, remote):
        """사이트 관리 화면에서 정한 높이·품질·영역을 적용한다. 영역을 픽셀로 바꿀 수 없으면 False(나중에 다시)."""
        crop = remote['crop']
        if crop is not None:
            source = self.camera.source_size()
            if not source or not source[0] or not source[1]:
                return False          # 카메라 화면 크기를 아직 모른다
            crop = crop_from_percent(crop, source)
        clean, error = check_settings({'height': remote['height'], 'quality': remote['quality'], 'crop': crop},
                                      self.camera.source_size())
        if clean is None:
            raise ValueError(error)
        self.apply_settings(clean)
        return True


class LimitedServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != 'nt'
    request_queue_size = 32

    def __init__(self, address, handler, app, max_connections=MAX_CONNECTIONS):
        super().__init__(address, handler)
        self.app = app
        self.slots = threading.BoundedSemaphore(max_connections)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)       # 연결이 너무 많으면 받지 않는다
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        pass                                     # 끊긴 연결을 주소와 함께 출력하지 않는다


class BaseHandler(BaseHTTPRequestHandler):
    server_version = 'jaebbangso'
    sys_version = ''
    protocol_version = 'HTTP/1.1'
    timeout = 10
    csp = ADMIN_CSP

    def log_message(self, *_):
        pass                                     # 요청 기록을 남기지 않는다

    def reply(self, status, body=b'', content_type='application/json; charset=utf-8', headers=(), csp=None):
        self.send_response(status)
        for name, value in COMMON_HEADERS:
            self.send_header(name, value)
        self.send_header('Content-Security-Policy', csp or self.csp)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Connection', 'close')
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.close_connection = True
        if self.command != 'HEAD':
            self.wfile.write(body)

    def reply_json(self, status, data, headers=()):
        self.reply(status, json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode(), headers=headers)

    def not_found(self):
        self.reply_json(404, {'error': 'not_found'})


class AdminHandler(BaseHandler):
    """송출 콘솔. 파이 자신(127.0.0.1)에서만 열린다. 담당자 노트북은 SSH 포트 전달로 이 포트를 연다."""

    csp = ADMIN_CSP

    def allowed(self):
        # 포트 번호는 보지 않는다. 노트북에서 다른 로컬 포트로 전달해도 열리게 한다.
        host = self.headers.get('Host', '')
        name = host.rsplit(':', 1)[0] if ':' in host else host
        if name not in ('127.0.0.1', 'localhost'):
            return False
        # 다른 사이트의 페이지가 이 콘솔을 부르는 것을 막는다. 주소창에 직접 친 것은 none 이다.
        if self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
            return False
        origin = self.headers.get('Origin')
        return origin is None or origin == 'http://' + host

    def status(self):
        app = self.server.app
        return {'camera': app.camera.describe(),
                'address': (app.announcer.current if app.announcer else None),
                'settings': app.settings(),
                'upload': app.uploader.describe() if app.uploader else {'configured': False, 'message': app.upload_problem},
                'ranges': {key: [low, high] for key, (low, high, _) in SETTING_RANGES.items()},
                'service': app.service}

    def do_GET(self):
        app = self.server.app
        if not self.allowed():
            return self.reply_json(403, {'error': 'forbidden'})
        path = urlsplit(self.path).path
        if path == '/':
            return self.reply(200, CONSOLE_HTML, 'text/html; charset=utf-8')
        if path == '/console.js':
            return self.reply(200, CONSOLE_JS, 'text/javascript; charset=utf-8')
        if path == '/font/jua.woff2' and FONT_WOFF2:
            return self.reply(200, FONT_WOFF2, 'font/woff2')
        if path == '/status.json':
            return self.reply_json(200, self.status())
        if path == '/snapshot.jpg':
            jpeg = app.camera.snapshot(960)
            return self.reply(200, jpeg, 'image/jpeg') if jpeg else self.not_found()
        if path == '/qr' and QR_PAGE:
            return self.reply(200, QR_PAGE, 'text/html; charset=utf-8', csp=QR_CSP)
        return self.not_found()

    def do_POST(self):
        app = self.server.app
        if not self.allowed():
            return self.reply_json(403, {'error': 'forbidden'})
        try:
            length = int(self.headers.get('Content-Length', '0') or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_SETTINGS_BYTES:
            return self.reply_json(413, {'error': 'too_large', 'message': '요청이 너무 큽니다.'})
        body = self.rfile.read(length) if length else b''
        path = urlsplit(self.path).path
        if path in ('/camera/on', '/camera/off'):
            app.camera.set_enabled(path.endswith('/on'))
            print('[콘솔] 방송 ' + ('시작' if path.endswith('/on') else '중지'), flush=True)
            return self.reply_json(200, {'ok': True})
        if path == '/settings':
            try:
                data = json.loads(body.decode('utf-8'))
            except ValueError:
                return self.reply_json(400, {'error': 'invalid', 'message': '설정 형식이 올바르지 않습니다.'})
            clean, error = check_settings(data, app.camera.source_size())
            if clean is None:
                return self.reply_json(400, {'error': 'invalid', 'message': error})
            merged, saved = app.apply_settings(clean)
            print('[콘솔] 설정 변경: ' + ', '.join(sorted(clean)), flush=True)
            return self.reply_json(200, {'ok': True, 'settings': merged, 'saved': saved})
        if path in ('/quit', '/restart'):
            restart = path == '/restart'
            if restart and not app.service:
                return self.reply_json(409, {'error': 'not_service', 'message': '자동 실행으로 켜졌을 때만 다시 시작할 수 있습니다.'})
            app.exit_code = RESTART_EXIT_CODE if restart else 0
            self.reply_json(200, {'ok': True})
            print('[콘솔] ' + ('다시 시작' if restart else '종료'), flush=True)
            app.quit.set()
            return None
        return self.not_found()


# ───────────────────────── 송출 콘솔 화면 ─────────────────────────
# 담당자만 보는 화면이라 본문은 기기의 고딕으로 쓴다. 로고의 "재빵소"만 Jua다.

CONSOLE_HTML = r'''<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>재빵소 송출 콘솔</title>
<link rel="icon" href="data:,">
<style>
  @font-face { font-family: "Jua"; src: url("/font/jua.woff2") format("woff2"); font-display: swap; }
  :root { color-scheme: light; --bg: #ffffff; --card: #fffaf4; --ink: #27392f; --text: #5d6c62; --muted: #77857b; --line: #e9e7df;
          --green: #3b8b6a; --green-dark: #2f7257; --red: #e5383b; --warn-bg: #fff0e3; --warn: #8f5c3e;
          --gothic: system-ui, -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif; }
  * { box-sizing: border-box; }
  [hidden] { display: none !important; }
  body { margin: 0; background: var(--bg); color: var(--ink); font-family: var(--gothic); font-size: 14px; line-height: 1.5; }
  .top { display: flex; align-items: center; justify-content: space-between; gap: 12px; max-width: 1180px; margin: 0 auto; padding: 18px 20px 6px; }
  .brand { display: flex; align-items: baseline; gap: 10px; }
  .brand b { font-family: "Jua", var(--gothic); font-weight: 400; font-size: 26px; color: var(--green); }
  .brand span { font-size: 15px; font-weight: 700; color: var(--text); }
  .badge { display: inline-flex; align-items: center; gap: 8px; padding: 7px 14px; border: 1px solid var(--line); border-radius: 999px; font-weight: 700; font-size: 13px; }
  .badge i { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); }
  .badge[data-state="on"] i { background: var(--red); }
  .badge[data-state="off"] i { background: #1f2a24; }
  .notes, .grid { max-width: 1180px; margin: 0 auto; padding: 0 20px; }
  .note { margin: 8px 0 0; padding: 10px 14px; border-radius: 8px; background: var(--warn-bg); color: var(--warn); font-weight: 600; }
  .note.bad { background: #fde8e8; color: #a12a2c; }
  .grid { display: grid; grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr); gap: 16px; padding-top: 14px; padding-bottom: 40px; align-items: start; }
  .side { display: grid; gap: 16px; }
  .card { padding: 18px; border: 1px solid var(--line); border-radius: 14px; background: var(--card); }
  h2 { margin: 0 0 12px; font-size: 16px; }
  .stage { position: relative; overflow: hidden; border-radius: 10px; background: #eff2ee; aspect-ratio: 16 / 9; touch-action: none; user-select: none; cursor: crosshair; }
  .stage img { display: block; width: 100%; height: 100%; object-fit: fill; pointer-events: none; }
  .stage .empty { position: absolute; inset: 0; display: grid; place-items: center; margin: 0; color: var(--muted); }
  .crop-box, .draft-box { position: absolute; pointer-events: none; }
  .crop-box { border: 3px solid var(--green); box-shadow: 0 0 0 9999px rgba(20, 30, 25, .45); }
  .draft-box { border: 2px dashed #ffffff; background: rgba(255, 255, 255, .18); outline: 1px solid rgba(0, 0, 0, .5); }
  .hint { margin: 10px 0 0; color: var(--text); font-size: 13px; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
  .btn { display: inline-flex; align-items: center; justify-content: center; min-height: 42px; padding: 8px 16px; border: 1px solid var(--line); border-radius: 9px;
         background: #ffffff; color: var(--ink); font: inherit; font-weight: 700; text-decoration: none; cursor: pointer; }
  .btn:hover { border-color: var(--green); }
  .btn.primary { border-color: var(--green); background: var(--green); color: #ffffff; }
  .btn.primary:hover { background: var(--green-dark); }
  .btn.stop { border-color: var(--red); background: var(--red); color: #ffffff; }
  .btn.danger { color: #a12a2c; }
  .btn:disabled { opacity: .5; cursor: default; }
  dl { display: grid; grid-template-columns: 110px minmax(0, 1fr); gap: 8px 10px; margin: 0; }
  dt { color: var(--text); }
  dd { margin: 0; font-weight: 700; overflow-wrap: anywhere; }
  .fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .fields.four { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  label { display: grid; gap: 4px; color: var(--text); font-size: 13px; }
  label small { color: var(--muted); }
  input[type="number"] { width: 100%; min-height: 40px; padding: 6px 10px; border: 1px solid var(--line); border-radius: 8px; background: #ffffff; color: var(--ink); font: inherit; font-weight: 700; }
  input:focus-visible, .btn:focus-visible { outline: 3px solid rgba(59, 139, 106, .35); outline-offset: 1px; }
  .check { display: flex; align-items: center; gap: 8px; margin-top: 10px; color: var(--ink); }
  .check input { width: 18px; height: 18px; }
  .msg { min-height: 20px; margin: 8px 0 0; font-size: 13px; font-weight: 600; color: var(--green-dark); }
  .msg.bad { color: #a12a2c; }
  @media (max-width: 860px) { .grid { grid-template-columns: minmax(0, 1fr); } .fields.four { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
</head>
<body>
<header class="top">
  <div class="brand"><b>재빵소</b><span>송출 콘솔</span></div>
  <div class="badge" id="badge" data-state="wait"><i></i><span id="badgeText">확인하는 중</span></div>
</header>
<div class="notes">
  <p class="note" id="sampleNote" hidden>테스트 영상(--sample)으로 실행 중입니다. 실제 카메라가 아닙니다.</p>
  <p class="note" id="cropNote" hidden>내보낼 영역을 정하지 않아 카메라 화면 전체가 인터넷(학생 사이트)에 올라가고 있습니다. 자판기만 보이게 영역을 정해 주십시오.</p>
  <p class="note bad" id="lostNote" hidden>파이와 연결이 끊겼습니다. 다시 연결되면 자동으로 이어집니다.</p>
</div>
<main class="grid">
  <div class="side">
    <section class="card">
      <h2>미리보기</h2>
      <div class="stage" id="stage">
        <img id="preview" alt="카메라 미리보기" hidden>
        <div class="crop-box" id="cropBox" hidden></div>
        <div class="draft-box" id="draftBox" hidden></div>
        <p class="empty" id="empty">화면 없음</p>
      </div>
      <p class="hint">카메라가 찍는 전체 화면입니다. 초록 테두리 안쪽만 학생 사이트로 올라갑니다. 화면 위를 끌면 새 영역을 고를 수 있습니다.</p>
      <div class="row">
        <button type="button" class="btn primary" id="airBtn" disabled>방송 시작</button>
        <a class="btn" id="qrLink" href="/qr" target="_blank" rel="noopener">QR 안내 화면 열기</a>
      </div>
      <p class="msg" id="airMsg"></p>
    </section>
    <section class="card">
      <h2>내보낼 영역</h2>
      <div class="fields four">
        <label>왼쪽 x<input type="number" id="cropX" min="0" step="2"></label>
        <label>위쪽 y<input type="number" id="cropY" min="0" step="2"></label>
        <label>너비<input type="number" id="cropW" min="16" step="2"></label>
        <label>높이<input type="number" id="cropH" min="16" step="2"></label>
      </div>
      <div class="row">
        <button type="button" class="btn primary" id="cropApply">영역 적용</button>
        <button type="button" class="btn" id="cropReset">전체 화면으로</button>
      </div>
      <p class="msg" id="cropMsg"></p>
    </section>
  </div>
  <div class="side">
    <section class="card">
      <h2>상태</h2>
      <dl>
        <dt>학생 사이트</dt><dd id="fSite">-</dd>
        <dt>인터넷 송출</dt><dd id="fUpload">-</dd>
        <dt>카메라</dt><dd id="fCamera">-</dd>
        <dt>카메라 입력</dt><dd id="fInput">-</dd>
        <dt>올리는 사진</dt><dd id="fOutput">-</dd>
        <dt>파이 주소</dt><dd id="fAddress">-</dd>
        <dt>Wi-Fi</dt><dd id="fWifi">-</dd>
      </dl>
      <p class="hint">사진은 사이트에서 지금 보는 사람이 있을 때만 1초에 한 장씩 올라갑니다. 시청 시간과 하루 송출 시간은 사이트 관리 화면에서 정합니다.</p>
    </section>
    <form class="card" id="photoForm" novalidate>
      <h2>사진</h2>
      <div class="fields">
        <label>높이 <small>(픽셀)</small><input type="number" data-key="height"></label>
        <label>품질 <small>(30~95)</small><input type="number" data-key="quality"></label>
      </div>
      <label class="check"><input type="checkbox" data-key="denoise">노이즈 제거 (파이의 부담이 늘어납니다)</label>
      <div class="row"><button type="submit" class="btn primary">사진 설정 저장</button></div>
      <p class="msg"></p>
    </form>
    <section class="card">
      <h2>프로그램</h2>
      <p class="hint" id="serviceHint">종료하면 학생 사이트로 올리는 사진도 멈춥니다.</p>
      <div class="row">
        <button type="button" class="btn" id="restartBtn" hidden>다시 시작</button>
        <button type="button" class="btn danger" id="quitBtn">프로그램 종료</button>
      </div>
      <p class="msg" id="programMsg"></p>
    </section>
  </div>
</main>
<script src="/console.js"></script>
</body>
</html>
'''.encode()

CONSOLE_JS = r'''(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const inputs = [...document.querySelectorAll('[data-key]')];
  const cropInputs = ['#cropX', '#cropY', '#cropW', '#cropH'].map($);
  const dirty = new Set();            // 고치는 중인 칸은 서버 값으로 덮어쓰지 않는다
  let status = null;
  let failures = 0;
  let stopped = false;
  let cropDirty = false;
  let drag = null;

  const text = (selector, value) => { $(selector).textContent = value; };
  function say(element, message, bad) {
    element.textContent = message;
    element.classList.toggle('bad', Boolean(bad));
  }

  async function post(path, data) {
    const options = { method: 'POST', cache: 'no-store' };
    if (data !== undefined) { options.headers = { 'Content-Type': 'application/json' }; options.body = JSON.stringify(data); }
    const response = await fetch(path, options);
    let body = {};
    try { body = await response.json(); } catch {}
    if (!response.ok) throw new Error(body.message || '요청을 처리하지 못했습니다.');
    return body;
  }

  function source() {
    const camera = status && status.camera;
    return camera && camera.sourceWidth ? { width: camera.sourceWidth, height: camera.sourceHeight } : null;
  }

  function place(box, x, y, w, h) {
    const size = source();
    if (!size) { box.hidden = true; return; }
    box.style.left = (x / size.width * 100) + '%';
    box.style.top = (y / size.height * 100) + '%';
    box.style.width = (w / size.width * 100) + '%';
    box.style.height = (h / size.height * 100) + '%';
    box.hidden = false;
  }

  function render() {
    const camera = status.camera, settings = status.settings, address = status.address || {};
    const siteOff = camera.enabled && camera.allowed === false;
    const state = !camera.enabled || siteOff ? 'off' : camera.open ? 'on' : 'wait';
    $('#badge').dataset.state = state;
    text('#badgeText', siteOff ? '카메라 꺼짐 (사이트가 닫혀 있음)'
      : state === 'on' ? '방송 중' : state === 'off' ? '방송 꺼짐' : '카메라 연결 중');
    $('#sampleNote').hidden = !camera.sample;
    const upload = status.upload || {};
    text('#fAddress', address.ip || '확인하지 못함');
    text('#fWifi', (address.ssid || '확인하지 못함') + (address.ifname ? ` (${address.ifname})` : ''));
    text('#fCamera', state === 'on' ? '켜짐' : state === 'off' ? '꺼짐 (학생 사이트에는 얼마 뒤 "연결 대기 중"으로 보입니다)' : '연결하는 중' + (camera.error ? ': ' + camera.error : ''));
    text('#fInput', camera.sourceWidth ? `${camera.label || '-'} · ${camera.sourceWidth}×${camera.sourceHeight} · 초당 ${camera.sourceFps}장` : '-');
    text('#fOutput', camera.width ? `${camera.width}×${camera.height} · 품질 ${settings.quality}` + (upload.kb ? ` · 최근 ${upload.kb} KB` : '') : '아직 없음');

    const reasons = { closed_hours: '운영 시간이 아님', closed_date: '휴교일', camera_off: '관리자 화면에서 카메라를 끔', in_class: '수업 시간', scheduled: '예정된 시각이 되어 닫음' };
    let line = '사이트 상태를 확인하는 중';
    if (!upload.configured) line = '설정 안 됨' + (upload.message ? ': ' + upload.message : ' (아무것도 내보내지 않습니다. --set-upload 로 등록하십시오)');
    else if (upload.phase === 'error') line = '실패: ' + upload.message;
    else if (upload.phase === 'closed') line = `쉬는 중 · 사이트가 닫혀 있음 (${reasons[upload.reason] || upload.reason || '확인 중'})`;
    else if (upload.phase === 'idle') line = '쉬는 중 · 방송이 꺼져 있거나 카메라 연결 중';
    else if (upload.phase === 'ready') line = '대기 중 · 보는 사람이 없어 사진을 올리지 않습니다';
    else if (upload.phase === 'ok') line = '1초에 1장 올리는 중';
    else if (upload.phase === 'over') line = '쉬는 중 · 오늘 송출 시간을 모두 썼습니다';
    if (upload.configured && upload.photos) {
      line += ` · 켠 뒤 사진 ${upload.photos}장`;
      if (upload.secondsAgo !== null) line += ` · ${upload.secondsAgo}초 전 사이트와 연락`;
    }
    text('#fSite', upload.configured ? upload.site : '-');
    text('#fUpload', line);
    $('#cropNote').hidden = !(upload.configured && camera.enabled && !settings.crop);

    const air = $('#airBtn');
    air.disabled = false;
    air.textContent = camera.enabled ? '방송 중지' : '방송 시작';
    air.classList.toggle('stop', camera.enabled);
    air.classList.toggle('primary', !camera.enabled);

    for (const input of inputs) {
      const key = input.dataset.key;
      if (dirty.has(key) || document.activeElement === input) continue;
      if (input.type === 'checkbox') input.checked = Boolean(settings[key]);
      else {
        input.value = settings[key];
        if (status.ranges[key]) { input.min = status.ranges[key][0]; input.max = status.ranges[key][1]; }
      }
    }

    const size = source();
    const crop = settings.crop;
    if (crop && size) place($('#cropBox'), crop[0], crop[1], crop[2], crop[3]); else $('#cropBox').hidden = true;
    if (size) $('#stage').style.aspectRatio = `${size.width} / ${size.height}`;
    if (!cropDirty && size && !cropInputs.includes(document.activeElement)) {
      const shown = crop || [0, 0, size.width, size.height];
      cropInputs.forEach((input, index) => { input.value = shown[index]; });
    }

    $('#restartBtn').hidden = !status.service;
    text('#serviceHint', status.service
      ? '종료하면 학생 사이트로 올리는 사진도 멈추고, 파이를 다시 켤 때까지 켜지지 않습니다. 다시 시작은 몇 초 뒤 자동으로 돌아옵니다.'
      : '종료하면 학생 사이트로 올리는 사진도 멈춥니다. 다시 켜려면 파이에서 프로그램을 실행해야 합니다.');
  }

  async function refresh() {
    if (stopped) return;
    try {
      const response = await fetch('/status.json', { cache: 'no-store' });
      if (!response.ok) throw new Error('status');
      status = await response.json();
      failures = 0;
      $('#lostNote').hidden = true;
      render();
    } catch {
      failures += 1;
      if (failures >= 2) {
        $('#lostNote').hidden = false;
        $('#badge').dataset.state = 'wait';
        text('#badgeText', '연결 끊김');
      }
    }
  }

  // 미리보기: 1초마다 정지 화면을 새로 받는다. 다 받은 뒤에 바꿔서 깜빡이지 않게 한다.
  let loading = false;
  function refreshPreview() {
    const preview = $('#preview');
    if (stopped || !status || !status.camera.open || failures >= 2) {
      preview.hidden = true;
      $('#empty').hidden = false;
      text('#empty', status && !status.camera.enabled ? '방송이 꺼져 있습니다'
        : status && status.camera.allowed === false ? '사이트가 닫혀 있어 카메라를 꺼 두었습니다' : '화면 없음');
      return;
    }
    if (loading) return;
    loading = true;
    const next = new Image();
    next.onload = () => { loading = false; preview.src = next.src; preview.hidden = false; $('#empty').hidden = true; };
    next.onerror = () => { loading = false; };
    next.src = '/snapshot.jpg?t=' + Date.now();
  }

  // 방송 시작·중지
  $('#airBtn').addEventListener('click', async () => {
    if (!status) return;
    const turnOn = !status.camera.enabled;
    $('#airBtn').disabled = true;
    try {
      await post(turnOn ? '/camera/on' : '/camera/off');
      say($('#airMsg'), turnOn ? '방송을 시작했습니다.' : '방송을 중지했습니다. 학생 사이트에는 얼마 뒤 "연결 대기 중"으로 보입니다.');
    } catch (error) { say($('#airMsg'), error.message, true); }
    await refresh();
  });

  // 사진 설정
  for (const input of inputs) input.addEventListener('input', () => dirty.add(input.dataset.key));
  for (const form of [$('#photoForm')]) {
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const message = form.querySelector('.msg');
      const changes = {};
      for (const input of form.querySelectorAll('[data-key]')) {
        if (input.type === 'checkbox') { changes[input.dataset.key] = input.checked; continue; }
        const value = Number(input.value);
        if (input.value.trim() === '' || !Number.isInteger(value)) { say(message, '숫자를 정수로 적어 주십시오.', true); input.focus(); return; }
        changes[input.dataset.key] = value;
      }
      try {
        const result = await post('/settings', changes);
        for (const key of Object.keys(changes)) dirty.delete(key);
        say(message, result.saved ? '저장했습니다. 다음 사진부터 적용됩니다.' : '적용했지만 파일로 저장하지 못했습니다. 다시 켜면 이전 값으로 돌아갑니다.', !result.saved);
        await refresh();
      } catch (error) { say(message, error.message, true); }
    });
  }

  // 내보낼 영역: 미리보기 위를 끌어서 고르거나 숫자로 적는다
  const even = value => Math.max(0, Math.round(value / 2) * 2);
  function pointIn(event) {
    const box = $('#stage').getBoundingClientRect();
    return { x: Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)), y: Math.min(1, Math.max(0, (event.clientY - box.top) / box.height)) };
  }
  function draftFrom(a, b) {
    const size = source();
    const x = even(Math.min(a.x, b.x) * size.width), y = even(Math.min(a.y, b.y) * size.height);
    const w = Math.min(size.width - x, even(Math.abs(a.x - b.x) * size.width)), h = Math.min(size.height - y, even(Math.abs(a.y - b.y) * size.height));
    return [x, y, w, h];
  }
  $('#stage').addEventListener('pointerdown', event => {
    if (!source() || $('#preview').hidden || event.button > 0) return;
    drag = pointIn(event);
    $('#stage').setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  $('#stage').addEventListener('pointermove', event => {
    if (!drag) return;
    const [x, y, w, h] = draftFrom(drag, pointIn(event));
    place($('#draftBox'), x, y, w, h);
  });
  function endDrag(event) {
    if (!drag) return;
    const area = draftFrom(drag, pointIn(event));
    drag = null;
    if (area[2] < 16 || area[3] < 16) { $('#draftBox').hidden = true; return; }
    cropDirty = true;
    cropInputs.forEach((input, index) => { input.value = area[index]; });
    place($('#draftBox'), ...area);
    say($('#cropMsg'), '점선이 새 영역입니다. "영역 적용"을 누르면 올리는 사진에 반영됩니다.');
  }
  $('#stage').addEventListener('pointerup', endDrag);
  $('#stage').addEventListener('pointercancel', () => { drag = null; $('#draftBox').hidden = true; });
  for (const input of cropInputs) {
    input.addEventListener('input', () => {
      cropDirty = true;
      const values = cropInputs.map(item => Number(item.value));
      if (values.every(Number.isInteger) && values[2] >= 16 && values[3] >= 16) place($('#draftBox'), ...values);
    });
  }
  async function sendCrop(crop, done) {
    try {
      const result = await post('/settings', { crop });
      cropDirty = false;
      $('#draftBox').hidden = true;
      say($('#cropMsg'), result.saved ? done : done + ' 파일로는 저장하지 못했습니다.', !result.saved);
      await refresh();
    } catch (error) { say($('#cropMsg'), error.message, true); }
  }
  $('#cropApply').addEventListener('click', () => {
    const values = cropInputs.map(input => Number(input.value));
    if (cropInputs.some(input => input.value.trim() === '') || !values.every(Number.isInteger)) { say($('#cropMsg'), '숫자 네 개를 정수로 적어 주십시오.', true); return; }
    const size = source();
    const whole = size && values[0] === 0 && values[1] === 0 && values[2] === size.width && values[3] === size.height;
    sendCrop(whole ? null : values, '영역을 적용했습니다.');
  });
  $('#cropReset').addEventListener('click', () => sendCrop(null, '전체 화면을 내보냅니다.'));

  // 프로그램 종료, 다시 시작
  $('#quitBtn').addEventListener('click', async () => {
    if (!confirm('프로그램을 종료할까요? 학생 사이트로 올리는 사진도 멈춥니다.')) return;
    try {
      await post('/quit');
      stopped = true;
      say($('#programMsg'), '프로그램을 종료했습니다. 이 창은 닫아도 됩니다.');
      $('#badge').dataset.state = 'off';
      text('#badgeText', '종료됨');
      refreshPreview();
    } catch (error) { say($('#programMsg'), error.message, true); }
  });
  $('#restartBtn').addEventListener('click', async () => {
    if (!confirm('프로그램을 다시 시작할까요? 보고 있던 방문자의 화면이 잠시 멈춥니다.')) return;
    try {
      await post('/restart');
      say($('#programMsg'), '다시 시작하는 중입니다. 몇 초 뒤 자동으로 이어집니다.');
    } catch (error) { say($('#programMsg'), error.message, true); }
  });

  refresh().then(refreshPreview);
  setInterval(refresh, 2000);
  setInterval(refreshPreview, 1000);
})();
'''.encode()


# ───────────────────────── 글꼴과 QR 안내 화면 ─────────────────────────

# Jua 글꼴(SIL 오픈 폰트 라이선스 1.1, Copyright 2018 The BM JUA Project Authors)에서 필요한 글자만 추린 WOFF2.
# 송출 콘솔의 로고("재빵소")에 쓴다. 예전 방문자 화면의 글자에 맞춰 추린 것을 그대로 둔다(로고 글자가 들어 있다).
# tools/embed_font.py 가 아래 두 표시 사이를 쓰던 자리다. 직접 고치지 않는다.
FONT_WOFF2_B64 = (
    # <jua-font>
    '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'
    'tHZeBxI3IjT40K5LSGGshb7r6LunjWwjDvKFdpehVy6dWR0MdZAQECJxQqfwgXmXmb3GRjd7qMS5zuIl86PljioYAP9kdHx4rH4F'
    'upNKdwQvQ9HwVcXfMS7oi/1/OPda/Kcu/DfODW7/y+ttDjCXA6FsC2QrYiZ1Xmwl3In+B7/Mh5+e6mOLY8ex89jHWNeYe2xqbH0M'
    'Tb35CtlptJvNmC2c/R6dxsbk2D92HIvmguaW5p0nZ+ZP2PjjClbJJrD97AQ7w4pcKa9zyp7u4fv5Df6Mv+Jv+dczZ41CtJAjrAhY'
    '2BeTAsNALjJiojginolMPBMfw3UoDAOlARnIFXK/fC//Tk3JqXcar85Q76ivUBkqQCWoAlWjGcSiZbSJMAqgEzDznHMr55xz99x7'
    '7jvXft7xvHZ+5fzfS3IJLoQvzF3gLny7UHmh9kLzhW/LX8t/VmUX11/cC+AS4TXppYxLeZeH+4719ffd6Hvab3hacHrxaY/T0f3b'
    '+6sG9M5Ynllwpnng1MCTgamBlwNk3qKXQvnmX2DRJaaptOp6uuYL+KTvoZtDk3vWj7/k3bffec99ClYCapYVOqlACtFyFSixQaVq'
    'DVqMjBlNU0M1UWNqhpqrptZqtH/d6K2Ler+O9IB+ZKxjWyzF/Xgaz2IRH1jR1h6r37omBSSaFJBzf5o/OpARqAicBm6D2cHAoBRy'
    'DJ0JLYWewy4shOsj8WACrRAPqVAA9ba7HWE32yt7pXvN//HhqSjwbywpuy929/RAiKlnf0toozqxN93rWtV1z5v3XQWqO9vVAWjs'
    'SvCxe6VPGTx+UPj/9+JeyD+7Ojc1TBwTwlAMAd+aLyGHB3ARzsAx2ARrYBnMg5ZNROOnUUQX0wV0Jk3QGO3esK1fCifDVsKGw/LC'
    '3FxnV/DofehhKA0NhibUukIqgPU332BuLTV1oJo888jMUW+7ttw14nbwh0Guck43O8njIUX6xSaFU5HmXKbmqVlqnGqmIimSvCYt'
    'sobESH/Sx3a2yXa8HWW9W9+teesV4SYaiCoin2AIQNiY9XgP3oVbGDfABlgECMwAGoQCDLgUXmOnGMOqsViMECMZlxyUFElWiRmB'
    '3IA3YA+wY971POd5wvM5zwc8p4+ZWvTp0otL315aX1RcZCkyFqlFfAG5EfIi6SWnSA9pJ82khlSSPPfjvtwnockcCZMJgpfW7V/D'
    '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'
    '7zsc7L/5NAAAAA=='
    # </jua-font>
)
FONT_WOFF2 = base64.b64decode(FONT_WOFF2_B64) if FONT_WOFF2_B64 else b''

# QR 안내 화면. booth/qr.html 을 tools/embed_qr.py 가 그대로 넣는다(zlib + base64). 손으로 고치지 않는다.
QR_PAGE_B64 = (
    # <qr-page>
    'eNp0ulmv9Fx6HXbvX/G6c2HH1CcWZ1JWC+FYnItDcbwJOBbneU4uZLtjKLIC20k7sgFJURDJjgMFaEQdWwZ05Z/T79f/IXy7W7Zi'
    'J3VxDrm5uYdnr+dZa9U5v/k30z5ZziH7Uixt81t/4ze//frSRN3nhz+o+x98a8ii9Lf+xpcvv9lmS/QlKaJpzpYf/mBd8u/IH/zH'
    'B13UZj/8wVZm+9BPyw++JH23ZN3dcS/Tpfhhmm1lkn33i5tf+1J25VJGzXdzEjXZD6Ff+/JX732Xl8sPk37Lpv9s6KXI2uy7pG/6'
    '6a+N/l/kv/j8Z72nPu6X+a917PqyS7Pjlx3/5nffffn+D3/65ee/93vf/+Fffv+Hv/3l609+/LN/96ff//4/+f5Hf/Dl+3/2o69/'
    '9tOf/V//4Os//tGXr//md77+L3/2/T//k+//1W/fT373Z3/+x7/25fv/+adff/zjr//rH/yix5//9Ovf/+mvHn/93R9//Ud/8utf'
    'vvvuPy6pWJbhu2xcy+2HP2B/uaDv7CxZp3I5vzP6pkzOv7bSNMujtVm+m6fky9/q+i77W3/3y5xM5fCrprWbozz7ruya8pfPlrPJ'
    '/r8f5feYv3iSRkv0G3/3S9l+/vrtPWWXJb8ads6a/H4ljubsu3tl/2HqvJ/a76JkKfvuV22/jOFSLk32W9//0Z99/Xf/9/f/8Pe+'
    '/LdfTOsOwO/cofjy83/x46//+qe/Cf6yz7fe94LqL1PW/PAH5T3rD74UU5bfW/22jl/75Xi/2Ma3qy9fwL/z5T+O+5+O+uv/4dTu'
    'yP8PP/76Fz/++d/76dd/+X/+/J/99Mv3v/+TXwT/+z/8i5//6Cdff/Rvvx3y97//D78d17eD+id/8O3xL+a4P19/8q+//tlffP9H'
    '/+RXI//sz//yy89+8i++weH7f/Df//t/+/X/+N9vNHz9l3/27//tz/7it3/2lz/9NuX3/9NPfznFH/13X//4T3/2k//xF41//Nvf'
    '/9Gf/vyf/fP/Nwj+aiJ5jb78coS/bUvqlxtLP//x73z5+T/+yc9/9y++fP22lZ9+/6M//v53/+QL9Ot3MrD9cE7lp1i+wA+I/PIu'
    'si+M9kV26C/G1Ff3gX2h16Xop/m//Cu8/uFfBeduuFf4k3v+bxPeW/v6r37vy/f/5sdf//hPvnz90f/2/e//zl9f19L3zQxmbZyl'
    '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'
    '0dSFqamdVnV7rxY7zQcWlOqSmp0LNPW9zbmd7L4yVdfz2Xh8YS5lrFS3I+XDUr5+mixXa7Nrs+XGbn3/Wi4T3y4ur29vxFeW86V8'
    '5DBWqNaUzALEBWvWVKAsZ2WpFdteWaorKyvFulxZuba/saWtKds70yf5mczOfKaxdhjYKSZP1L18Ro5uHBnT9UJVSs9fq4unp6dL'
    'VnNLqUxMVovbhxMzqeTSxkb6tCbXVuXdU6XeOsztL53UNlYLVqww39pd2wJnSF2pbIq1fKCVlbYWFovThro0U1jaKOWNyI6cB810'
    'bT1bnJTl08LOfmNOLy6epubyjXxtcSGWmZwptdTa1owUmC9OHE2cBjKKebgFjsV+ZmJzpbrQsMrH0a0TqbC2sCJmYrm57Paxnt2N'
    'r+9klyLZfGB9Zqpc3lnWs7KVP4wEluWFYlNurWxUy6etqbgm703Hj5JWK728W12cLdZKKkRWmaOdekYq704tr+4UtnIpMbs1uXsq'
    '7S7uFi1LrmfBAY/OnajltJqbX0rhB1rlzN5hdPZaUk0vJzbnM+JWQoxl9pIpZWmrGZDFlQ2zXFqy8ruTampOKezm1k+3NjdWI8d7'
    'e1bi1MrUGhuFycxmvapes9atmrGykK+kqzvq3v5svXi8s1baXlhbLO6Z69nNzP5yfk65tqYtzEb2VtPLW4Y8bYBWSVirgdZuIr5c'
    'XL6mHE1bkhpLTZit8uHStpVrHUvK/MmEZtb31wDy5lp6b2NHndTmrxVPo5vRdG3vVJW2KlO5pFTe2V7aXTtc3d4KVKYOjeVAXd4H'
    'z21Rak5mK2sQfDVUS5Pzy1ZsXS1p9ZVrib1ZMb12nNzPW9llYzuvJZdLtcZebqKyLas7yk56L3E4d5rY3W4lJPHweHW7ES0u1fOx'
    'w+pMqhabj1y7Fl2MTa9l0s2slYisFRaOFyIL+7XGTDSQFNW17fl8ayLRiu1cyx/ryai4k1gLbFTmdlcWSkYrdlydPjJ3tmr75f3V'
    'BmBibX0pu96IV5TYQnOiVp05LBescjO7XtppVFR1Fj+jL57oqfhcJDMbnamvRoABSwX1tBCYjxq7gdNCLFA11o4T+8d7xeUJOVde'
    'nopsLefnS/XZvWJeTgZW5Uiikl2ejgV2j66lEilpc25ifS8wsx+bSxzt6rtKc6p6bXtn6igxr0Ty5VTJiFTN4gnEM1IqAHHfSUks'
    'XpvePNKqW5MzO43lucNWFL+HV05PqObOTLHUFGd3a9X1amVpbbWxNaPtbG3P75YXNmevGavzkWOziV9Cmja1VnVuI56RMwvRxHz+'
    'cHpzVdsp1uPFCsCQmIyWS9ml5WXLmM82q4vJ7EomYWQXMytRee/4OH5Nnaqn9grTuwVzMZBSCsvyXH1zdSsdCCSmsrlpUHArm9mE'
    'tTJfaB42ImuBGfBnzdl8Q86VTtVmYb21vrC0cpwuR/a3jsWAlIjsK+Lkgqyqk8ZGczq+PNvYMlaOj0+3a/pcYX15Pm9Mn+5u79WV'
    'DYhyFuc3NzOzhrI+ldYmp6TkVGpnodnaz1nL2fWlzcOphXkImpTt5UqpNJsozjWOThfEtLnQqs9Fqxs7+0sTm1E1MTW7pchGQok3'
    'dhYnkvr67MbioZw4mqtmT4tbrej+XGVei0piU5nZkpqphYK8YCTL08uxRX3hWq4YNXKbM2K6aoLbW5loHu3P7tQ2pal0dn+qnihm'
    'dg4z5kprtji1fpTbXi+aR3ON5FQiC/5xfDeXyy7OrU4o66daZW5vL5u2YntH27NzE7WyvDSzurC1aVS0jdqMdLqjJEQrPzuX0au7'
    '89vx3cXyohhQF46KyVZ9Y9uSjpuB6ZSmGWspcV0xpeZWWsrEy0eTm5nUdrkazcU2Y83pwEzpSLbqmemFZiUxNb04vb+3kigsrjUb'
    'i5s7ldyCJAey61VZmz9aXVncKmzp+zuZDasuHm7mjcDOdn53eXniOJ+cnliydKmwu58vifJUaR6UYX1pojqRKIoneTM7ubO6Vsiv'
    'rC4E1rRT/dScm5pcOY1PRU9P1GMlPT+tLB5XKvW19Gx+v7U4szUVLy+UjxLG1FQpkM5tHa7mZ0v7yQ2rUj2NHEVWE2sSxJfbpenF'
    'rfnd9HJkdk86PplO5SeaO7OZY2U9sbeY2t/ObeZ2N634IR6Hqkw05jYOl5OyMZtPHmarJ/GN+Hxqayup5XWxOA0eeWApszmT2tYX'
    'qovKzvJ063RHWzwyY8WyZir18kZpF8xyoFZL51q52MnJdqS6VDhRU0exyfKu2Vjby2itzEy1WFnS9te21o+2DtfzhW19dkM0tMj+'
    'hCG3pEhWOhULO1tbzdbeRhPWthLbWKmWoqm91tqatrS1sbibreiJ4+rRtZnU7pYGBi0xube2V8zNV6vJUmtJOUzsT22vncori9PG'
    'kjRd287OniTL9VxJnjqJrS1FctsZOadK4P2k5yYKh+mFrenKzvTubqxaqzTkhYC+pbT0SqqycZSObOSqUjFf3NuaN+X1LdCM6b3F'
    '7JoVXWnuS/l0bkY0spmdjb29SSl1WltsNCrNxvak3NirLWrb8lptYTIuz58mtvb3FUlNZrPlRna2uDw25BcKulFRLN/QiV4oSEP+'
    'yBXhauSwroQKetUaF65ERoWbrwnwM2LouiXcIM+CkNPLuhEycyW1oo4IZa1YskZZVSiULY4IbxTIj1uYU4w8LVYKcbdYqx5BqZSM'
    'pSWusaU2LSiW84lcQnKLK3VLxUGSyZSczLrlZa0KULyhptVknhulaKhqFcpj2VQ2objlx0Yorxg4r1iIxaS0p4ashQKaUnNulVlS'
    '8vrJiBAVRKnWFGIJ+McoZhVfMhUUEvBfXA4K4WjCH4Qm2GJAA0n224MCrp89vfXs+4sRofP4QfuPX/6PP7e/Onv+y+87D28Ji3Ul'
    'CNUXQvvrp+0nT7Ho2deP2x/dC2NV+5cfCc+++ebZ0/Nn57eE5/fut9+53/63u52HF+2H3wtQ1vn8AWnw1Z32Z98L7bdvt9/7NAzk'
    'dJGjWyUtNyKYLdNSK6G6FhRCSq1WVkO0JChMAlqPlpXcJnmfBX4ICkMT2ETYnBbmSH9hRdWHoHhZKRfrVVYIBaZSNUOmamgcOYCr'
    'RoQhAB7qG4rhs2Fg+KBsdkW4IWT1ZsjUTrUq8FFWN/KqEYIimxFLVqUchPJ8C5qWVEouMRr9K7sBrWLTVhSjqAETREeFvGbWykpr'
    'RCiUVRgN/w3lNUPNWZoOLYCl65WqDW5WyR0VDb1eBX6jwGaL/lHK93YJoMehJYpLqKBUtHLLrob1Qg9SYbaqVkk1NXNEqOpV1cHJ'
    'iZo90qwQbVPRER24aKVqaUpZU0w1PyqcAAZCWUNVgGGPVLUWUsplHmPZumXp1aCgVWt1EFAy4Qi8lQD71qinEdTm6oaJK6jpWtVS'
    'DW/9SEHP1c1QQzO1bFllQ3oLYQi9blGBiwGHm3pZywtvxGVFTBZG7boQKBNTtUgTewqzUUToAOsMCaz8eknL59XqAVQ6FMJ64XWt'
    'UtMNC5CBTV9jEtP5LfD2251HZyA0n38OIiG0v73V/vBB+3c/ALOHhZqhFlTDDBlqvp5T86GKjuQF2fle6Dx82vmHs87HdztnD1CA'
    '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'
    # </qr-page>
)
QR_PAGE = zlib.decompress(base64.b64decode(QR_PAGE_B64)) if QR_PAGE_B64 else b''


# ───────────────────────── 실행 ─────────────────────────

def parse_crop(text):
    try:
        x, y, w, h = (int(part) for part in text.split(','))
    except ValueError:
        raise argparse.ArgumentTypeError('x,y,w,h 형태의 정수 네 개로 적으세요 (예: 320,0,1280,1080)') from None
    if min(x, y) < 0 or min(w, h) < 16:
        raise argparse.ArgumentTypeError('x, y는 0 이상, w, h는 16 이상이어야 합니다')
    return x, y, w, h


def ranged(low, high):
    def check(text):
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError('정수로 적으세요') from None
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f'{low}~{high} 사이로 적으세요')
        return value
    return check


# 교내용 방문자 화면(8080)과 이어지는 영상(MJPEG)을 없애기 전에 쓰던 옵션. 예전 실행 줄이 그대로 넘겨도
# 멈추지 않게 받기만 하고 쓰지 않는다.
LEGACY_OPTIONS = ('--port', '--watch-seconds', '--cooldown', '--daily-seconds', '--max-viewers', '--session-mib', '--max-fps')


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='재빵소: 자판기 앞 카메라 화면을 학생 사이트로 1초에 한 장씩 올립니다.')
    parser.add_argument('--sample', action='store_true', help='카메라 없이 테스트 영상으로 실행')
    parser.add_argument('--admin-port', type=ranged(1024, 65535), default=8081, help='송출 콘솔 포트. 이 파이에서만 열림 (기본 8081)')
    parser.add_argument('--camera-index', type=ranged(0, 16), default=0, help='USB 카메라 번호 (기본 0)')
    parser.add_argument('--crop', type=parse_crop, help='내보낼 영역 x,y,w,h. 자판기만 보이게 자를 때')
    parser.add_argument('--denoise', action='store_true', default=None, help='약한 노이즈 제거. 파이의 부담이 늘어남')
    parser.add_argument('--set-upload', action='store_true', help='인터넷 송출(학생 사이트) 주소와 장치 토큰을 등록하고 끝낸다')
    # 아래 값은 송출 콘솔과 사이트 관리 화면에서도 바꿀 수 있다. 우선순위: 명령 옵션 > 저장 파일(jaebbangso.json) > 기본값
    parser.add_argument('--height', type=ranged(240, 1080), help='올리는 사진의 높이 (기본 720)')
    parser.add_argument('--quality', type=ranged(30, 95), help='올리는 사진의 JPEG 품질 (기본 70)')
    for option in LEGACY_OPTIONS:
        parser.add_argument(option, dest='legacy', action='append', metavar='값', help='더 이상 쓰지 않음(받기만 하고 무시)')
    args = parser.parse_args(argv)
    if args.legacy:
        print('[안내] 더 이상 쓰지 않는 옵션은 무시합니다(교내용 방문자 화면과 시청 한도는 없어졌습니다).', flush=True)
    args.given = set()                  # 명령 옵션으로 직접 준 설정. 저장 파일보다 앞선다
    for key, option in SETTING_OPTIONS.items():
        if getattr(args, option) is None:
            setattr(args, option, False if key == 'denoise' else None if key == 'crop' else SETTING_RANGES[key][2])
        else:
            args.given.add(key)
    return args


SETTING_OPTIONS = {'height': 'height', 'quality': 'quality', 'denoise': 'denoise', 'crop': 'crop'}
SETTINGS_FILE = 'jaebbangso.json'       # 이 파일과 같은 폴더에 둔다. 숫자 설정만 들어간다


def use_saved_settings(args, saved):
    """저장 파일의 값을 채운다. 명령 옵션으로 준 값은 그대로 둔다."""
    for key, value in saved.items():
        if key in SETTING_OPTIONS and key not in args.given:
            setattr(args, SETTING_OPTIONS[key], tuple(value) if key == 'crop' and value else value)


def build(args, camera=None, announcer=None, settings_path=None):
    """송출 콘솔 서버를 만든다. 이 기기(127.0.0.1)에서만 열린다. 테스트에서는 가짜 카메라를 넣어 쓴다."""
    app = App(camera, announcer, settings_path)
    admin = LimitedServer(('127.0.0.1', args.admin_port), AdminHandler, app)
    return app, admin


def main(argv=None):
    args = parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        with suppress(Exception):
            stream.reconfigure(errors='replace')
    upload_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), UPLOAD_FILE)
    if args.set_upload:
        return set_upload(upload_path)
    try:
        load_opencv()
    except ImportError:
        print('OpenCV가 없습니다. 먼저 설치하세요:\n  sudo apt install -y python3-opencv python3-numpy', file=sys.stderr)
        return 2
    settings_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), SETTINGS_FILE)
    use_saved_settings(args, load_settings(settings_path))
    camera = Camera(args.camera_index, args.sample, args.height, args.quality, args.crop, args.denoise)
    announcer = Announcer(args.admin_port)
    try:
        app, admin = build(args, camera, announcer=announcer, settings_path=settings_path)
    except OSError as error:
        print(f'포트를 열 수 없습니다 ({error}). 이미 실행 중인 재빵소가 있는지 확인하세요.', file=sys.stderr)
        return 1

    upload_url, upload_token, problem = read_upload_file(upload_path)
    if upload_url:
        app.uploader = Uploader(camera, upload_url, upload_token)
        app.uploader.on_config = app.apply_remote
        # 켜지자마자 카메라를 열지 않는다. 사이트가 열려 있다는 답을 받은 뒤에만 연다.
        app.uploader.on_power = camera.set_allowed
        camera.set_allowed(app.uploader.server_open is True)
        announcer.site = app.uploader.site
    else:
        if problem:
            app.upload_problem = problem
        print(f"[인터넷 송출] 쓰지 않습니다. {problem or '등록되지 않았습니다 (python3 jaebbangso.py --set-upload).'}"
              ' 아무것도 내보내지 않습니다.', flush=True)

    threads = [threading.Thread(target=admin.serve_forever, kwargs={'poll_interval': .25}, daemon=True)]
    if app.uploader:
        threads.append(app.uploader.thread)
    camera.start()
    for thread in threads:
        thread.start()
    if args.sample:
        print('테스트 영상으로 실행합니다. 실제 카메라가 아닙니다.', flush=True)
    announcer.check()
    announcer.thread.start()
    with suppress(ValueError, OSError, AttributeError):
        signal.signal(signal.SIGTERM, lambda *_: app.quit.set())     # systemctl stop 으로 끌 때도 정리하고 끝낸다
    try:
        while not app.quit.wait(1):
            pass
        time.sleep(.3)                  # 콘솔에 보낸 응답이 나갈 시간을 준다
        print('종료합니다.' if app.exit_code == 0 else '다시 시작합니다.', flush=True)
    except KeyboardInterrupt:
        print('\n종료합니다.', flush=True)
    finally:
        app.stopping.set()
        announcer.stop.set()
        if app.uploader:
            app.uploader.stop.set()
        admin.shutdown()
        camera.close()
        admin.server_close()
    return app.exit_code


if __name__ == '__main__':
    sys.exit(main())
