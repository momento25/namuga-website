#!/usr/bin/env python3
"""매주 구글 서치콘솔 숫자를 디스코드 #블로그 채널로 보낸다 (GitHub Actions 전용).

필요 환경변수 (GitHub Secrets)
  GSC_CLIENT_ID, GSC_CLIENT_SECRET, GSC_REFRESH_TOKEN   대표 구글 계정 승인 (우선)
  GSC_SERVICE_ACCOUNT_JSON   또는 서비스 계정 열쇠(JSON 전체)
  POSTHOG_API_KEY, POSTHOG_PROJECT_ID   (선택) 사이트 유입 경로 + 앱 숫자 — 개인 API 키, query:read 권한
  POSTHOG_APP_PROJECT_ID   (선택) 앱이 다른 PostHog 프로젝트일 때
  DISCORD_BOT_TOKEN, DISCORD_BLOG_CHANNEL_ID
"""
import datetime as dt
import json
import os, re, subprocess, sys, urllib.error, urllib.parse, urllib.request

from google.oauth2 import service_account
from google.auth.transport.requests import Request

SITE = 'sc-domain:namuga.app'
KST = dt.timezone(dt.timedelta(hours=9))


def has_auth():
    return bool(os.environ.get('GSC_REFRESH_TOKEN', '').strip() or
                os.environ.get('GSC_SERVICE_ACCOUNT_JSON', '').strip())


def token():
    # 1순위: 대표 구글 계정으로 한 번 승인해 받은 리프레시 토큰
    if os.environ.get('GSC_REFRESH_TOKEN', '').strip():
        data = urllib.parse.urlencode({
            'client_id': os.environ['GSC_CLIENT_ID'].strip(),
            'client_secret': os.environ['GSC_CLIENT_SECRET'].strip(),
            'refresh_token': os.environ['GSC_REFRESH_TOKEN'].strip(),
            'grant_type': 'refresh_token',
        }).encode()
        req = urllib.request.Request('https://oauth2.googleapis.com/token', data=data)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)['access_token']
        except urllib.error.HTTPError as e:
            print('구글 로그인 오류:', e.code, e.read().decode(errors='replace')[:500])
            raise
    # 2순위: 서비스 계정
    info = json.loads(os.environ['GSC_SERVICE_ACCOUNT_JSON'])
    cred = service_account.Credentials.from_service_account_info(
        info, scopes=['https://www.googleapis.com/auth/webmasters.readonly'])
    cred.refresh(Request())
    return cred.token


def query(tok, start, end, dims=None, limit=25):
    url = f'https://www.googleapis.com/webmasters/v3/sites/{urllib.parse.quote(SITE, safe="")}/searchAnalytics/query'
    body = {'startDate': start.isoformat(), 'endDate': end.isoformat(), 'rowLimit': limit, 'dataState': 'final'}
    if dims:
        body['dimensions'] = dims
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        'Authorization': f'Bearer {tok}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r).get('rows', [])
    except urllib.error.HTTPError as e:
        # 구글이 알려 준 이유를 그대로 남긴다 (권한, API 꺼짐 등)
        print('서치콘솔 오류:', e.code, e.read().decode(errors='replace')[:800])
        try:
            info = json.loads(os.environ.get('GSC_SERVICE_ACCOUNT_JSON', '{}'))
            print('서비스 계정:', info.get('client_email'), '/ 프로젝트:', info.get('project_id'))
        except Exception:
            pass
        raise


def totals(rows):
    r = rows[0] if rows else {}
    return {k: r.get(k, 0) for k in ('clicks', 'impressions', 'ctr', 'position')}


def arrow(now, before, lower_is_better=False, pct=False, decimals=False):
    """전주 대비 변화. 순위는 숫자가 작을수록 좋다."""
    if not before:
        return ''
    diff = now - before
    if pct:
        if abs(diff) < 0.0005:
            return ' (=)'
        txt = f'{abs(diff) * 100:.1f}%p'
    elif decimals:
        if abs(diff) < 0.05:
            return ' (=)'
        txt = f'{abs(diff):.1f}'
    else:
        if diff == 0:
            return ' (=)'
        txt = f'{abs(int(diff))}'
    return f" ({'▲' if diff > 0 else '▼'}{txt})"


