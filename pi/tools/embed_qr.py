#!/usr/bin/env python3
"""qr.html 을 jaebbangso.py 안에 그대로 넣는다. 송출 콘솔의 /qr 이 이 내용을 내보낸다.

qr.html 을 고친 뒤에 다시 실행한다. 글꼴도 다시 넣었다면 embed_font.py 다음에 실행한다.
파이에서는 실행할 필요가 없다(만드는 PC에서만).

    python booth/tools/embed_qr.py

원본은 qr.html 하나다. jaebbangso.py 의 <qr-page> 표시 사이는 손으로 고치지 않는다.
"""
import base64
import re
import sys
import zlib
from pathlib import Path

BOOTH = Path(__file__).resolve().parents[1]
SERVER = BOOTH / 'jaebbangso.py'
POSTER = BOOTH / 'qr.html'
BLOCK = re.compile(r"(QR_PAGE_B64 = \(\n)(.*?)(    # </qr-page>\n\))", re.S)


def main():
    page = POSTER.read_bytes()
    if b'\r' in page:
        raise SystemExit('qr.html 의 줄바꿈이 LF가 아닙니다.')
    source = SERVER.read_text(encoding='utf-8')
    if not BLOCK.search(source):
        raise SystemExit('jaebbangso.py 에 <qr-page> 표시가 없습니다.')
    encoded = base64.b64encode(zlib.compress(page, 9)).decode()
    rows = '    # <qr-page>\n' + ''.join(f"    '{encoded[i:i + 100]}'\n" for i in range(0, len(encoded), 100))
    with open(SERVER, 'w', encoding='utf-8', newline='\n') as file:
        file.write(BLOCK.sub(lambda m: m.group(1) + rows + m.group(3), source, count=1))
    print(f'qr.html {len(page):,} bytes -> jaebbangso.py 안에 {len(encoded):,} 글자')
    return 0


if __name__ == '__main__':
    sys.exit(main())
