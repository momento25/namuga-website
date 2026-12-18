#!/usr/bin/env python3
"""PR에서 바뀐 블로그 글의 image_prompt로 본문 대표 이미지를 만든다 (GitHub Actions 전용).

- 대상: 이 PR에서 바뀐 content/blog/*.md 중 image와 image_prompt가 있는 글
- 이미 같은 설명으로 만든 이미지가 있으면 건너뛴다 (images/blog/<slug>-hero.prompt.txt로 비교)
- 결과: images/blog/<slug>-hero.webp, 만든 글 목록을 generated.txt에 적는다
필요 환경변수: OPENAI_API_KEY, BASE_SHA
"""
import base64, io, os, subprocess, sys, json
import urllib.request, urllib.error
import yaml
from PIL import Image

STYLE = (
    "Photorealistic photograph. Natural light, warm and calm muted colors, everyday Korean home or neighborhood, "
    "subtle film grain, gentle depth of field, unretouched and honest. "
    "No text, no letters, no logos, no watermark. No clearly visible human faces."
)
MODELS = [m for m in [os.environ.get('IMAGE_MODEL'), 'gpt-image-2', 'gpt-image-1.5', 'gpt-image-1'] if m]

def changed_posts():
    base = os.environ['BASE_SHA']
    out = subprocess.run(['git', 'diff', '--name-only', f'{base}...HEAD', '--', 'content/blog/'],
                         capture_output=True, text=True, check=True).stdout.split()
    return [f for f in out if f.endswith('.md') and os.path.exists(f)]

def frontmatter(path):
    txt = open(path, encoding='utf-8').read()
    if not txt.startswith('---'):
        return {}
    return yaml.safe_load(txt.split('---', 2)[1]) or {}

def generate(prompt):
    key = os.environ['OPENAI_API_KEY']
    last = None
    for model in MODELS:
        body = json.dumps({'model': model, 'prompt': prompt, 'size': '1536x1024', 'quality': 'medium', 'n': 1}).encode()
        req = urllib.request.Request('https://api.openai.com/v1/images/generations', data=body,
                                     headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                data = json.load(r)['data'][0]
            if data.get('b64_json'):
                return base64.b64decode(data['b64_json']), model
            with urllib.request.urlopen(data['url'], timeout=120) as r:
                return r.read(), model
        except urllib.error.HTTPError as e:
            last = f'{model}: {e.code} {e.read().decode(errors="ignore")[:300]}'
            print(last, file=sys.stderr)
            if e.code in (400, 404) and 'model' in last.lower():
                continue
            raise SystemExit(last)
    raise SystemExit(last or 'no model worked')

def main():
    done = []
    for path in changed_posts():
        fm = frontmatter(path)
        image, scene = fm.get('image'), (fm.get('image_prompt') or '').strip()
        if not image or not scene:
            continue
        out = os.path.join('images', image)
        stamp = out.rsplit('.', 1)[0] + '.prompt.txt'
        if os.path.exists(out) and os.path.exists(stamp) and open(stamp, encoding='utf-8').read().strip() == scene:
            print(f'skip {path}: same prompt')
            continue
        raw, model = generate(f'{scene}\n\n{STYLE}')
        im = Image.open(io.BytesIO(raw)).convert('RGB')
        if im.width > 1280:
            im = im.resize((1280, round(im.height * 1280 / im.width)), Image.LANCZOS)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        im.save(out, 'WEBP', quality=80)
        # 휴대폰용 작은 이미지
        im.resize((800, round(im.height * 800 / im.width)), Image.LANCZOS).save(out.replace('.webp', '-800.webp'), 'WEBP', quality=78)
        open(stamp, 'w', encoding='utf-8').write(scene + '\n')
        print(f'made {out} with {model}')
        done.append(f'{out}|{fm.get("title", "")}|{model}')
    open('generated.txt', 'w', encoding='utf-8').write('\n'.join(done))

if __name__ == '__main__':
    main()
