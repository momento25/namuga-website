// Scroll reveal
if (typeof IntersectionObserver !== 'undefined') {
  const revealObserver = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) {
        entry.target.classList.add('active');
        revealObserver.unobserve(entry.target);
      }
    });
  }, { threshold: 0.15, rootMargin: '0px 0px -50px 0px' });
  document.querySelectorAll('.reveal').forEach((el) => revealObserver.observe(el));
}

// 앱 다운로드: 폰에서는 그 폰의 스토어로 바로, 버튼이 둘이면 하나만
const deviceStore = /iPhone|iPad/.test(navigator.userAgent) ? 'ios' : /Android/.test(navigator.userAgent) ? 'android' : null;
if (deviceStore) {
  document.querySelectorAll('[data-store-link]').forEach((a) => {
    a.href = a.dataset[deviceStore];
    a.target = '_blank';
    a.rel = 'noopener';
  });
  document.querySelectorAll('[data-store]').forEach((a) => {
    if (a.dataset.store !== deviceStore) a.remove();
  });
}

// Mobile nav toggle
document.querySelectorAll('.nav-toggle').forEach((btn) => {
  btn.addEventListener('click', () => {
    const menu = document.getElementById('nav-mobile');
    if (!menu) return;
    const open = btn.getAttribute('aria-expanded') === 'true';
    btn.setAttribute('aria-expanded', String(!open));
    btn.setAttribute('aria-label', open ? '메뉴 열기' : '메뉴 닫기');
    menu.hidden = open;
  });
});

// FAQ accordion tracking
document.querySelectorAll('details.faq-item').forEach((item) => {
  item.addEventListener('toggle', () => {
    if (item.open && window.posthog) {
      const summary = item.querySelector('summary');
      const question = summary ? summary.textContent.replace(/\s*\+\s*$/, '').trim() : '';
      window.posthog.capture('faq_item_opened', { question });
    }
  });
});

// Blog post view tracking
(function () {
  const m = window.location.pathname.match(/^\/blog\/([^/]+)\//);
  if (m && window.posthog) {
    const slug = m[1];
    const titleEl = document.querySelector('article h1');
    window.posthog.capture('blog_post_viewed', {
      slug,
      title: titleEl ? titleEl.textContent.trim() : slug,
    });
  }
}());

// Support email link tracking
document.querySelectorAll('a[href^="mailto:"]').forEach((link) => {
  link.addEventListener('click', () => {
    if (window.posthog) window.posthog.capture('support_email_clicked');
  });
});

// 질문 펼치기: 답이 부드럽게 내려온다. 여러 개를 함께 열어 둘 수 있다 (자바스크립트가 없으면 기본 펼침 그대로)
function setupAccordion(selector) {
  const items = [...document.querySelectorAll(selector)];
  const calm = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const body = d => d.querySelector(':scope > :not(summary)');
  const open = d => {
    d.open = true;
    if (!calm) body(d).animate([{ height: '0px', opacity: 0 }, { height: body(d).scrollHeight + 'px', opacity: 1 }], { duration: 100, easing: 'ease-out' });
  };
  const close = d => {
    if (calm) { d.open = false; return; }
    d.classList.add('closing');
    const a = body(d).animate([{ height: body(d).offsetHeight + 'px', opacity: 1 }, { height: '0px', opacity: 0 }], { duration: 80, easing: 'ease-in' });
    a.onfinish = () => { d.open = false; d.classList.remove('closing'); };
  };
  items.forEach(d => d.querySelector('summary').addEventListener('click', e => {
    e.preventDefault();
    if (d.classList.contains('closing')) return;
    if (d.open) close(d);
    else open(d);
  }));
}
setupAccordion('.help-item');
