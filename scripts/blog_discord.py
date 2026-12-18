#!/usr/bin/env python3
"""블로그 초안 PR을 디스코드 #블로그 채널에 버튼과 함께 알린다 (GitHub Actions 전용).

필요 환경변수
  DISCORD_BOT_TOKEN, DISCORD_BLOG_CHANNEL_ID  (GitHub Secrets)
  GITHUB_TOKEN, REPO, PR, EVENT_ACTION        (워크플로가 넣어 줌)
"""
import json, os, re, sys, time, subprocess
import urllib.request, urllib.error

REPO = os.environ['REPO']
PR = os.environ['PR']
ACTION = os.environ.get('EVENT_ACTION', 'opened')
GH = 'https://api.github.com'


def gh(path):
    req = urllib.request.Request(GH + path, headers={
        'Authorization': f"Bearer {os.environ['GITHUB_TOKEN']}",
        'Accept': 'application/vnd.github+json',
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def preview_url(sha, tries=40):
    """Vercel이 만든 미리보기 주소를 GitHub 배포 기록에서 찾는다 (최대 약 6분 기다림)."""
    for _ in range(tries):
        for d in gh(f'/repos/{REPO}/deployments?sha={sha}&per_page=10'):
            for s in gh(f"/repos/{REPO}/deployments/{d['id']}/statuses"):
                if s.get('state') == 'success' and s.get('environment_url'):
                    return s['environment_url'].rstrip('/')
        time.sleep(9)
    return None


def section(body, title):
    m = re.search(rf'### {re.escape(title)}\s*\n([\s\S]*?)(?:\n### |\n---|$)', body or '')
    return m.group(1).strip() if m else ''


def main():
    token = (os.environ.get('DISCORD_BOT_TOKEN') or '').strip()
    channel = (os.environ.get('DISCORD_BLOG_CHANNEL_ID') or '').strip()
    if not token or not channel:
        print('디스코드 봇 설정이 없어 알림을 건너뜀')
        return

    pr = gh(f'/repos/{REPO}/pulls/{PR}')
    sha = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip() or pr['head']['sha']
    files = gh(f'/repos/{REPO}/pulls/{PR}/files?per_page=100')
    added = [f['filename'] for f in files if f['status'] == 'added' and re.fullmatch(r'content/blog/[^/]+\.md', f['filename'])]
    slug = added[0][len('content/blog/'):-3] if len(added) == 1 else ''
    title = re.sub(r'^\[블로그 초안\]\s*', '', pr['title'])
    body = pr.get('body') or ''

    first_line = body.strip().splitlines()[0] if body.strip() else ''
    meta = re.sub(r'\*\*', '', first_line)
    summary = section(body, '3줄 요약')
    check = section(body, '확인이 필요한 것')

    preview = preview_url(sha)
    links = []
    if preview:
        links.append({'type': 2, 'style': 5, 'label': '미리보기', 'url': f'{preview}/blog/{slug}/' if slug else f'{preview}/blog/'})
    links.append({'type': 2, 'style': 5, 'label': 'PR 보기', 'url': pr['html_url']})

    if ACTION in ('opened', 'reopened'):
        heading = '새 블로그 초안이 도착했어요' if slug else '블로그 변경이 올라왔어요'
    else:
        heading = '블로그 초안이 수정됐어요'

    embed = {
        'title': title[:250],
        'url': pr['html_url'],
        'color': 0x4B6418,
        'description': (meta + '\n\n' + summary)[:3500],
    }
    if check:
        embed['fields'] = [{'name': '확인이 필요한 것', 'value': check[:1000]}]
    hero = f'images/blog/{slug}-hero.webp'
    if slug and os.path.exists(hero):
        embed['image'] = {'url': f'https://raw.githubusercontent.com/{REPO}/{sha}/{hero}'}

    payload = {
        'content': f'**{heading}** · 미리보기를 보고 괜찮으면 [발행]을 눌러 주세요.',
        'embeds': [embed],
        'components': [{'type': 1, 'components': [
            {'type': 2, 'style': 3, 'label': '발행', 'custom_id': f'publish:{PR}'},
            *links,
        ]}],
    }
    req = urllib.request.Request(
        f'https://discord.com/api/v10/channels/{channel}/messages',
        data=json.dumps(payload).encode(),
        headers={'Authorization': f'Bot {token}', 'Content-Type': 'application/json',
                 'User-Agent': 'namuga-blog-bot (https://namuga.app, 1.0)'},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print('디스코드 알림 보냄', r.status)
    except urllib.error.HTTPError as e:
        print('디스코드 알림 실패', e.code, e.read().decode(errors='ignore')[:500], file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
