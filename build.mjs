// namuga.app static site + blog builder
// Reads: source .html files, _partials/, content/blog/*.md
// Writes: dist/

import { promises as fs } from 'node:fs';
import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import matter from 'gray-matter';
import { marked } from 'marked';
import { site } from './site.config.js';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const DIST = path.join(ROOT, 'dist');
const PARTIAL_DIR = path.join(ROOT, '_partials');
const BLOG_SRC = path.join(ROOT, 'content', 'blog');
const IMAGES_DIR = path.join(ROOT, 'images');

// -----------------------------------------------------------------
// FS helpers
// -----------------------------------------------------------------

async function rimraf(target) {
  await fs.rm(target, { recursive: true, force: true });
}

async function ensureDir(dir) {
  await fs.mkdir(dir, { recursive: true });
}

async function copyTree(src, dest) {
  if (!existsSync(src)) return;
  const stat = await fs.stat(src);
  if (stat.isFile()) {
    await ensureDir(path.dirname(dest));
    await fs.copyFile(src, dest);
    return;
  }
  await ensureDir(dest);
  for (const entry of await fs.readdir(src)) {
    await copyTree(path.join(src, entry), path.join(dest, entry));
  }
}

async function walkFiles(dir, filter = () => true, out = []) {
  if (!existsSync(dir)) return out;
  for (const entry of await fs.readdir(dir, { withFileTypes: true })) {
    if (entry.name.startsWith('.') || entry.name === 'node_modules' || entry.name === 'dist') continue;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) await walkFiles(full, filter, out);
    else if (filter(full)) out.push(full);
  }
  return out;
}

// -----------------------------------------------------------------
// Template engine (tiny)
// -----------------------------------------------------------------

const partialCache = new Map();
async function loadPartial(name) {
  if (partialCache.has(name)) return partialCache.get(name);
  const raw = await fs.readFile(path.join(PARTIAL_DIR, `${name}.html`), 'utf8');
  partialCache.set(name, raw);
  return raw;
}

function relRoot(_destRel) {
  // Absolute paths from domain root — works regardless of page depth.
  return '/';
}

// PostHog 스니펫은 posthog:start ~ posthog:end 마커 사이에 위치.
// 키가 없으면 블록 자체를 제거(로컬 개발 안전). 있으면 {{POSTHOG_KEY}} 치환.
const POSTHOG_BLOCK_RE = /[ \t]*<!--\s*posthog:start\s*-->[\s\S]*?<!--\s*posthog:end\s*-->\s*/g;

function applyPosthog(html) {
  const key = process.env.POSTHOG_KEY;
  if (!key) return html.replace(POSTHOG_BLOCK_RE, '');
  return html.replaceAll('{{POSTHOG_KEY}}', key);
}

function applyVars(html, root) {
  return applyPosthog(html)
    .replaceAll('{{ROOT}}', root)
    .replaceAll('{{SITE_EMAIL}}', site.email)
    .replaceAll('{{APP_STORE_URL}}', site.appStoreUrl)
    .replaceAll('{{PLAY_STORE_URL}}', site.playStoreUrl)
    .replaceAll('{{SITE_URL}}', site.url)
    .replaceAll('{{SITE_NAME}}', site.name);
}

const INCLUDE_RE = /<!--\s*@include:([a-z0-9-]+)\s*-->/g;
const IMAGE_RE = /<!--\s*@image:([^,\s]+)(?:,alt=([^->]+?))?\s*-->/g;

async function expandIncludes(html, depth = 0) {
  if (depth > 5) return html;
  const matches = [...html.matchAll(INCLUDE_RE)];
  for (const m of matches) {
    const partial = await loadPartial(m[1]);
    html = html.replace(m[0], partial);
  }
  // search()는 lastIndex를 건드리지 않아, 파티셜 안의 파티셜도 펼쳐진다
  if (html.search(INCLUDE_RE) !== -1) return await expandIncludes(html, depth + 1);
  return html;
}

function expandImages(html, opts = {}) {
  return html.replaceAll(IMAGE_RE, (_full, filename, alt = '') => {
    const src = `${opts.root}images/${filename}`;
    const localPath = path.join(IMAGES_DIR, filename);
    const altText = (alt || '').trim() || '';
    if (existsSync(localPath)) {
      return `<img src="${src}" alt="${escapeHtml(altText)}" loading="lazy">`;
    }
    // Placeholder
    return `<div class="image-placeholder" role="img" aria-label="${escapeHtml(altText || '이미지 예정')}"><span aria-hidden="true">🌳</span></div>`;
  });
}

