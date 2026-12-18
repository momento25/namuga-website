#!/usr/bin/env python3
"""블로그 썸네일(틀 C) 만들기.

사용: python3 scripts/thumbnail.py --slug why-old-stories --title "어르신은 왜\n옛날 이야기를 자주 하실까" --branch "회상과 마음"
결과: images/blog/<slug>-card.webp (1200x750, 목록용) / images/blog/<slug>-og.jpg (1200x630, 공유용)
필요: pip install pillow numpy
"""
import argparse, os
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = os.path.join(ROOT, 'scripts', 'fonts')
ART = os.path.join(ROOT, 'images', 'home')
OUT = os.path.join(ROOT, 'images', 'blog')
INK = (46, 36, 25); MUTED = (92, 92, 92); FOREST = (75, 100, 24)

# 갈래 → (바탕색, 그림, 그림 높이 비율)
BRANCHES = {
    '부모님과 대화':     ((248, 236, 228), 'flower-bird.webp', 0.64),
    '기억 남기기':       ((238, 235, 242), 'tree-06.webp', 0.66),
    '어르신 디지털 생활': ((236, 241, 232), 'house-04.webp', 0.42),
    '그 시절 이야기':    ((245, 234, 214), 'tree-02.webp', 0.66),
    '시니어 활동':       ((232, 239, 243), 'listen.webp', 0.46),
    '회상과 마음':       ((244, 240, 226), 'tree-02-round.webp', 0.64),
}

def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)

def paper(rgb, W, H, seed):
    rng = np.random.default_rng(seed)
    base = np.array(rgb, np.float32)[None, None, :] * np.ones((H, W, 1), np.float32)
    n = rng.normal(0, 1, (H // 4, W // 4)).astype(np.float32)
    n = np.array(Image.fromarray(((n * 20) + 128).clip(0, 255).astype(np.uint8)).resize((W, H), Image.BICUBIC), np.float32) - 128
    fine = rng.normal(0, 3.2, (H, W)).astype(np.float32)
    return Image.fromarray((base + (n * 0.12 + fine)[:, :, None]).clip(0, 255).astype(np.uint8), 'RGB')

def art(name, h):
    im = Image.open(os.path.join(ART, name)).convert('RGBA')
    r = h / im.height
    return im.resize((round(im.width * r), h), Image.LANCZOS)

def shadowed(canvas, im, xy, blur=14, alpha=50):
    a = im.split()[3].point(lambda v: v * alpha // 255)
    sh = Image.new('RGBA', im.size, (46, 36, 25, 0)); sh.putalpha(a)
    pad = Image.new('RGBA', (im.width + 60, im.height + 60), (0, 0, 0, 0)); pad.paste(sh, (30, 30), sh)
    pad = pad.filter(ImageFilter.GaussianBlur(blur))
    canvas.alpha_composite(pad, (xy[0] - 30, xy[1] - 24))
    canvas.alpha_composite(im, xy)

def fit(title, maxw, size):
    while size > 40:
        f = font('MaruBuri-Bold.ttf', size)
        if max(f.getlength(l) for l in title.split('\n')) <= maxw:
            return f
        size -= 2
    return font('MaruBuri-Bold.ttf', size)

def render(title, branch, W, H, seed):
    bg, obj, ratio = BRANCHES.get(branch, BRANCHES['회상과 마음'])
    c = paper(bg, W, H, seed).convert('RGBA'); d = ImageDraw.Draw(c)
    o = art(obj, int(H * ratio))
    shadowed(c, o, (W - o.width - 40, H - o.height + (int(H * 0.08) if 'house' not in obj and 'listen' not in obj else -int(H * 0.08))))
    pill = font('Pretendard-SemiBold.otf', 24)
    pw = int(pill.getlength(branch)) + 64
    d.rounded_rectangle((70, 70, 70 + pw, 122), radius=26, fill=(255, 255, 255))
    d.text((70 + pw / 2, 96), branch, font=pill, fill=FOREST, anchor='mm')
    f = fit(title, 620, 62)
    y = 170 if H < 700 else 200
    for i, line in enumerate(title.split('\n')):
        d.text((84, y + i * f.size * 1.42), line, font=f, fill=INK)
    d.text((84, H - 80), 'namuga.app', font=font('Pretendard-Medium.otf', 24), fill=MUTED)
    return c.convert('RGB')

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--slug', required=True)
    p.add_argument('--title', required=True, help='줄바꿈은 \\n')
    p.add_argument('--branch', required=True, choices=list(BRANCHES))
    a = p.parse_args()
    title = a.title.replace('\\n', '\n')
    seed = sum(map(ord, a.slug))
    os.makedirs(OUT, exist_ok=True)
    render(title, a.branch, 1200, 750, seed).save(os.path.join(OUT, f'{a.slug}-card.webp'), quality=84)
    render(title, a.branch, 1200, 630, seed).save(os.path.join(OUT, f'{a.slug}-og.jpg'), quality=86, progressive=True)
    print(f'images/blog/{a.slug}-card.webp, images/blog/{a.slug}-og.jpg')

if __name__ == '__main__':
    main()
