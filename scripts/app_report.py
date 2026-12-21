#!/usr/bin/env python3
"""앱 주간 사용 리포트 (PostHog). weekly_reports.py 가 불러 쓴다.

보는 것
  사용자   어제 DAU, 7일 평균 DAU, WAU, 고착도(DAU/WAU), 설치, 가입
  리텐션   D1(처음 쓴 다음 날 다시 옴), 1주(지난주 처음 온 사람이 이번 주에도 옴)
  흐름     최근 28일 처음 온 사람 기준: 설치 → 역할 선택 → 가입 → 녹음 시작 → 이야기 저장
  이탈     세션이 끝난 마지막 화면 상위, 나무 온보딩 1→2→3 단계별 사람 수
  행동     주요 이벤트 횟수와 한 사람 수 (전주 대비)
각 덩어리는 따로 계산해서, 하나가 실패해도 나머지는 보낸다.
"""
import datetime as dt
import os

from seo_report import arrow, hogql

APP = "properties.$lib IN ('posthog-react-native', 'posthog-ios', 'posthog-android')"
KST_DAY = "toDate(toTimeZone(timestamp, 'Asia/Seoul'))"

LABELS = {
    'role_selected': '역할 선택', 'signup_completed': '가입 완료', 'recording_started': '녹음 시작',
    'story_saved': '이야기 저장', 'flower_sent': '꽃 보내기', 'comment_sent': '댓글',
    'preview_story_opened': '체험 이야기 열기', 'preview_locked_shown': '체험 잠김 안내',
    'follow_tree': '나무 팔로우', 'invite_link_created': '초대 링크 만들기', 'invite_accepted': '초대 수락',
    'notification_opened': '알림 눌러 열기', 'report_submitted': '신고',
}
SCREENS = {
    '/': '첫 화면', '/auth': '로그인·가입', '/recording': '녹음', '/review': '글 확인',
    '/stories': '나무 이야기 목록', '/detail': '이야기 상세', '/profile': '나무 프로필', '/settings': '나무 설정',
    '/question': '나무 질문', '/audience': '공개 범위', '/reactions': '마음(반응)', '/family': '가족',
    '/family-invite': '가족 초대', '/information': '안내', '/account': '계정', '/scope': '범위',
    '/branch': '나뭇가지 홈', '/branch/question': '나뭇가지 질문', '/branch/account': '나뭇가지 계정',
    '/branch/story': '나뭇가지 이야기', '/branch/tree': '나뭇가지 나무 보기', '/branch/settings': '나뭇가지 설정',
    '/branch/invite-relation': '초대 관계 선택', '/branch/open-question': '모든 나무 질문',
    '/onboarding/branch': '나뭇가지 온보딩', '/onboarding/tree/1': '나무 온보딩 1',
    '/onboarding/tree/2': '나무 온보딩 2', '/onboarding/tree/3': '나무 온보딩 3',
}
FUNNEL = [('Application Installed', '설치'), ('role_selected', '역할 선택'), ('signup_completed', '가입'),
          ('recording_started', '녹음 시작'), ('story_saved', '이야기 저장')]


def ts(d):
    return f"toDateTime('{d} 00:00:00', 'Asia/Seoul')"


def screen(s):
    return SCREENS.get(s, s or '(이름 없음)')


def pct(a, b):
    return f"{a / b * 100:.0f}% ({a}/{b}명)" if b else '대상 없음'


def section(name, fn):
    try:
        value = fn()
    except Exception as e:  # 한 덩어리가 실패해도 나머지는 보낸다
        print(f'[{name}] 실패:', e)
        value = f'숫자를 못 가져왔어요 ({type(e).__name__})'
    return {'name': name, 'value': (value or '아직 기록 없음')[:1020]}