def path_of(url):
    return urllib.parse.urlparse(url).path or '/'


def published_last_week(since):
    """지난 7일 사이 main에 새로 들어온 블로그 글 (제목, slug)."""
    out = subprocess.run(['git', 'log', f'--since={since.isoformat()}', '--diff-filter=A', '--name-only',
                          '--pretty=format:', '--', 'content/blog/'], capture_output=True, text=True).stdout
    posts = []
    for f in sorted(set(l.strip() for l in out.splitlines() if l.strip().endswith('.md'))):
        if not os.path.exists(f):
            continue
        m = re.search(r'^title:\s*(.+)$', open(f, encoding='utf-8').read(), re.M)
        posts.append((m.group(1).strip() if m else f, f[len('content/blog/'):-3]))
    return posts


def send(content, embeds):
    tok = (os.environ.get('DISCORD_BOT_TOKEN') or '').strip()
    ch = (os.environ.get('DISCORD_BLOG_CHANNEL_ID') or '').strip()
    req = urllib.request.Request(f'https://discord.com/api/v10/channels/{ch}/messages',
                                 data=json.dumps({'content': content, 'embeds': embeds}).encode(),
                                 headers={'Authorization': f'Bot {tok}', 'Content-Type': 'application/json',
                                          'User-Agent': 'namuga-blog-bot (https://namuga.app, 1.0)'})
    with urllib.request.urlopen(req, timeout=30) as r:
        print('디스코드 보냄', r.status)


# ── PostHog: 어디서 들어왔는지 (네이버·구글·인스타 …) ─────────────────
PH_HOST = os.environ.get('POSTHOG_HOST', 'https://us.posthog.com').rstrip('/')
SOURCES = """multiIf(
    d ILIKE '%naver%', '네이버',
    d ILIKE '%google%', '구글',
    d ILIKE '%instagram%', '인스타그램',
    d ILIKE '%daum%' OR d ILIKE '%kakao%', '다음·카카오',
    d ILIKE '%bing%', '빙',
    d ILIKE '%chatgpt%' OR d ILIKE '%openai%' OR d ILIKE '%perplexity%' OR d ILIKE '%claude%', 'AI 검색',
    d = '$direct' OR d = '' OR d IS NULL, '직접 방문',
    '기타')"""