function escapeHtml(s) {
  return String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

// -----------------------------------------------------------------
// Build source HTML files
// -----------------------------------------------------------------

async function buildSourceHtml() {
  // Root html files (excluding _partials and dist)
  const files = await walkFiles(ROOT, (p) => {
    if (!p.endsWith('.html')) return false;
    if (p.startsWith(PARTIAL_DIR)) return false;
    if (p.startsWith(DIST)) return false;
    if (p.includes(`${path.sep}content${path.sep}`)) return false;
    return true;
  });

  for (const src of files) {
    const rel = path.relative(ROOT, src);
    const dest = path.join(DIST, rel);
    let html = await fs.readFile(src, 'utf8');
    const root = relRoot(rel);
    html = await expandIncludes(html);
    html = applyVars(html, root);
    html = expandImages(html, { root });
    await ensureDir(path.dirname(dest));
    await fs.writeFile(dest, html);
  }
}

// -----------------------------------------------------------------
// Blog
// -----------------------------------------------------------------


async function loadPosts() {
  if (!existsSync(BLOG_SRC)) return [];
  const files = (await fs.readdir(BLOG_SRC)).filter((f) => f.endsWith('.md'));
  const posts = [];
  for (const f of files) {
    const raw = await fs.readFile(path.join(BLOG_SRC, f), 'utf8');
    const { data, content } = matter(raw);
    const slug = data.slug || f.replace(/\.md$/, '');
    posts.push({
      slug,
      title: data.title || slug,
      description: data.description || '',
      date: data.date || '',
      category: data.category || 'essay',
      branch: data.branch || '',
      keywords: data.keywords || [],
      thumbnail: data.thumbnail || null,
      ogImage: data.og_image || null,
      image: data.image || null,
      imageAlt: data.image_alt || '',
      content,
    });
  }
  posts.sort((a, b) => (a.date < b.date ? 1 : -1));
  return posts;
}

function readMinutes(md) {
  const clean = md.replace(/[#>*_`\-]/g, '');
  return Math.max(1, Math.ceil(clean.length / 500));
}

function formatDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return `${d.getFullYear()}년 ${d.getMonth() + 1}월 ${d.getDate()}일`;
}

async function renderPage({ dest, title, description, bodyHtml, extraHead = '', canonical, ogType = 'website', ogImage = null }) {
  const root = relRoot(dest);
  const template = `<!DOCTYPE html>
<html lang="ko">
<head>
  <!-- @include:head -->
  <title>${escapeHtml(title)}</title>
  <meta name="description" content="${escapeHtml(description)}">
  <meta property="og:type" content="${escapeHtml(ogType)}">
  <meta property="og:site_name" content="${escapeHtml(site.name)}">
  <meta property="og:title" content="${escapeHtml(title)}">
  <meta property="og:description" content="${escapeHtml(description)}">
  ${canonical ? `<link rel="canonical" href="${canonical}">` : ''}
  ${extraHead}
</head>
<body>

<!-- @include:header -->

${bodyHtml}

<!-- @include:footer -->

</body>
</html>
`;
  let html = await expandIncludes(template);
  html = applyVars(html, root);
  html = expandImages(html, { root });
  // 글마다 공유 이미지가 있으면 공통 og.jpg 대신 쓴다
  if (ogImage && existsSync(path.join(IMAGES_DIR, ogImage))) {
    html = html.replaceAll(`${site.url}/images/og.jpg`, `${site.url}/images/${ogImage}`);
    html = html.replace(/(<meta property="og:image:alt" content=")[^"]*(")/, `$1${escapeHtml(title)}$2`);
  }
  const outPath = path.join(DIST, dest);
  await ensureDir(path.dirname(outPath));
  await fs.writeFile(outPath, html);
}

// PNG·WebP 머리에서 가로·세로를 읽는다 (새 의존성 없이). 모르면 null
function readImageSize(file) {
  try {
    const b = readFileSync(file);
    if (b.toString('ascii', 1, 4) === 'PNG') return [b.readUInt32BE(16), b.readUInt32BE(20)];
    if (b.toString('ascii', 0, 4) === 'RIFF' && b.toString('ascii', 8, 12) === 'WEBP') {
      const kind = b.toString('ascii', 12, 16);
      if (kind === 'VP8X') return [1 + b.readUIntLE(24, 3), 1 + b.readUIntLE(27, 3)];
      if (kind === 'VP8 ') return [b.readUInt16LE(26) & 0x3fff, b.readUInt16LE(28) & 0x3fff];
      if (kind === 'VP8L') { const n = b.readUInt32LE(21); return [(n & 0x3fff) + 1, ((n >> 14) & 0x3fff) + 1]; }
    }
  } catch {}
  return null;
}

function postThumbHtml(post) {
  const file = post.thumbnail && path.join(IMAGES_DIR, post.thumbnail);
  if (file && existsSync(file)) {
    const size = readImageSize(file);
    const wh = size ? ` width="${size[0]}" height="${size[1]}"` : '';
    return `<img src="{{ROOT}}images/${post.thumbnail}" alt="${escapeHtml(post.title)}"${wh} loading="lazy">`;
  }
  return `<div class="image-placeholder" role="img" aria-label="${escapeHtml(post.title)}"><span aria-hidden="true">🌿</span></div>`;
}

// 본문 대표 이미지 (AI 생성). 파일이 아직 없으면 넣지 않는다
function postHeroHtml(post) {
  const file = post.image && path.join(IMAGES_DIR, post.image);
  if (!file || !existsSync(file)) return '';
  const size = readImageSize(file);
  const wh = size ? ` width="${size[0]}" height="${size[1]}"` : '';
  // 휴대폰용 작은 이미지(-800)가 있으면 화면 폭에 맞춰 고르게 한다
  const small = post.image.replace(/\.webp$/, '-800.webp');
  const srcset = existsSync(path.join(IMAGES_DIR, small)) && size
    ? ` srcset="{{ROOT}}images/${small} 800w, {{ROOT}}images/${post.image} ${size[0]}w" sizes="(max-width: 760px) 100vw, 720px"`
    : '';
  return `<figure class="article-hero"><img src="{{ROOT}}images/${post.image}"${srcset} alt="${escapeHtml(post.imageAlt || post.title)}"${wh} fetchpriority="high"><figcaption>AI로 만든 이미지</figcaption></figure>`;
}


function postCardHtml(p) {
  return `
    <article class="post-card">
      <a class="post-card-thumb" href="{{ROOT}}blog/${escapeHtml(p.slug)}/" aria-hidden="true" tabindex="-1">
        ${postThumbHtml(p)}
      </a>
      <div class="post-card-body">
        <div class="post-card-meta">
          <span class="post-date">${escapeHtml(formatDate(p.date))}</span>
        </div>
        <h2><a href="{{ROOT}}blog/${escapeHtml(p.slug)}/">${escapeHtml(p.title)}</a></h2>
        <p>${escapeHtml(p.description)}</p>
        <a class="post-read" href="{{ROOT}}blog/${escapeHtml(p.slug)}/">이야기 읽기 <span class="arrow" aria-hidden="true">→</span></a>
      </div>
    </article>`;
}


async function buildBlogIndex(posts) {
  const cards = posts.map(postCardHtml).join('\n');

  const body = `
<main class="page-blog">
  <section class="blog-hero">
    <div class="container">
      <span class="section-label">블로그</span>
      <h1>듣고 싶은 이야기가 있다면</h1>
      <p class="section-lead">부모님께, 할머니 할아버지께, 혹은 처음 만난 어르신께. 이야기를 묻고 듣는 법에 대한 글을 모았습니다.</p>
    </div>
  </section>
  <section>
    <div class="container">
      <div class="blog-grid">
        ${cards || '<p style="grid-column: 1/-1; text-align:center; color: var(--color-text-muted); padding: 40px 0;">아직 게시된 글이 없습니다.</p>'}
      </div>
    </div>
  </section>
</main>
`;

  await renderPage({
    dest: 'blog/index.html',
    title: '블로그 — 나무가 나뭇가지에게',
    description: '부모님께, 할머니 할아버지께, 혹은 처음 만난 어르신께. 이야기를 묻고 듣는 법에 대한 글을 모았습니다.',
    canonical: `${site.url}/blog/`,
    bodyHtml: body,
  });
}


// 같은 갈래 글 먼저, 모자라면 최신 글로 채워 3편
function relatedPosts(post, posts) {
  const others = posts.filter((p) => p.slug !== post.slug);
  const same = others.filter((p) => post.branch && p.branch === post.branch);
  const rest = others.filter((p) => !same.includes(p));
  return [...same, ...rest].slice(0, 3);
}

function relatedHtml(post, posts) {
  const list = relatedPosts(post, posts);
  if (!list.length) return '';
  return `
      <section class="related" aria-labelledby="related-title">
        <h2 id="related-title">같이 읽으면 좋은 글</h2>
        <ul>
          ${list
            .map(
              (p) => `<li><a href="{{ROOT}}blog/${escapeHtml(p.slug)}/"><span class="related-title">${escapeHtml(p.title)}</span></a></li>`,
            )
            .join('\n          ')}
        </ul>
      </section>`;
}

async function buildBlogPost(post, posts = []) {
  const html = marked.parse(post.content);
  // 본문 → 앱 받기 → 참고 자료 → 같이 읽으면 좋은 글 순서로 놓기 위해 참고 자료를 떼어 낸다
  const refAt = html.search(/<h[23][^>]*>\s*참고 자료/);
  let mainHtml = refAt >= 0 ? html.slice(0, refAt) : html;
  // 글 끝 "--- + 앱 소개 문단"이 있으면 그 문단과 앱 받기 버튼을 한 상자로 합친다
  const noteRe = /<hr>\s*<p>([\s\S]*?)<\/p>\s*$/;
  const note = noteRe.exec(mainHtml);
  let appNoteHtml = '';
  if (note) {
    mainHtml = mainHtml.replace(noteRe, '');
    const text = note[1].replace(/(?:&#39;|&quot;|['‘’"“”])?나무가 나뭇가지에게(?:&#39;|&quot;|['‘’"“”])?/, '<mark class="app-name">나무가 나뭇가지에게</mark>');
    appNoteHtml = `
      <aside class="app-note">
        <h2>앱을 받고, 듣고 싶은 분을 초대하세요</h2>
        <p>${text}</p>
        <!-- @include:download-buttons -->
      </aside>`;
  }
  const refsHtml = refAt >= 0 ? html.slice(refAt) : '';
  const minutes = readMinutes(post.content);

  const jsonLd = {
    '@context': 'https://schema.org',
    '@type': 'Article',
    headline: post.title,
    description: post.description,
    datePublished: post.date,
    author: { '@type': 'Organization', name: site.name },
    publisher: { '@type': 'Organization', name: site.name },
    mainEntityOfPage: `${site.url}/blog/${post.slug}/`,
    keywords: (post.keywords || []).join(', '),
    ...(post.ogImage ? { image: `${site.url}/images/${post.ogImage}` } : {}),
  };
  const crumbs = {
    '@context': 'https://schema.org',
    '@type': 'BreadcrumbList',
    itemListElement: [
      { '@type': 'ListItem', position: 1, name: '블로그', item: `${site.url}/blog/` },
      { '@type': 'ListItem', position: 2, name: post.title, item: `${site.url}/blog/${post.slug}/` },
    ],
  };

  const body = `
<main class="page-blog">
  <article class="article">
    <div class="container-narrow">
      <a class="article-back" href="{{ROOT}}blog/">← 블로그로 돌아가기</a>
      <div class="article-meta">
        <span>${escapeHtml(formatDate(post.date))}</span>
        <span aria-hidden="true">·</span>
        <span>${minutes}분 읽기</span>
      </div>
      <h1>${escapeHtml(post.title)}</h1>
      ${postHeroHtml(post)}
      <div class="article-body">
        ${mainHtml}
      </div>
      ${appNoteHtml || `<div class="article-cta">
        <!-- @include:cta-download -->
      </div>`}
      ${refsHtml ? `<div class="article-body article-refs">${refsHtml}</div>` : ''}
      ${relatedHtml(post, posts)}
    </div>
  </article>
</main>
`;

  const extraHead = `
  <meta property="article:published_time" content="${escapeHtml(post.date)}">
  ${(post.keywords || []).map((k) => `<meta property="article:tag" content="${escapeHtml(k)}">`).join('\n')}
  <script type="application/ld+json">${JSON.stringify(jsonLd)}</script>
  <script type="application/ld+json">${JSON.stringify(crumbs)}</script>
  `;

  await renderPage({
    dest: `blog/${post.slug}/index.html`,
    title: `${post.title} — 나무가 나뭇가지에게`,
    description: post.description,
    canonical: `${site.url}/blog/${post.slug}/`,
    ogType: 'article',
    ogImage: post.ogImage,
    bodyHtml: body,
    extraHead,
  });
}

// -----------------------------------------------------------------
// SEO artifacts
// -----------------------------------------------------------------

async function writeSitemap(posts) {
  const urls = [
    { loc: `${site.url}/`, priority: '1.0' },
    { loc: `${site.url}/blog/`, priority: '0.8' },
    { loc: `${site.url}/support/`, priority: '0.6' },
    { loc: `${site.url}/delete-account/`, priority: '0.4' },
    { loc: `${site.url}/privacy/`, priority: '0.4' },
    { loc: `${site.url}/terms/`, priority: '0.4' },
    ...posts.map((p) => ({
      loc: `${site.url}/blog/${p.slug}/`,
      lastmod: typeof p.date === 'string' ? p.date : p.date.toISOString().slice(0, 10),
      priority: '0.7',
    })),
  ];
  const body = urls
    .map(
      (u) => `  <url>
    <loc>${u.loc}</loc>${u.lastmod ? `\n    <lastmod>${u.lastmod}</lastmod>` : ''}
    <priority>${u.priority}</priority>
  </url>`,
    )
    .join('\n');
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
${body}
</urlset>
`;
  await fs.writeFile(path.join(DIST, 'sitemap.xml'), xml);
}

async function writeRobots() {
  const txt = `User-agent: *
Allow: /

Sitemap: ${site.url}/sitemap.xml
`;
  await fs.writeFile(path.join(DIST, 'robots.txt'), txt);
}

async function writeLlms(posts) {
  const txt = `# ${site.name}

> 어르신이 말로 들려준 이야기가 글이 되어 다음 세대에게 닿는 앱. 이야기를 남기는 사람은 '나무', 읽고 꽃과 댓글로 마음을 전하는 사람은 '나뭇가지'라고 부른다. iOS와 Android 앱으로 제공되며 운영사는 모멘토하우스 주식회사다.

- 말로 이야기하면 글로 옮겨진다. 타자를 치지 않아도 된다. 녹음 파일은 글을 저장할 때 지워진다.
- 이야기 방식은 '자유롭게 이야기하기'와 '질문을 보고 이야기하기' 중에서 고른다.
- 공개 범위는 이야기마다 '나만 보기', '가족에게만 공개', '모두에게 공개' 중에서 고른다.
- 가족은 초대 링크(7일 동안 유효)로 연결한다. 가족이 아닌 나무의 이야기도 읽고 팔로우할 수 있다.
- 자서전 앱이 아니며, 건강 효과를 약속하지 않는다.

## 주요 페이지

- [홈](${site.url}/): 앱 소개와 다운로드
- [도움말](${site.url}/support/): 나무·나뭇가지 사용법, 계정과 개인정보
- [블로그](${site.url}/blog/): 어르신의 이야기와 기억에 관한 글
- [개인정보처리방침](${site.url}/privacy/)
- [이용약관](${site.url}/terms/)

## 블로그 글

${posts.map((p) => `- [${p.title}](${site.url}/blog/${p.slug}/): ${p.description}`).join('\n')}

## 문의

contact@namuga.app
`;
  await fs.writeFile(path.join(DIST, 'llms.txt'), txt);
}

async function writeRss(posts) {
  const items = posts
    .map(
      (p) => `    <item>
      <title>${escapeHtml(p.title)}</title>
      <link>${site.url}/blog/${p.slug}/</link>
      <guid>${site.url}/blog/${p.slug}/</guid>
      <pubDate>${new Date(p.date).toUTCString()}</pubDate>
      <description>${escapeHtml(p.description)}</description>
    </item>`,
    )
    .join('\n');
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>${escapeHtml(site.name)}</title>
    <link>${site.url}/blog/</link>
    <description>${escapeHtml(site.description)}</description>
    <language>ko-KR</language>
${items}
  </channel>
</rss>
`;
  await fs.writeFile(path.join(DIST, 'rss.xml'), xml);
}

// -----------------------------------------------------------------
// Main
// -----------------------------------------------------------------

async function main() {
  console.log('▸ Cleaning dist/');
  await rimraf(DIST);
  await ensureDir(DIST);

  console.log('▸ Copying static assets');
  await fs.copyFile(path.join(ROOT, 'style.css'), path.join(DIST, 'style.css'));
  await fs.copyFile(path.join(ROOT, 'main.js'), path.join(DIST, 'main.js'));
  if (existsSync(IMAGES_DIR)) {
    await copyTree(IMAGES_DIR, path.join(DIST, 'images'));
  }
  await copyTree(path.join(ROOT, 'well-known'), path.join(DIST, '.well-known'));

  console.log('▸ Building HTML pages');
  await buildSourceHtml();

  console.log('▸ Building blog');
  const posts = await loadPosts();
  await buildBlogIndex(posts);
  for (const p of posts) await buildBlogPost(p, posts);
  console.log(`  ${posts.length} post(s) built`);

  console.log('▸ Writing sitemap.xml, robots.txt, rss.xml');
  await writeSitemap(posts);
  await writeRobots();
  await writeRss(posts);
  await writeLlms(posts);

  console.log('✓ Build complete → dist/');
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
