/* Motion is optional; the server-rendered page remains usable without JavaScript. */
(() => {
  const root = document.documentElement;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const desktop = matchMedia('(min-width: 860px)');
  const pointer = matchMedia('(hover: hover) and (pointer: fine)');
  const connection = navigator.connection;
  const ru = root.lang === 'ru';
  const t = (a, b) => ru ? a : b;
  const hero = document.querySelector('#motion-hero');
  const transform = document.querySelector('#motion-transform');
  const chrome = document.querySelector('#motion-chrome');
  const section = document.querySelector('.motion-scroll');
  const stage = document.querySelector('.motion-stage');
  const toggles = [...document.querySelectorAll('[data-motion-toggle]')];
  const header = document.querySelector('.site-header');
  const replay = document.querySelector('#motion-replay');
  const canvas = document.querySelector('.motion-halftone');
  const heroCanvas = document.querySelector('.motion-pixel-field');
  const heroScene = hero?.closest('.hero');
  const sample = document.createElement('canvas');
  const sampleContext = sample.getContext('2d', {willReadFrequently:true});
  let paused = false;
  let heroVisible = Boolean(hero && hero.getBoundingClientRect().top < innerHeight && hero.getBoundingClientRect().bottom > 0);
  let transformVisible = false, chromeVisible = false;
  let heroDone = false, failedTransform = false, failedHero = false, explicitIntro = false;
  let frame = 0, canvasFrame = 0;
  let mouse = null, heroMouse = null;
  const supported = () => !reduced.matches && !connection?.saveData;
  const enabled = () => supported() && !paused;
  const active = () => enabled() && !document.hidden;

  function load(video) {
    if (!video || video.hasAttribute('src')) return;
    video.preload = video === transform ? 'auto' : 'metadata';
    video.src = video.dataset.src;
    video.load();
  }

  function play(video, intentional = false) {
    if (!video || (!active() && !intentional)) return;
    load(video);
    video.muted = true;
    const promise = video.play();
    if (promise) promise.catch(() => {
      // Autoplay may be blocked; retain the poster and explicit replay control.
      if (video === hero && replay && !failedHero) replay.hidden = false;
    });
  }

  function syncHero() {
    if (!hero) return;
    if ((active() || explicitIntro) && !document.hidden && heroVisible && !heroDone && !failedHero) {
      if (hero.paused) play(hero, explicitIntro);
    } else hero.pause();
  }

  function syncChrome() {
    if (!chrome) return;
    if (active() && chromeVisible) {
      if (chrome.paused) play(chrome);
    } else chrome.pause();
  }

  function seek() {
    frame = 0;
    if (!active() || !section || !stage || !transform || failedTransform) return;
    if (!transformVisible) return;
    const box = section.getBoundingClientRect();
    const top = parseFloat(getComputedStyle(stage).top) || 0;
    const travel = Math.max(1, section.offsetHeight - stage.offsetHeight);
    const progress = Math.max(0, Math.min(1, (top - box.top) / travel));
    stage.style.setProperty('--motion-progress', String(progress));
    load(transform);
    if (!Number.isFinite(transform.duration) || transform.duration <= 0 || transform.seeking) return;
    const desired = progress * Math.max(0, transform.duration - 1 / 24);
    if (Math.abs(transform.currentTime - desired) >= 1 / 24) transform.currentTime = desired;
  }

  function requestSeek() {
    if (!frame) frame = requestAnimationFrame(seek);
  }

  // Convert the actual image/video luminance into dots, not a generic cursor trail.
  // Read only a tiny same-origin frame; cap work to the pointer's neighborhood.
  function renderPixelField(field, video, position, visible, fallback) {
    if (!field) return;
    const ctx = field.getContext('2d');
    if (!ctx) return;
    if (!active() || !visible || !pointer.matches || !position) {
      ctx.clearRect(0, 0, field.width, field.height);
      return;
    }
    const bounds = field.getBoundingClientRect();
    const width = Math.max(1, Math.round(bounds.width));
    const height = Math.max(1, Math.round(bounds.height));
    const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
    if (field.width !== Math.round(width * ratio) || field.height !== Math.round(height * ratio)) {
      field.width = Math.round(width * ratio);
      field.height = Math.round(height * ratio);
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const spacing = 10, cols = Math.ceil(width / spacing), rows = Math.ceil(height / spacing);
    const source = video?.readyState >= 2 ? video : fallback;
    let data = null;
    const sw = source?.videoWidth || source?.naturalWidth || 0;
    const sh = source?.videoHeight || source?.naturalHeight || 0;
    if (sampleContext && sw && sh) {
      try {
        sample.width = cols; sample.height = rows;
        const scale = Math.max(width / sw, height / sh);
        const dw = sw * scale / spacing, dh = sh * scale / spacing;
        const align = field === heroCanvas ? .70 : .50;
        sampleContext.drawImage(source, (cols - dw) * align, (rows - dh) / 2, dw, dh);
        data = sampleContext.getImageData(0, 0, cols, rows).data;
      } catch (_) { /* A missing frame retains the procedural fallback. */ }
    }
    const mx = position.x - bounds.left, my = position.y - bounds.top;
    const radius = Math.min(290, width * .27);
    const x0 = Math.max(0, Math.floor((mx - radius) / spacing));
    const y0 = Math.max(0, Math.floor((my - radius) / spacing));
    const x1 = Math.min(cols - 1, Math.ceil((mx + radius) / spacing));
    const y1 = Math.min(rows - 1, Math.ceil((my + radius) / spacing));
    const mask = ctx.createRadialGradient(mx,my,0,mx,my,radius);
    mask.addColorStop(0,'rgba(5,5,5,.97)');
    mask.addColorStop(.60,'rgba(5,5,5,.88)');
    mask.addColorStop(1,'rgba(5,5,5,0)');
    ctx.fillStyle = mask;
    ctx.fillRect(mx-radius,my-radius,2*radius,2*radius);
    for (let iy = y0; iy <= y1; iy++) {
      for (let ix = x0; ix <= x1; ix++) {
        const x = ix * spacing + spacing/2, y = iy * spacing + spacing/2;
        const dx = x - mx, dy = y - my, dist = Math.hypot(dx, dy);
        const strength = Math.max(0, 1 - dist / radius);
        if (!strength) continue;
        const offset = (iy * cols + ix) * 4;
        const luma = data ? (data[offset]*.2126 + data[offset+1]*.7152 + data[offset+2]*.0722)/255 : .35;
        const push = 12 * strength / Math.max(1, dist);
        ctx.beginPath();
        ctx.fillStyle = 'rgba(204,255,0,' + (strength * (.24 + luma*.70)) + ')';
        ctx.arc(x + dx * push, y + dy * push, .55 + Math.sqrt(luma) * 3.9, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  }

  function drawHalftone() {
    canvasFrame = 0;
    renderPixelField(canvas, transform, mouse, transformVisible);
    renderPixelField(heroCanvas, hero, heroMouse, heroVisible,
      heroScene?.querySelector('.motion-mobile-art img'));
  }

  function requestDraw() {
    if (!canvasFrame) canvasFrame = requestAnimationFrame(drawHalftone);
  }

  function sync() {
    root.classList.toggle('motion-supported', supported());
    root.classList.toggle('motion-enabled', enabled());
    toggles.forEach(toggle => {
      toggle.hidden = false;
      toggle.disabled = !supported();
      toggle.setAttribute('aria-pressed', String(enabled()));
      toggle.textContent = enabled() ? t('Движение: включено', 'Motion: on') : t('Движение: выключено', 'Motion: off');
    });
    if (replay) replay.hidden = failedHero;
    if (hero) hero.loop = enabled() && !explicitIntro;
    syncHero();
    syncChrome();
    requestSeek();
    requestDraw();
  }

  if (hero) {
    hero.addEventListener('playing', () => hero.classList.add('is-playing'));
    hero.addEventListener('ended', () => { heroDone = true; explicitIntro = false; });
    hero.addEventListener('error', () => {
      failedHero = true;
      hero.classList.remove('is-playing');
      sync();
    });
    replay?.addEventListener('click', () => {
      if (failedHero) return;
      explicitIntro = !enabled();
      heroDone = false;
      if (hero.readyState >= 1) hero.currentTime = 0;
      hero.loop = !explicitIntro;
      play(hero, true);
      hero.scrollIntoView({block:'nearest',behavior:'instant'});
    });
    toggles.forEach(toggle => toggle.addEventListener('click', () => { explicitIntro = false; paused = !paused; sync(); }));
  }
  if (transform) {
    transform.addEventListener('loadedmetadata', requestSeek);
    transform.addEventListener('seeked', requestSeek);
    transform.addEventListener('error', () => {
      failedTransform = true;
      section?.classList.add('is-fallback');
      requestDraw();
    });
  }
  if (chrome) chrome.addEventListener('error', () => chrome.pause());

  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      for (const {target, isIntersecting} of entries) {
        if (target === hero) { heroVisible = isIntersecting; syncHero(); }
        if (target === section) { transformVisible = isIntersecting; requestSeek(); requestDraw(); }
        if (target === chrome) { chromeVisible = isIntersecting; syncChrome(); }
      }
    }, {rootMargin:'160px 0px'});
    [hero, section, chrome].filter(Boolean).forEach(element => observer.observe(element));
    const art = new IntersectionObserver(entries => {
      if (!enabled()) return;
      for (const {target, isIntersecting} of entries) {
        if (isIntersecting) {
          target.classList.add('motion-enter');
          art.unobserve(target);
        }
      }
    }, {threshold:.2});
    document.querySelectorAll('.motion-capability').forEach(element => art.observe(element));
  } else {
    transformVisible = Boolean(section);
    chromeVisible = Boolean(chrome);
  }

  heroScene?.addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse') return;
    heroMouse = {x:event.clientX, y:event.clientY}; requestDraw();
  }, {passive:true});
  heroScene?.addEventListener('pointerleave', () => { heroMouse = null; requestDraw(); });
  hero?.addEventListener('timeupdate', () => { if (heroMouse) requestDraw(); });
  transform?.addEventListener('seeked', () => { if (mouse) requestDraw(); });
  stage?.addEventListener('pointermove', event => {
    if (event.pointerType !== 'mouse') return;
    mouse = {x:event.clientX, y:event.clientY};
    requestDraw();
  }, {passive:true});
  stage?.addEventListener('pointerleave', () => { mouse = null; requestDraw(); });
  window.addEventListener('scroll', () => { requestSeek(); requestDraw(); }, {passive:true});
  function resize() {
    if (header) root.style.setProperty('--motion-header-height', Math.round(header.getBoundingClientRect().height) + 'px');
    requestSeek(); requestDraw();
  }
  window.addEventListener('resize', resize, {passive:true});
  if (header && 'ResizeObserver' in window) new ResizeObserver(resize).observe(header);
  resize();
  document.addEventListener('visibilitychange', sync);
  [reduced, desktop, pointer].forEach(media => media.addEventListener?.('change', sync));
  connection?.addEventListener?.('change', sync);

  // Only decorative translation; actual links/buttons keep their semantics and focus.
  document.querySelectorAll('.hero-actions .button,.motion-stage-copy .button,.capability-link').forEach(button => {
    const reset = () => {
      button.style.removeProperty('--motion-x');
      button.style.removeProperty('--motion-y');
    };
    button.addEventListener('pointermove', event => {
      if (!enabled() || !pointer.matches || event.pointerType !== 'mouse') return;
      const rect = button.getBoundingClientRect();
      const clamp = n => Math.max(-7, Math.min(7, n));
      button.style.setProperty('--motion-x', clamp((event.clientX - rect.left - rect.width / 2) * .10) + 'px');
      button.style.setProperty('--motion-y', clamp((event.clientY - rect.top - rect.height / 2) * .14) + 'px');
    }, {passive:true});
    button.addEventListener('pointerleave', reset);
    button.addEventListener('blur', reset);
    reduced.addEventListener?.('change', reset);
  });
  sync();
})();