def hogql(sql):
    req = urllib.request.Request(
        f"{PH_HOST}/api/projects/{os.environ['POSTHOG_PROJECT_ID'].strip()}/query/",
        data=json.dumps({'query': {'kind': 'HogQLQuery', 'query': sql}}).encode(),
        headers={'Authorization': f"Bearer {os.environ['POSTHOG_API_KEY'].strip()}",
                 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r).get('results', [])
    except urllib.error.HTTPError as e:
        print('PostHog 오류:', e.code, e.read().decode(errors='replace')[:500])
        raise


def entries_sql(start, end, extra_select='', group=''):
    # 바깥에서 들어온 페이지뷰만 센다 (사이트 안에서 옮겨 다닌 건 제외)
    return f"""
        SELECT {SOURCES} AS src{extra_select}, count() AS n
        FROM (
            SELECT properties.$referring_domain AS d, properties.$pathname AS path
            FROM events
            WHERE event = '$pageview'
              AND properties.$host ILIKE '%namuga.app%'
              AND timestamp >= toDateTime('{start} 00:00:00', 'Asia/Seoul')
              AND timestamp <  toDateTime('{end} 00:00:00', 'Asia/Seoul')
              AND (d IS NULL OR d NOT ILIKE '%namuga.app%')
        )
        GROUP BY src{group}
        ORDER BY n DESC
        LIMIT 50"""


def visits_field(today):
    """최근 7일(어제까지) 유입 경로 필드. 키가 없거나 오류면 None."""
    if not (os.environ.get('POSTHOG_API_KEY', '').strip() and os.environ.get('POSTHOG_PROJECT_ID', '').strip()):
        return None
    end = today                                   # 오늘 0시 전까지 = 어제까지
    start = end - dt.timedelta(days=7)
    pstart = start - dt.timedelta(days=7)
    try:
        now = {r[0]: r[1] for r in hogql(entries_sql(start, end))}
        prev = {r[0]: r[1] for r in hogql(entries_sql(pstart, start))}
        naver_pages = [r for r in hogql(entries_sql(start, end, ', path', ', path')) if r[0] == '네이버'][:3]
    except Exception as e:
        return {'name': '어디서 들어왔나 (사이트 방문)', 'value': f'PostHog 숫자를 못 가져왔어요: {e}'[:300]}
    order = ['네이버', '구글', '인스타그램', '다음·카카오', '빙', 'AI 검색', '직접 방문', '기타']
    lines = [f"**{k}** {now.get(k, 0)}{arrow(now.get(k, 0), prev.get(k, 0))}"
             for k in order if now.get(k) or prev.get(k)]
    total = sum(now.values())
    head = f"바깥에서 들어온 방문 {total}{arrow(total, sum(prev.values()))}"
    if naver_pages:
        lines.append('네이버에서 많이 들어온 페이지: ' + ', '.join(f"{r[1]} ({r[2]})" for r in naver_pages))
    return {'name': f'어디서 들어왔나 · {start.month}/{start.day}~{(end - dt.timedelta(days=1)).day}일 (사이트 방문)',
            'value': head + ('\n' + '\n'.join(lines) if lines else '\n아직 방문 기록이 없어요')}


# ── PostHog: 앱 사용 (활성 사용자 · 새 사용자 · 재방문 · 주요 행동) ──────────
APP_FILTER = "properties.$lib IN ('posthog-react-native', 'posthog-ios', 'posthog-android')"


def app_project():
    return (os.environ.get('POSTHOG_APP_PROJECT_ID', '').strip()
            or os.environ.get('POSTHOG_PROJECT_ID', '').strip())


def app_embed(today):
    """앱 주간 숫자 embed. 키가 없으면 None."""
    if not (os.environ.get('POSTHOG_API_KEY', '').strip() and app_project()):
        return None
    pid_backup = os.environ.get('POSTHOG_PROJECT_ID', '')
    os.environ['POSTHOG_PROJECT_ID'] = app_project()
    end = today
    start = end - dt.timedelta(days=7)
    pstart = start - dt.timedelta(days=7)
    ppstart = pstart - dt.timedelta(days=7)

    def ts(d):
        return f"toDateTime('{d} 00:00:00', 'Asia/Seoul')"

    try:
        active = lambda a, b: hogql(f"""
            SELECT count(DISTINCT person_id) FROM events
            WHERE {APP_FILTER} AND timestamp >= {ts(a)} AND timestamp < {ts(b)}""")[0][0]
        wau, wau_prev = active(start, end), active(pstart, start)
        # 처음 본 날 기준 새 사용자, 그리고 그 전 주 새 사용자 중 이번 주에도 쓴 비율
        cohort = hogql(f"""
            SELECT
              countIf(first >= {ts(start)}) AS new_now,
              countIf(first >= {ts(pstart)} AND first < {ts(start)}) AS new_prev,
              countIf(first >= {ts(pstart)} AND first < {ts(start)} AND last_seen >= {ts(start)}) AS back,
              countIf(first >= {ts(ppstart)} AND first < {ts(pstart)}) AS new_pp,
              countIf(first >= {ts(ppstart)} AND first < {ts(pstart)} AND back_prev = 1) AS back_pp
            FROM (
              SELECT person_id, min(timestamp) AS first, max(timestamp) AS last_seen,
                     max(timestamp >= {ts(pstart)} AND timestamp < {ts(start)}) AS back_prev
              FROM events WHERE {APP_FILTER} AND timestamp < {ts(end)}
              GROUP BY person_id
            )""")[0]
        new_now, new_prev, back, new_pp, back_pp = cohort
        acts = hogql(f"""
            SELECT event,
                   countIf(timestamp >= {ts(start)}) AS now,
                   countIf(timestamp < {ts(start)}) AS prev,
                   count(DISTINCT if(timestamp >= {ts(start)}, person_id, NULL)) AS people
            FROM events
            WHERE {APP_FILTER} AND timestamp >= {ts(pstart)} AND timestamp < {ts(end)}
              AND event NOT LIKE '$%'
            GROUP BY event ORDER BY now DESC LIMIT 10""")
        screens = hogql(f"""
            SELECT properties.$screen_name AS s, count() AS n FROM events
            WHERE {APP_FILTER} AND event = '$screen' AND timestamp >= {ts(start)} AND timestamp < {ts(end)}
            GROUP BY s ORDER BY n DESC LIMIT 5""")
    except Exception as e:
        os.environ['POSTHOG_PROJECT_ID'] = pid_backup
        return {'title': '앱 리포트', 'color': 0x8A6D3B,
                'description': f'PostHog 숫자를 못 가져왔어요: {e}'[:300]}
    os.environ['POSTHOG_PROJECT_ID'] = pid_backup

    def rate(a, b):
        return f"{a / b * 100:.0f}% ({a}/{b}명)" if b else '해당 사용자 없음'

    users = (f"**주간 사용자** {wau}명{arrow(wau, wau_prev)}\n"
             f"**새 사용자** {new_now}명{arrow(new_now, new_prev)}")
    retention = (f"**지난주 새로 온 사람 중 이번 주에도 쓴 비율** {rate(back, new_prev)}\n"
                 f"(그 전 주 기준: {rate(back_pp, new_pp)})")
    act_lines = [f"`{e}` {n}회{arrow(n, p)} · {ppl}명" for e, n, p, ppl in acts if n or p]
    scr_lines = [f"{s or '(이름 없음)'} · {n}" for s, n in screens]
    fields = [
        {'name': '사용자', 'value': users},
        {'name': '재방문 (1주 리텐션)', 'value': retention},
        {'name': '주요 행동 (전주 대비 · 한 사람 수)', 'value': '\n'.join(act_lines) or '아직 기록 없음'},
        {'name': '많이 연 화면 상위 5', 'value': '\n'.join(scr_lines) or '아직 기록 없음'},
    ]
    for f in fields:
        f['value'] = f['value'][:1020]
    return {'title': f'앱 리포트 ({start.month}/{start.day}~{(end - dt.timedelta(days=1)).month}/{(end - dt.timedelta(days=1)).day})',
            'color': 0x8A6D3B, 'fields': fields,
            'footer': {'text': 'PostHog 기준 · 어제까지 7일 · 재방문은 처음 앱을 연 주의 다음 주에 다시 연 비율'}}


def main():
    if not has_auth():
        print('구글 열쇠 없음: 건너뜀')
        return
    today = dt.datetime.now(KST).date()
    end = today - dt.timedelta(days=3)          # 서치콘솔 숫자는 2~3일 늦게 확정된다
    start = end - dt.timedelta(days=6)
    pend, pstart = start - dt.timedelta(days=1), start - dt.timedelta(days=7)

    tok = token()
    now, prev = totals(query(tok, start, end)), totals(query(tok, pstart, pend))
    q_now = query(tok, start, end, ['query'], 250)
    q_prev = {r['keys'][0] for r in query(tok, pstart, pend, ['query'], 250)}
    pages = query(tok, start, end, ['page'], 100)

    top_q = sorted(q_now, key=lambda r: (-r['clicks'], -r['impressions']))[:10]
    top_p = sorted(pages, key=lambda r: (-r['clicks'], -r['impressions']))[:5]
    new_q = [r for r in sorted(q_now, key=lambda r: -r['impressions']) if r['keys'][0] not in q_prev][:5]
    low_ctr = [r for r in sorted(pages, key=lambda r: -r['impressions'])
               if r['impressions'] >= 50 and r['ctr'] < 0.02][:3]

    seen_paths = {path_of(r['keys'][0]) for r in pages}
    fresh = published_last_week(today - dt.timedelta(days=7))

    def line_q(r):
        return f"`{r['keys'][0]}` · 클릭 {r['clicks']} · 노출 {r['impressions']} · {r['position']:.1f}위"

    def line_p(r):
        return f"{path_of(r['keys'][0])} · 클릭 {r['clicks']} · 노출 {r['impressions']}"

    summary = (
        f"**노출** {now['impressions']}{arrow(now['impressions'], prev['impressions'])}\n"
        f"**클릭** {now['clicks']}{arrow(now['clicks'], prev['clicks'])}\n"
        f"**클릭률** {now['ctr'] * 100:.1f}%{arrow(now['ctr'], prev['ctr'], pct=True)}\n"
        f"**평균 순위** {now['position']:.1f}위{arrow(now['position'], prev['position'], lower_is_better=True, decimals=True)}"
    )
    fields = [{'name': '지난주 숫자 (전주 대비)', 'value': summary}]
    fields.append({'name': '들어온 검색어 상위 10', 'value': '\n'.join(map(line_q, top_q)) or '아직 없음'})
    fields.append({'name': '많이 본 페이지 상위 5', 'value': '\n'.join(map(line_p, top_p)) or '아직 없음'})
    if fresh:
        fields.append({'name': '지난주 발행한 글', 'value': '\n'.join(
            f"{t} · {'검색에 보이기 시작함' if f'/blog/{s}/' in seen_paths else '아직 검색 노출 없음'}" for t, s in fresh)})
    tips = []
    for r in low_ctr:
        tips.append(f"제목·설명 개선 후보: {path_of(r['keys'][0])} (노출 {r['impressions']}, 클릭률 {r['ctr'] * 100:.1f}%)")
    for r in new_q[:3]:
        tips.append(f"새로 보인 검색어: `{r['keys'][0]}` (노출 {r['impressions']}) → 주제 후보")
    vf = visits_field(today)
    if vf:
        fields.append(vf)
    fields.append({'name': '제안', 'value': '\n'.join(tips) or '이번 주는 특별한 신호가 없어요. 숫자가 쌓이면 제안이 늘어나요.'})
    for f in fields:
        f['value'] = f['value'][:1020]

    period = f"{start.month}/{start.day}~{end.month}/{end.day}"
    embeds = [{
        'title': f'namuga.app 검색 리포트 ({period})',
        'url': 'https://search.google.com/search-console?resource_id=sc-domain%3Anamuga.app',
        'color': 0x4B6418,
        'fields': fields,
        'footer': {'text': '서치콘솔 숫자는 2~3일 늦게 확정돼서, 3일 전까지의 7일을 봐요.'},
    }]
    ae = app_embed(today)
    if ae:
        embeds.append(ae)
    send('**주간 리포트** · 검색(구글 서치콘솔) · 사이트 방문 · 앱(PostHog)', embeds)


def list_events():
    """앱이 남기는 이벤트·화면 이름만 로그에 찍는다 (내용·개인정보 없음)."""
    os.environ['POSTHOG_PROJECT_ID'] = app_project()
    print('== 이벤트 (최근 60일, 앱/웹 구분) ==')
    for r in hogql("""
        SELECT event, properties.$lib AS lib, count() AS n, count(DISTINCT person_id) AS people
        FROM events WHERE timestamp > now() - INTERVAL 60 DAY
        GROUP BY event, lib ORDER BY n DESC LIMIT 80"""):
        print(r)
    print('== 화면 이름 ==')
    for r in hogql(f"""
        SELECT properties.$screen_name AS s, count() AS n FROM events
        WHERE event = '$screen' AND timestamp > now() - INTERVAL 60 DAY
        GROUP BY s ORDER BY n DESC LIMIT 60"""):
        print(r)
    print('== 커스텀 이벤트 속성 이름 ==')
    for r in hogql("""
        SELECT event, arrayStringConcat(groupUniqArray(arrayJoin(JSONExtractKeys(properties))), ',') AS keys
        FROM events WHERE timestamp > now() - INTERVAL 60 DAY AND event NOT LIKE '$%'
        GROUP BY event LIMIT 40"""):
        print(r[0], '|', ','.join(k for k in r[1].split(',') if not k.startswith('$'))[:400])


if __name__ == '__main__':
    if os.environ.get('REPORT_MODE') == 'events':
        list_events()
    else:
        main()