def build(today):
    """앱 리포트 embed. PostHog 키가 없으면 None."""
    if not (os.environ.get('POSTHOG_API_KEY', '').strip() and os.environ.get('POSTHOG_PROJECT_ID', '').strip()):
        print('PostHog 열쇠 없음: 앱 리포트 건너뜀')
        return None
    end = today                         # 어제까지
    start = end - dt.timedelta(days=7)
    pstart = start - dt.timedelta(days=7)
    yday = end - dt.timedelta(days=1)

    def users():
        r = hogql(f"""
            SELECT
              count(DISTINCT if(timestamp >= {ts(yday)}, person_id, NULL)) AS dau_y,
              count(DISTINCT if(timestamp >= {ts(start)}, person_id, NULL)) AS wau,
              count(DISTINCT if(timestamp < {ts(start)}, person_id, NULL)) AS wau_p,
              countIf(event = 'Application Installed' AND timestamp >= {ts(start)}) AS inst,
              countIf(event = 'Application Installed' AND timestamp < {ts(start)}) AS inst_p,
              countIf(event = 'signup_completed' AND timestamp >= {ts(start)}) AS sign,
              countIf(event = 'signup_completed' AND timestamp < {ts(start)}) AS sign_p
            FROM events WHERE {APP} AND timestamp >= {ts(pstart)} AND timestamp < {ts(end)}""")[0]
        dau_y, wau, wau_p, inst, inst_p, sign, sign_p = r
        daily = hogql(f"""
            SELECT {KST_DAY} AS d, count(DISTINCT person_id) FROM events
            WHERE {APP} AND timestamp >= {ts(pstart)} AND timestamp < {ts(end)}
            GROUP BY d""")
        now_days = [n for d, n in daily if str(d) >= str(start)]
        prev_days = [n for d, n in daily if str(d) < str(start)]
        avg = sum(now_days) / 7
        avg_p = sum(prev_days) / 7
        stick = f"{avg / wau * 100:.0f}%" if wau else '-'
        return (f"**어제 DAU** {dau_y}명 · **7일 평균 DAU** {avg:.1f}명{arrow(round(avg, 1), round(avg_p, 1), decimals=True)}\n"
                f"**주간 사용자(WAU)** {wau}명{arrow(wau, wau_p)} · 고착도(DAU/WAU) {stick}\n"
                f"**설치** {inst}{arrow(inst, inst_p)} · **새 가입** {sign}명{arrow(sign, sign_p)}")

    def retention():
        r = hogql(f"""
            SELECT
              countIf(fd >= toDate('{start}') AND fd < toDate('{yday}')) AS c1,
              countIf(fd >= toDate('{start}') AND fd < toDate('{yday}') AND has(days, addDays(fd, 1))) AS r1,
              countIf(fd >= toDate('{pstart}') AND fd < toDate('{start}')) AS cw,
              countIf(fd >= toDate('{pstart}') AND fd < toDate('{start}') AND last >= toDate('{start}')) AS rw
            FROM (
              SELECT person_id, min(d) AS fd, max(d) AS last, groupUniqArray(d) AS days
              FROM (SELECT person_id, {KST_DAY} AS d FROM events WHERE {APP} AND timestamp < {ts(end)})
              GROUP BY person_id
            )""")[0]
        c1, r1, cw, rw = r
        return (f"**D1** (처음 쓴 다음 날 다시 옴) {pct(r1, c1)}\n"
                f"**1주** (지난주 처음 온 사람 중 이번 주에도 씀) {pct(rw, cw)}")

    def funnel():
        f28 = end - dt.timedelta(days=28)
        cols = ',\n'.join(f"countIf(has(evs, '{e}')) AS s{i}" for i, (e, _) in enumerate(FUNNEL))
        r = hogql(f"""
            SELECT count() AS people, {cols}
            FROM (
              SELECT person_id, min(timestamp) AS first, groupUniqArray(event) AS evs
              FROM events WHERE {APP} AND timestamp < {ts(end)}
              GROUP BY person_id
            ) WHERE first >= {ts(f28)}""")[0]
        people, steps = r[0], r[1:]
        base = people  # 설치 기록은 SDK 이전 설치자가 빠져 있어서, 처음 온 사람 수를 기준으로
        lines = [f"최근 28일 처음 앱을 연 {people}명 기준"]
        prev = None
        for (e, label), n in zip(FUNNEL, steps):
            drop = f" · 앞 단계에서 {prev - n}명 빠짐" if prev is not None and prev > n else ''
            lines.append(f"{label} {n}명 ({n / base * 100:.0f}%){drop}" if base else f"{label} {n}명")
            prev = n
        return '\n'.join(lines)

    def exits():
        rows = hogql(f"""
            SELECT last_screen, count() AS n FROM (
              SELECT coalesce(properties.$session_id, concat(toString(person_id), toString({KST_DAY}))) AS sid,
                     argMax(properties.$screen_name, timestamp) AS last_screen
              FROM events
              WHERE {APP} AND event = '$screen' AND timestamp >= {ts(start)} AND timestamp < {ts(end)}
              GROUP BY sid
            ) GROUP BY last_screen ORDER BY n DESC LIMIT 6""")
        total = sum(n for _, n in rows) or 1
        onb = hogql(f"""
            SELECT properties.$screen_name AS s, count(DISTINCT person_id) FROM events
            WHERE {APP} AND event = '$screen' AND timestamp >= {ts(start - dt.timedelta(days=21))} AND timestamp < {ts(end)}
              AND properties.$screen_name IN ('/onboarding/tree/1', '/onboarding/tree/2', '/onboarding/tree/3', '/onboarding/branch', '/auth')
            GROUP BY s""")
        o = dict(onb)
        lines = ['**앱을 닫기 전 마지막 화면** (세션 기준)']
        lines += [f"{screen(s)} · {n}회 ({n / total * 100:.0f}%)" for s, n in rows]
        lines.append(f"**나무 온보딩 (28일)** 1단계 {o.get('/onboarding/tree/1', 0)}명 → 2단계 "
                     f"{o.get('/onboarding/tree/2', 0)}명 → 3단계 {o.get('/onboarding/tree/3', 0)}명")
        lines.append(f"나뭇가지 온보딩 {o.get('/onboarding/branch', 0)}명 · 로그인·가입 화면 {o.get('/auth', 0)}명")
        return '\n'.join(lines)

    def actions():
        rows = hogql(f"""
            SELECT event,
                   countIf(timestamp >= {ts(start)}) AS n,
                   countIf(timestamp < {ts(start)}) AS p,
                   count(DISTINCT if(timestamp >= {ts(start)}, person_id, NULL)) AS ppl
            FROM events
            WHERE {APP} AND timestamp >= {ts(pstart)} AND timestamp < {ts(end)}
              AND event NOT LIKE '$%' AND event NOT LIKE 'Application %'
            GROUP BY event ORDER BY n DESC LIMIT 12""")
        return '\n'.join(f"{LABELS.get(e, e)} {n}회{arrow(n, p)} · {ppl}명" for e, n, p, ppl in rows if n or p)

    fields = [
        section('사용자', users),
        section('리텐션', retention),
        section('가입·사용 흐름 (어디서 빠지나)', funnel),
        section('어디서 나가나', exits),
        section('주요 행동 (전주 대비 · 한 사람 수)', actions),
    ]
    return {
        'title': f'앱 사용 리포트 ({start.month}/{start.day}~{yday.month}/{yday.day})',
        'url': 'https://us.posthog.com',
        'color': 0x8A6D3B,
        'fields': fields,
        'footer': {'text': 'PostHog 기준 · 어제까지 7일, 괄호는 전주 대비 · 탈퇴 수는 아직 집계하지 않아요'},
    }


def list_events():
    """앱이 남기는 이벤트·화면 이름만 로그에 찍는다 (내용·개인정보 없음)."""
    for r in hogql("""
        SELECT event, properties.$lib AS lib, count() AS n, count(DISTINCT person_id) AS people
        FROM events WHERE timestamp > now() - INTERVAL 60 DAY
        GROUP BY event, lib ORDER BY n DESC LIMIT 80"""):
        print(r)
