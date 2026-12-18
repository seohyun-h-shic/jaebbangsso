"""송출을 시작하기 전에, 실제로 인터넷에 올라갈 화면 한 장을 파일로 저장해 눈으로 확인한다.

아무것도 올리지 않는다. 저장소의 송출기(edge-pi/pusher.py)와 같은 함수로 자르고 편다.
사용: python3 check_view.py [저장소 폴더] [--sample]
"""
import argparse
import os
from pathlib import Path
import sys

LIMIT = 512 * 1024   # 서버(api/device/frame.js)가 받는 사진 한 장의 최대 크기


def read_env(path):
    values = {}
    if path.is_file():
        for line in path.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                values[key.strip()] = value.strip().strip('\'"')
    return values


def main():
    parser = argparse.ArgumentParser(description='올라갈 화면 미리 보기(올리지 않음)')
    parser.add_argument('repo', nargs='?', default=str(Path.home() / 'jaebbangso-vercel'))
    parser.add_argument('--sample', action='store_true', help='카메라 대신 테스트 영상')
    parser.add_argument('--out', default=str(Path.home() / 'jaebbangso-view'))
    args = parser.parse_args()

    repo = Path(args.repo)
    sys.path.insert(0, str(repo / 'edge-pi'))
    import cv2
    from camera_preview import CameraSource, FrameStream, SampleSource
    from pusher import apply_crop, parse_crop
    from vision import SlotDetector, load_baseline, parse_quad, warp_vending_glass

    env = read_env(repo / 'edge-pi' / 'camera.env')
    crop_spec = env.get('BREAD_CROP', '')
    quad_spec = env.get('BREAD_QUAD', '')
    quad = parse_quad(quad_spec) if quad_spec else None
    crop = parse_crop(crop_spec) if crop_spec else None
    baseline_path = env.get('BREAD_BASELINE', '')
    baseline = load_baseline(baseline_path) if baseline_path else None

    source = SampleSource(1920, 1080) if args.sample else CameraSource('opencv', 1920, 1080, 30, 0)
    try:
        for _ in range(10):          # 노출이 자리 잡을 때까지 몇 장 버린다
            frame = source.read()
    finally:
        source.close()

    view = warp_vending_glass(frame, quad) if quad else apply_crop(frame, crop)
    jpeg, width, height = FrameStream.encode(view, 82, False)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o700)
    cv2.imwrite(str(out / 'full.jpg'), frame)
    (out / 'view.jpg').write_bytes(jpeg)

    if quad:
        mode = f'네 모서리 펴기(BREAD_QUAD={quad_spec})'
    elif crop:
        mode = f'잘라 내기(BREAD_CROP={crop_spec})'
    else:
        mode = '화각 설정 없음 — 화면 전체가 올라간다'
    print(f'화각      : {mode}')
    print(f'원본      : {out / "full.jpg"}  ({frame.shape[1]}x{frame.shape[0]}, 올라가지 않는다)')
    print(f'올라갈 화면: {out / "view.jpg"}  ({width}x{height}, {len(jpeg) / 1024:.0f} KB)')
    if len(jpeg) > LIMIT:
        print('주의      : 512 KB 를 넘어 서버가 받지 않는다. 화각을 좁히거나 품질을 낮춰야 한다')
    result = SlotDetector(baseline=baseline).analyze(view)
    print(f'빵 판별   : {result["filledCount"]}/{result["totalSlots"]}칸 (기준 사진 {"사용" if baseline is not None else "없음"})')
    if not quad and not crop:
        print('이 상태로 송출을 시작하지 마십시오.')
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
