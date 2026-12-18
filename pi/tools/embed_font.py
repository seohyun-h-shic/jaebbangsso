#!/usr/bin/env python3
"""Jua 글꼴에서 화면에 쓰는 글자만 추려 jaebbangso.py 와 qr.html 안에 넣는다.

화면 문구를 고친 뒤에 다시 실행한다. 파이에서는 실행할 필요가 없다(만드는 PC에서만).

    python -I booth/tools/embed_font.py

필요한 것
- booth/font-src/Jua-Regular.ttf  (github.com/google/fonts 의 ofl/jua, SIL 오픈 폰트 라이선스 1.1)
- pip install fonttools brotli

내려받은 글꼴 파일은 데이터로만 읽는다. 그래서 -I(격리 모드)로 실행한다.
"""
import base64
import io
import re
import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

BOOTH = Path(__file__).resolve().parents[1]
SOURCE = BOOTH / 'font-src' / 'Jua-Regular.ttf'
SERVER = BOOTH / 'jaebbangso.py'
POSTER = BOOTH / 'qr.html'

PY_BLOCK = re.compile(r'(    # <jua-font>\n)(.*?)(    # </jua-font>)', re.S)
CSS_BLOCK = re.compile(r'(/\* <jua-font> \*/)(.*?)(/\* </jua-font> \*/)', re.S)
ALWAYS = set(map(chr, range(0x20, 0x7F)))      # 숫자·영문·기호: 시간과 주소처럼 실행 중에 정해지는 글자
ALWAYS |= set('초분명시간')                      # 설정값으로 채우는 단위


def read(path):
    return path.read_text(encoding='utf-8')


def write(path, text):
    with open(path, 'w', encoding='utf-8', newline='\n') as file:
        file.write(text)


def server_text(source):
    """송출 콘솔 화면에 나가는 문자열(CONSOLE_HTML, CONSOLE_JS)만 꺼낸다.

    2026-12-16에 방문자 화면(INDEX_HTML, APP_JS)이 없어져, 이 글꼴을 쓰는 화면은 콘솔뿐이다.
    """
    parts = re.findall(r"^(?:CONSOLE_HTML|CONSOLE_JS) = r'''(.*?)'''\.encode\(\)", source, re.S | re.M)
    if len(parts) != 2:
        raise SystemExit('jaebbangso.py 에서 CONSOLE_HTML, CONSOLE_JS 를 찾지 못했습니다.')
    return ''.join(parts)


def make_subset(text, label):
    wanted = {ch for ch in text if ord(ch) >= 0x20} | ALWAYS
    font = TTFont(str(SOURCE), lazy=False, recalcTimestamp=False)   # 다시 실행해도 같은 결과가 나오게 한다
    cmap = font.getBestCmap()
    have = sorted(ch for ch in wanted if ord(ch) in cmap)
    # 한글·영문·문장 부호 가운데 글꼴에 없는 글자. 이모티콘과 그림 기호는 원래 기기 글꼴로 그린다.
    missing = sorted(ch for ch in wanted if ord(ch) not in cmap
                     and (0xAC00 <= ord(ch) <= 0xD7A3 or ord(ch) < 0x250 or 0x2010 <= ord(ch) <= 0x2027))
    options = subset.Options()
    options.flavor = 'woff2'
    options.hinting = False
    options.layout_features = ['*']
    options.name_IDs = [0, 1, 2, 3, 4, 5, 6, 13, 14]   # 저작권·라이선스 표기를 남긴다
    options.name_languages = ['*']
    options.notdef_outline = True
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=[ord(ch) for ch in have])
    subsetter.subset(font)
    buffer = io.BytesIO()
    font.flavor = 'woff2'
    font.save(buffer)
    data = buffer.getvalue()
    hangul = sum(1 for ch in have if 0xAC00 <= ord(ch) <= 0xD7A3)
    print(f'{label}: 글자 {len(have)}개(한글 {hangul}개) · WOFF2 {len(data):,} bytes')
    if missing:
        print('  글꼴에 없어 기본 고딕으로 나오는 글자: ' + ' '.join(f'{ch}(U+{ord(ch):04X})' for ch in missing))
    return data


def main():
    sys.stdout.reconfigure(errors='replace')        # 콘솔이 못 찍는 글자 때문에 멈추지 않게 한다
    if not SOURCE.exists():
        raise SystemExit(f'글꼴 파일이 없습니다: {SOURCE}')
    name = TTFont(str(SOURCE), lazy=True)['name']
    print('글꼴:', name.getDebugName(4), '·', name.getDebugName(0))

    source = read(SERVER)
    if not PY_BLOCK.search(source):
        raise SystemExit('jaebbangso.py 에 <jua-font> 표시가 없습니다.')
    encoded = base64.b64encode(make_subset(server_text(source), 'jaebbangso.py')).decode()
    rows = ''.join(f"    '{encoded[i:i + 100]}'\n" for i in range(0, len(encoded), 100))
    write(SERVER, PY_BLOCK.sub(lambda m: m.group(1) + rows + m.group(3), source, count=1))

    if POSTER.exists():
        page = read(POSTER)
        if not CSS_BLOCK.search(page):
            raise SystemExit('qr.html 에 <jua-font> 표시가 없습니다.')
        visible = CSS_BLOCK.sub('', page)
        encoded = base64.b64encode(make_subset(visible, 'qr.html')).decode()
        value = f'url("data:font/woff2;base64,{encoded}") format("woff2")'
        write(POSTER, CSS_BLOCK.sub(lambda m: m.group(1) + value + m.group(3), page, count=1))
    else:
        print('qr.html 이 아직 없어 건너뜁니다.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
