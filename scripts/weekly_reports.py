#!/usr/bin/env python3
"""매주 월요일 리포트를 디스코드로 보낸다 (GitHub Actions 전용).

역할 봇이 설정돼 있으면 앱 카테고리(예: 「나무가 나뭇가지에게」)의 채널 쓰레드로:
  CMO 봇 → #마케팅 「블로그 리포트」   검색(구글 서치콘솔) + 사이트 방문 경로
  CPO 봇 → #제품   「앱 사용 리포트」  PostHog 앱 숫자
봇이나 채널이 없는 쪽은 예전처럼 나무 블로그 봇이 #블로그로 보낸다.
없으면 예전처럼 나무 블로그 봇이 #블로그 채널로 한꺼번에 보낸다.

환경변수
  CMO_BOT_TOKEN (예전 이름 KYLIE_BOT_TOKEN), CPO_BOT_TOKEN
  DISCORD_MARKETING_CHANNEL_ID, DISCORD_PRODUCT_CHANNEL_ID
  DISCORD_BOT_TOKEN, DISCORD_BLOG_CHANNEL_ID       (예비) 나무 블로그 봇
  REPORT_MODE   report(기본) / preview(보내지 않고 로그로만) / events(이벤트 이름 목록)
"""
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import app_report  # noqa: E402
import meeting  # noqa: E402
import seo_report  # noqa: E402

API = 'https://discord.com/api/v10'
THREAD_BLOG = '블로그 리포트'
THREAD_APP = '앱 사용 리포트'


def discord(method, path, token, body=None):
    req = urllib.request.Request(API + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': f'Bot {token}', 'Content-Type': 'application/json',
                                          'User-Agent': 'namuga-reports (https://namuga.app, 1.0)'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        print('디스코드 오류:', method, path.split('?')[0], e.code, e.read().decode(errors='replace')[:300])
        raise


def new_thread(token, channel, name):
    t = discord('POST', f'/channels/{channel}/threads', token,
                {'name': name, 'type': 11, 'auto_archive_duration': 10080})
    return t['id']


def find_or_make_thread(token, channel, name):
    guild = discord('GET', f'/channels/{channel}', token)['guild_id']
    for t in discord('GET', f'/guilds/{guild}/threads/active', token).get('threads', []):
        if t.get('parent_id') == channel and t.get('name') == name:
            return t['id']
    for t in discord('GET', f'/channels/{channel}/threads/archived/public?limit=50', token).get('threads', []):
        if t.get('name') == name:
            try:  # 보관된 쓰레드는 다시 연다
                discord('PATCH', f"/channels/{t['id']}", token, {'archived': False})
            except Exception:
                pass
            return t['id']
    t = discord('POST', f'/channels/{channel}/threads', token,
                {'name': name, 'type': 11, 'auto_archive_duration': 10080})
    print('쓰레드 새로 만듦:', name)
    return t['id']


def post(token, channel, content, embeds):
    r = discord('POST', f'/channels/{channel}/messages', token, {'content': content, 'embeds': embeds})
    print('디스코드 보냄:', content[:30])
    time.sleep(0.5)
    return r


def main():
    mode = os.environ.get('REPORT_MODE', 'report').strip() or 'report'
    if mode == 'events':
        app_report.list_events()
        return
    today = dt.datetime.now(seo_report.KST).date()
    blog = seo_report.build_search_embed(today)
    app = app_report.build(today)
    env = lambda k: os.environ.get(k, '').strip()
    bots = {'CPO': env('CPO_BOT_TOKEN'), 'CMO': env('CMO_BOT_TOKEN') or env('KYLIE_BOT_TOKEN'),
            'COO': env('COO_BOT_TOKEN')}
    bots = {k: v for k, v in bots.items() if v}
    if mode == 'preview':
        print(json.dumps([blog, app], ensure_ascii=False, indent=1))
        if env('ANTHROPIC_API_KEY'):
            meeting.run(blog, app, bots or {'CPO': 'x', 'CMO': 'x', 'COO': 'x'}, post, new_thread, today, dry=True)
        return
    blog_for_meeting, app_for_meeting = blog, app

    cmo = env('CMO_BOT_TOKEN') or env('KYLIE_BOT_TOKEN')
    cpo = env('CPO_BOT_TOKEN')
    mkt, prod = env('DISCORD_MARKETING_CHANNEL_ID'), env('DISCORD_PRODUCT_CHANNEL_ID')
    if blog and cmo and mkt:
        post(cmo, find_or_make_thread(cmo, mkt, THREAD_BLOG), '**주간 블로그 리포트**', [blog])
        blog = None
    if app and cpo and prod:
        post(cpo, find_or_make_thread(cpo, prod, THREAD_APP), '**주간 앱 사용 리포트**', [app])
        app = None
    # 예비: 나무 블로그 봇으로 #블로그에
    embeds = [e for e in (blog, app) if e]
    if embeds:
        seo_report.send('**주간 리포트** · 검색 · 사이트 방문 · 앱', embeds)

    try:
        meeting.run(blog_for_meeting, app_for_meeting, bots, post, new_thread, today)
    except Exception as e:  # 회의가 실패해도 리포트는 이미 나갔다
        print('주간 회의 실패:', e)


if __name__ == '__main__':
    main()
