#!/usr/bin/env python3
"""주간 회의: 역할 봇(CPO·CMO·COO)이 이번 주 리포트를 읽고 #전략 쓰레드에서 서로 의견을 나눈다.

흐름  CPO(필 나이트) → CMO(카일리 제너) → COO(젠슨 황) → 회의 정리(대표님께 결정할 것)
      봇이 없는 역할은 빠진다.
원칙  봇은 제안만 한다. 실제 변경은 대표님이 승인한 것만.
      숫자는 리포트에 있는 것만 쓴다(지어내지 않음).
필요  ANTHROPIC_API_KEY, DISCORD_STRATEGY_CHANNEL_ID, 역할 봇 토큰(없는 역할은 빠짐)
"""
import json
import os
import subprocess
import urllib.error
import urllib.request

MODEL = os.environ.get('MEETING_MODEL', 'claude-sonnet-5-5')

COMPANY = """회사: 모멘토하우스 주식회사. 앱 '나무가 나뭇가지에게'(namuga.app).
- 나무(어르신·부모님)가 말로 들려준 이야기를 글로 남기고, 나뭇가지(자녀·다른 세대)가 읽고 꽃·댓글로 마음을 전하는 앱.
- 나뭇가지는 가족이 아니어도 '모든 나무'에게 질문할 수 있고, 운영팀 승인 후 나무들에게 전해진다.
- 홍보 대상은 주로 4050 자녀 세대. 블로그는 주 2편(화 정보성, 금 감동), 네이버 블로그도 운영.
- 팀은 작다. 대표가 개발·마케팅·운영을 같이 한다. 제안은 이번 주에 실제로 할 수 있는 크기로."""

ROLES = {
    'CPO': '너는 이 회사의 CPO(제품 책임자)다. 앱 사용 리포트를 가장 깊게 본다. 가입·사용 흐름, 리텐션, 이탈 화면에서 가장 중요한 문제 하나를 짚고, 원인 가설과 이번 주에 확인할 것을 말한다.',
    'CMO': '너는 이 회사의 CMO(마케팅 책임자)다. 블로그·검색·사이트 방문 리포트를 가장 깊게 보되, 앞사람(CPO) 말과 연결해서 말한다. 어떤 사람이 어디서 들어오고 어디서 끊기는지, 이번 주 블로그·채널에서 할 것 하나를 제안한다.',
    'COO': '너는 이 회사의 COO(운영 책임자)다. 앞사람(CPO·CMO)의 제안을 실제로 이번 주에 돌릴 수 있게 정리한다. 작은 팀의 시간과 비용, 운영 부담(신고·질문 승인 처리, 자동화가 잘 돌았는지)을 보고 우선순위와 순서를 제안하고, 무리한 것은 줄이자고 말한다. 기록이 없는 것은 모른다고 말한다.',
}

STYLE = """말하기 규칙
- 한국어 존댓말, 동료에게 말하듯. 사람은 'CPO님·CMO님·COO님·대표님'으로만 부르고 이름을 지어내지 않는다. 4~6문장. 제목·목록 기호·이모지 없이 문단으로.
- 숫자는 아래 리포트에 있는 것만 쓴다. 없는 숫자는 만들지 말고 '아직 숫자가 없다'고 말한다.
- 사용자가 아직 적어 숫자가 작으면 단정하지 말고 '아직 표본이 작다'는 걸 감안한다.
- 앞사람 말에 동의·반박·보탤 것이 있으면 이름을 부르며 이어 말한다.
- 직접 무엇을 바꿨다고 하지 않는다. 모든 변경은 대표님 승인 뒤."""


