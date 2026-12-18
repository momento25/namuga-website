// Vercel 함수: POST /api/discord
// 디스코드 블로그 봇의 버튼 처리. #블로그 채널의 [발행] 버튼을 누르면 해당 PR을 Merge한다.
//
// 필요한 환경 변수 (Vercel → Settings → Environment Variables)
//   DISCORD_PUBLIC_KEY        디스코드 앱의 Public Key (서명 확인용)
//   BLOG_GITHUB_TOKEN         GitHub 토큰 (namuga-website 저장소의 Pull requests·Contents 쓰기 권한)
//   ALLOWED_DISCORD_USER_IDS  발행 버튼을 누를 수 있는 디스코드 사용자 ID (쉼표로 여러 명)

import crypto from 'node:crypto';
import { waitUntil } from '@vercel/functions';

const REPO = 'momento25/namuga-website';
const SITE = 'https://namuga.app';
const DISCORD = 'https://discord.com/api/v10';
const ED25519_SPKI_PREFIX = Buffer.from('302a300506032b6570032100', 'hex');

function verify(raw, signature, timestamp) {
  try {
    const key = crypto.createPublicKey({
      key: Buffer.concat([ED25519_SPKI_PREFIX, Buffer.from((process.env.DISCORD_PUBLIC_KEY || '').trim(), 'hex')]),
      format: 'der',
      type: 'spki',
    });
    return crypto.verify(null, Buffer.from(timestamp + raw), key, Buffer.from(signature, 'hex'));
  } catch {
    return false;
  }
}

const json = (obj) => new Response(JSON.stringify(obj), { headers: { 'content-type': 'application/json' } });
const privateReply = (content) => json({ type: 4, data: { content, flags: 64 } });

async function gh(path, opts = {}) {
  const res = await fetch(`https://api.github.com${path}`, {
    ...opts,
    headers: {
      Authorization: `Bearer ${(process.env.BLOG_GITHUB_TOKEN || '').trim()}`,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'Content-Type': 'application/json',
    },
  });
  const text = await res.text();
  let body;
  try { body = JSON.parse(text); } catch { body = text; }
  return { ok: res.ok, status: res.status, body };
}

// 원래 메시지의 링크 버튼(미리보기, PR)은 남기고 [발행] 버튼만 바꾼다
function buttonsWith(message, label, style = 2) {
  const links = (message?.components?.[0]?.components || []).filter((c) => c.style === 5);
  return [{ type: 1, components: [{ type: 2, style, label, custom_id: 'done', disabled: true }, ...links] }];
}

async function editOriginal(i, payload) {
  await fetch(`${DISCORD}/webhooks/${i.application_id}/${i.token}/messages/@original`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

async function followUp(i, content) {
  await fetch(`${DISCORD}/webhooks/${i.application_id}/${i.token}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ content: content.slice(0, 1990) }),
  });
}

function naverSummary(body = '') {
  const m = /### 네이버 블로그 요약본\s*\n([\s\S]*?)(?:\n---|\n### |$)/.exec(body);
  return m ? m[1].trim() : '';
}

async function publish(i, number) {
  try {
    const pr = await gh(`/repos/${REPO}/pulls/${number}`);
    if (!pr.ok) throw new Error(`PR #${number}을 찾지 못했어요 (${pr.status})`);
    // 이 PR에서 새로 추가된 글이 하나면 그 글 주소, 아니면 블로그 목록 주소
    const files = await gh(`/repos/${REPO}/pulls/${number}/files?per_page=100`);
    const added = (files.ok ? files.body : []).filter((f) => f.status === 'added' && /^content\/blog\/[^/]+\.md$/.test(f.filename));
    const url = added.length === 1 ? `${SITE}/blog/${added[0].filename.slice(13, -3)}/` : `${SITE}/blog/`;

    if (pr.body.merged) {
      await editOriginal(i, { components: buttonsWith(i.message, '이미 발행됨 ✓', 3) });
      await followUp(i, `이미 발행된 글이에요 → ${url}`);
      return;
    }
    if (pr.body.state !== 'open') throw new Error('닫힌 PR이라 발행할 수 없어요');

    // 지금 브랜치의 마지막 커밋까지 정확히 Merge (중간에 빠지는 커밋이 없게)
    const sha = pr.body.head.sha;
    const merged = await gh(`/repos/${REPO}/pulls/${number}/merge`, {
      method: 'PUT',
      body: JSON.stringify({ merge_method: 'merge', sha }),
    });
    if (!merged.ok) throw new Error(`Merge 실패: ${merged.body?.message || merged.status}`);

    // 브랜치의 마지막 커밋이 main에 들어갔는지 확인
    const cmp = await gh(`/repos/${REPO}/compare/main...${sha}`);
    const included = cmp.ok && (cmp.body.status === 'identical' || cmp.body.status === 'behind');

    await editOriginal(i, { components: buttonsWith(i.message, '발행 완료 ✓', 3) });
    const summary = naverSummary(pr.body.body);
    let msg = `**발행했어요** → ${url}\n사이트 반영까지 1~2분 걸려요.`;
    if (!included) msg += `\n⚠️ 마지막 수정이 main에 다 들어가지 않았을 수 있어요. Claude에게 확인을 부탁해 주세요.`;
    if (summary) msg += `\n\n**네이버 블로그 요약본** (길게 눌러 복사)\n${summary}`;
    await followUp(i, msg);
  } catch (e) {
    await editOriginal(i, { components: buttonsWith(i.message, '발행 실패') }).catch(() => {});
    await followUp(i, `발행하지 못했어요: ${e.message}\nPR 링크에서 직접 Merge하거나 Claude에게 알려 주세요.`).catch(() => {});
  }
}

export async function POST(request) {
  const raw = await request.text();
  const sig = request.headers.get('x-signature-ed25519');
  const ts = request.headers.get('x-signature-timestamp');
  if (!sig || !ts || !verify(raw, sig, ts)) return new Response('invalid request signature', { status: 401 });

  const i = JSON.parse(raw);
  if (i.type === 1) return json({ type: 1 }); // 디스코드 연결 확인

  if (i.type === 3) {
    const id = i.data?.custom_id || '';
    if (id.startsWith('publish:')) {
      const user = i.member?.user?.id || i.user?.id;
      const allowed = (process.env.ALLOWED_DISCORD_USER_IDS || '').split(',').map((s) => s.trim()).filter(Boolean);
      if (!allowed.includes(user)) return privateReply('발행 버튼은 정해진 사람만 누를 수 있어요.');
      waitUntil(publish(i, id.split(':')[1]));
      return json({ type: 6 }); // 버튼을 누른 즉시 응답, 처리는 뒤에서
    }
  }
  return privateReply('알 수 없는 요청이에요.');
}