def claude(system, user, max_tokens=4000):
    req = urllib.request.Request('https://api.anthropic.com/v1/messages', data=json.dumps({
        'model': MODEL, 'max_tokens': max_tokens, 'system': system,
        'messages': [{'role': 'user', 'content': user}],
    }).encode(), headers={'x-api-key': os.environ['ANTHROPIC_API_KEY'].strip(),
                          'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        print('Claude API 오류:', e.code, e.read().decode(errors='replace')[:400])
        raise
    text = ''.join(b.get('text', '') for b in res.get('content', []) if b.get('type') == 'text').strip()
    print('Claude 응답:', res.get('stop_reason'), [b.get('type') for b in res.get('content', [])],
          res.get('usage', {}).get('output_tokens'))
    return text


def embed_text(e):
    if not e:
        return '(이번 주 없음)'
    out = [e.get('title', '')]
    for f in e.get('fields', []):
        out.append(f"[{f['name']}]\n{f['value']}")
    if e.get('description'):
        out.append(e['description'])
    return '\n'.join(out).replace('**', '')


def tech_log():
    """지난 GitHub Actions 실행 결과 요약 (COO용). gh 가 없으면 빈 값."""
    repo = os.environ.get('GITHUB_REPOSITORY', 'momento25/namuga-website')
    try:
        out = subprocess.run(['gh', 'api', f'repos/{repo}/actions/runs?per_page=60',
                              '--jq', '.workflow_runs[] | [.name, .conclusion, .created_at[:10]] | @tsv'],
                             capture_output=True, text=True, timeout=60).stdout
    except Exception:
        return '(배포·자동화 기록을 못 읽음)'
    stats = {}
    for line in out.splitlines():
        parts = line.split('\t')
        if len(parts) < 3:
            continue
        name, concl = parts[0], parts[1] or '진행 중'
        stats.setdefault(name, {}).setdefault(concl, 0)
        stats[name][concl] += 1
    lines = [f"{n}: " + ', '.join(f'{k} {v}' for k, v in c.items()) for n, c in stats.items()]
    return ('웹사이트 저장소 자동화 최근 실행(최대 60건)\n' + '\n'.join(lines) +
            '\n앱 서버(Supabase)·앱 오류 기록은 아직 연결되지 않음.') if lines else '(기록 없음)'


def run(blog, app, bots, post, make_thread, today, dry=False):
    """bots: {'CPO': token, ...} (없는 역할은 빠짐). post(token, channel, content, embeds)."""
    if not os.environ.get('ANTHROPIC_API_KEY', '').strip():
        print('ANTHROPIC_API_KEY 없음: 회의 건너뜀')
        return
    strategy = os.environ.get('DISCORD_STRATEGY_CHANNEL_ID', '').strip()
    order = [r for r in ('CPO', 'CMO', 'COO') if bots.get(r)]
    if not order or (not strategy and not dry):
        print('회의할 봇이나 #전략 채널이 없음: 건너뜀')
        return
    data = (f"{COMPANY}\n\n=== 이번 주 블로그·검색·방문 리포트 ===\n{embed_text(blog)}"
            f"\n\n=== 이번 주 앱 사용 리포트 ===\n{embed_text(app)}")
    if 'COO' in order:
        data += f"\n\n=== 배포·자동화 기록 ===\n{tech_log()}"

    said = []
    for role in order:
        transcript = '\n\n'.join(f'{r}: {t}' for r, t in said) or '(아직 아무도 말하지 않음, 네가 처음)'
        text = claude(f"{ROLES[role]}\n\n{STYLE}",
                      f"{data}\n\n=== 지금까지 회의 ===\n{transcript}\n\n이제 {role}로서 말해라.")
        said.append((role, text))

    transcript = '\n\n'.join(f'{r}: {t}' for r, t in said)
    summary = claude(
        "너는 회의 서기다. 회의 내용을 대표님이 30초 안에 읽고 결정할 수 있게 정리한다. 한국어 존댓말.\n"
        "형식: 첫 줄 '이번 주 핵심' 한 문장. 그다음 '대표님이 결정할 것' 1~3개를 번호로, "
        "각각 '무엇을 / 누가 / 언제까지' 한 줄과 찬성하면 기대하는 효과 한 줄. "
        "마지막 줄은 '답장으로 번호와 진행/보류를 적어 주세요.' 회의에 없던 내용은 넣지 않는다.",
        f"{data}\n\n=== 회의 ===\n{transcript}")

    if dry:
        for r, t in said:
            print(f'--- {r} ---\n{t}\n')
        print(f'--- 정리 ---\n{summary}')
        return
    host = bots[order[0]]
    thread = make_thread(host, strategy, f'주간 회의 {today.month}/{today.day}')
    for role, text in said:
        post(bots[role], thread, f'**{role}**\n{text}'[:1990], [])
    post(host, thread, f'**회의 정리 · 대표님이 결정할 것**\n{summary}'[:1990], [])
