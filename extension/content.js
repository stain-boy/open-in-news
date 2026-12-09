/*
 * Asks the background script whether this page is an Apple News article. On a
 * hit it opens News (if automatic) and shows a pill that opens the article.
 *
 * On iPhone and iPad News is opened through Apple's link, https://apple.news/<id>,
 * which iOS hands to the app (see openArticle). Elsewhere
 * the background script opens News natively (Safari on the Mac) or the page
 * navigates to the applenewss: scheme, which Chrome confirms in a dialog.
 */
(() => {
  if (window.top !== window) return;

  const scriptStarted = Date.now();
  const VERSION = '2.0.6'; // written into each part, so a stale copy of one part shows up
  const touchDevice = /iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.maxTouchPoints > 0;

  /* A line for the log shown in the popup: what this page did and when, to trace a jump that fails. */
  function log(text) {
    const at = new Date().toTimeString().slice(0, 8);
    const line = `${at} v${VERSION} ${location.hostname.replace(/^www\./, '')} +${Date.now() - scriptStarted}ms ${document.readyState} ${text}`;
    browser.runtime.sendMessage({ action: 'log', line }).catch(() => {});
  }

  function recordHandoff(url) {
    return browser.runtime.sendMessage({ action: 'opened', url, pageStarted: scriptStarted }).catch(() => {});
  }

  /*
   * On iPhone and iPad this script opens News by sending the tab to Apple's own link for the
   * article, marked #openinnews. iOS normally hands that to News without loading anything.
   * If Apple's page does load, the jump to News is made from here instead.
   */
  const hop = touchDevice && location.hostname === 'apple.news' && location.hash === '#openinnews' &&
    /^\/(A[A-Za-z0-9_-]{21}[AQgw])$/.exec(location.pathname);
  if (hop) {
    log('Apple page loaded: jumping from here');
    document.addEventListener('visibilitychange', () => { if (document.hidden) log('page hidden: News came up'); });
    addEventListener('pagehide', () => log(`page left${document.hidden ? '' : ' while in front (replaced or reloaded)'}`));
    const go = () => setTimeout(() => { log('jump: page address'); location.href = `applenewss:///${hop[1]}`; }, 400);
    if (document.readyState !== 'loading') go();
    else document.addEventListener('DOMContentLoaded', go, { once: true });
    return;
  }

  function openArticle(id, retry = false, requestedUrl = location.href) {
    const viaScheme = () => { location.href = `applenewss:///${id}`; };
    // On iPhone and iPad: go to Apple's own link for the article, https://apple.news/<id>,
    // once the page has settled (see below). iOS hands that to News before any page loads.
    // The logs show Orion accepts it where it refuses applenewss: (News Corp's redirect
    // page, and now and then an ordinary page), and a refused applenewss: jump replaces the
    // page with an error. If Apple's page loads after all, the jump is made from there
    // (see `hop` above). The Open in News button is the same link.
    if (touchDevice) {
      const target = `https://apple.news/${id}#openinnews`;
      const article = pageKey(requestedUrl, true);
      const waitUntil = Date.now() + 15000;
      let leaving = false;
      let waitingForTab = false;
      let dispatching = false;
      addEventListener('pagehide', () => { leaving = true; });
      const samePage = () => !leaving && pageKey(location.href, true) === article;
      const confirm = () => {
        if (!document.hidden || !samePage()) return;
        document.removeEventListener('visibilitychange', confirm);
        log('page hidden after sending the News link');
      };
      const jump = async () => {
        if (dispatching || !samePage() || Date.now() >= waitUntil) return;
        if (document.hidden) {
          if (!waitingForTab) {
            waitingForTab = true;
            log('waiting for the article tab to return');
            document.addEventListener('visibilitychange', jump);
            setTimeout(() => document.removeEventListener('visibilitychange', jump), waitUntil - Date.now());
          }
          return;
        }
        document.removeEventListener('visibilitychange', jump);
        dispatching = true;
        // Give storage a moment to record the handoff before navigation tears down this page.
        let timer;
        await Promise.race([recordHandoff(requestedUrl), new Promise((done) => { timer = setTimeout(done, 120); })]);
        clearTimeout(timer);
        if (!samePage() || document.hidden) return;
        document.addEventListener('visibilitychange', confirm);
        setTimeout(() => document.removeEventListener('visibilitychange', confirm), 9000);
        log('jump: Apple link');
        location.href = target;
      };
      // Wait until the page has been read, plus a moment: a jump made while it was still
      // arriving has failed before. A page still arriving after 3 s is stopped first.
      const SETTLE_MS = 400;
      const LATEST_MS = 3000;
      let went = false;
      const go = (stop) => {
        if (went) return;
        went = true;
        if (stop) {
          log('page still arriving at 3 s: stopping it, then jumping');
          if (!document.hidden && document.readyState === 'loading' && samePage()) { try { window.stop(); } catch {} }
          setTimeout(jump, 150);
        } else {
          log(retry ? 'page read: resuming interrupted jump' : 'page read: jumping in 400 ms');
          setTimeout(jump, retry ? 0 : SETTLE_MS);
        }
      };
      if (document.readyState !== 'loading') go(false);
      else {
        document.addEventListener('DOMContentLoaded', () => go(false), { once: true });
        setTimeout(() => go(true), Math.max(0, LATEST_MS - (Date.now() - scriptStarted)));
      }
      return;
    }
    browser.runtime.sendMessage({ action: 'open', id }).then((r) => r?.opened || viaScheme(), viaScheme);
  }

  /*
   * A thin bar across the top of the page while the lookup runs, with a short
   * line of text under it, shown only on pages that will be looked up. The bar
   * fills when News has the article and fades when it doesn't.
   */
  function showProgress() {
    const host = document.createElement('div');
    host.style.cssText = 'all:initial;position:fixed;z-index:2147483647;top:0;left:0;width:100%;height:3px;pointer-events:none';
    const root = host.attachShadow({ mode: 'closed' });
    root.innerHTML = `
      <style>
        .track { position:absolute; inset:0; overflow:hidden; background:rgba(250,45,72,.18); transition:opacity .3s; }
        .bar { position:absolute; top:0; bottom:0; left:-40%; width:40%; background:#fa2d48; animation:slide 1.1s ease-in-out infinite; }
        .found .bar { animation:none; left:0; width:100%; }
        .label { position:absolute; top:6px; right:6px; max-width:92vw; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; padding:3px 8px; border-radius:8px; background:rgba(28,28,30,.85);
                 color:#fff; font:500 12px -apple-system,system-ui,sans-serif; transition:opacity .3s; }
        .gone { opacity:0; }
        @keyframes slide { from { left:-40%; } to { left:100%; } }
        @media (prefers-reduced-motion: reduce) { .bar { animation:none; left:0; width:100%; opacity:.6; } }
      </style>
      <div class="track"><div class="bar"></div></div><div class="label"></div>`;
    document.documentElement.appendChild(host);
    const track = root.querySelector('.track');
    // A short line under the bar says what is happening. The detail goes to the log.
    const label = root.querySelector('.label');
    const say = (text) => { label.textContent = text; };
    say('Checking Apple News\u2026');
    // Asked each second: once the search relay has been asked, say so.
    const tick = setInterval(() => {
      browser.runtime.sendMessage({ action: 'stage', url: location.href })
        .then((stage) => { if (!finished && /relay asked/.test(stage ?? '')) say('Searching Apple News\u2026'); }, () => {});
    }, 1000);
    let finished = false;
    return (found, opening, heldBack) => {
      finished = true;
      clearInterval(tick);
      say(!found ? 'Not in Apple News' : opening ? 'Opening in News' : heldBack ? `In Apple News (${heldBack})` : 'In Apple News');
      if (found) track.classList.add('found');
      setTimeout(() => track.classList.add('gone'), found ? 400 : 0);
      setTimeout(() => label.classList.add('gone'), 2700);
      setTimeout(() => host.remove(), 3000);
    };
  }

  // Logged before anything is asked, so a page that redirects at once still leaves a trace.
  if (/\/news-story\/|\/subscribe\/|\/newskey\/generator\.html/.test(location.href)) log(`script start ${location.pathname.slice(0, 40)}`);
  let checked = false;
  let finishProgress = () => {};
  browser.runtime.sendMessage({ action: 'willCheck', url: location.href }).then((yes) => {
    if (yes === true && !checked) finishProgress = showProgress();
    if (yes === true) log(`start ${location.pathname.slice(0, 40)} from ${document.referrer ? new URL(document.referrer).hostname : 'no referrer'}`);
  }, () => {});

  /* The article a page stands for: paywall and redirect pages carry its address (as articleURL in background.js). */
  function pageKey(address, includeQuery = false) {
    let url = new URL(address);
    for (let i = 0; i < 4; i++) {
      const inner = /\/newskey\/generator\.html$/.test(url.pathname) ? url.searchParams.get('origin')
        : url.pathname.startsWith('/subscribe/') ? url.searchParams.get('dest') : null;
      if (!inner || !/^https?:\/\//i.test(inner)) break;
      try { url = new URL(inner); } catch { break; }
    }
    const key = url.origin + url.pathname;
    if (!includeQuery) return key;
    const params = url.searchParams;
    for (const name of [...params.keys()]) {
      if (/^(?:utm_.*|fbclid|gclid)$/i.test(name)) params.delete(name);
    }
    params.sort();
    return key + '?' + params.toString();
  }

  /*
   * Two passes, run side by side. The first uses only the quick lookups. The
   * second may also ask the search relay, which wants the headline: it starts
   * at once when the address carries the story's name (News Corp stories, and
   * redirect and paywall pages, which have no headline of their own and can sit
   * unfinished for a long time), otherwise once the headline can be read.
   * Whichever finds the article first shows the button and opens News.
   */
  const pageUrl = location.href;
  const fromApple = touchDevice && /^https:\/\/apple\.news(?:[/?#]|$)/i.test(document.referrer);
  const wrapper = pageKey(pageUrl) !== location.origin + location.pathname;
  const namedInAddress = wrapper || /\/news-story\/[0-9a-f]{20,}\/?$/i.test(pageKey(pageUrl));
  let shown = false;
  let jumped = false;
  let heldBack = ''; // why a found article isn't opening by itself

  function ask(fast) {
    const title = fast || namedInAddress ? '' : document.querySelector('meta[property="og:title"]')?.content ||
      document.querySelector('article h1, main h1, h1')?.textContent || document.title;
    return browser.runtime.sendMessage({
      action: 'checkPage', url: pageUrl, title, fast, touch: touchDevice, pageStarted: scriptStarted, fromApple
    }).then((result) => {
      if (!result?.id || pageKey(location.href) !== pageKey(pageUrl)) return false;
      if (!shown) { shown = true; showPill(result.id); }
      log(`${fast ? 'quick' : 'full'} check found ${result.id}, ${result.openNow ? 'open now' : result.why}${jumped ? ' (already jumping)' : ''}`);
      if (result.openNow && !jumped) { jumped = true; openArticle(result.id, result.retry, pageUrl); }
      if (!jumped) heldBack = result.why || '';
      done(true);
      return true;
    }, () => false);
  }

  function whenReadable(run) {
    if (namedInAddress || document.readyState !== 'loading') return run();
    let started = false;
    const once = () => { if (!started) { started = true; run(); } };
    document.addEventListener('DOMContentLoaded', once, { once: true });
    setTimeout(once, 2000);
  }

  function done(hit) {
    if (checked) return;
    checked = true;
    finishProgress(hit, jumped, heldBack);
  }
  setTimeout(() => done(false), 40000); // never leave the bar running
  addEventListener('pagehide', () => { if (shown || jumped) log(`page left${document.hidden ? '' : ' while in front (replaced or reloaded)'}`); });
  // The quick lookups get a short head start, timed here: the page's timers always run.
  const HEAD_START_MS = 500;
  const passes = [ask(true), new Promise((resolve) => setTimeout(() => {
    if (shown) return resolve(true);
    whenReadable(() => ask(false).then(resolve));
  }, HEAD_START_MS))];
  Promise.all(passes).then(() => done(false)); // a hit has already finished it

  let pill = null;
  function showPill(id) {
    if (pill) pill.remove();
    const host = pill = document.createElement('div');
    host.style.cssText = 'all:initial;position:fixed;z-index:2147483647;left:50%;transform:translateX(-50%);bottom:calc(16px + env(safe-area-inset-bottom))';
    const root = host.attachShadow({ mode: 'closed' });
    root.innerHTML = `
      <style>
        .pill { display:flex; align-items:center; gap:4px; padding:4px; border-radius:999px;
                background:rgba(28,28,30,.92); box-shadow:0 4px 16px rgba(0,0,0,.3);
                font:600 15px -apple-system,system-ui,sans-serif; -webkit-backdrop-filter:blur(12px); }
        a { color:#fff; text-decoration:none; padding:8px 12px 8px 14px; white-space:nowrap; }
        .touch { font-size:17px; background:#fa2d48; }
        .touch a { padding:12px 14px 12px 18px; }
        button { all:unset; color:rgba(255,255,255,.6); font-size:18px; line-height:1; padding:8px 12px; cursor:pointer; }
      </style>
      <div class="pill${touchDevice ? ' touch' : ''}">
        <a href="https://apple.news/${id}${touchDevice ? '#openinnews' : ''}">Open in News</a>
        <button aria-label="Dismiss">&times;</button>
      </div>`;
    if (!touchDevice) {
      root.querySelector('a').addEventListener('click', (e) => {
        e.preventDefault();
        openArticle(id);
      });
    }
    if (touchDevice) root.querySelector('a').addEventListener('click', () => {
      log('button tapped');
      recordHandoff(location.href);
    });
    root.querySelector('button').addEventListener('click', () => host.remove());
    document.documentElement.appendChild(host);
  }

  /* The popup found an article after the page was checked: show the button for it. */
  browser.runtime.onMessage.addListener((message, sender, respond) => {
    if (message?.action === 'version') { respond(VERSION); return; }
    if (message?.action !== 'showPill' || !/^A[A-Za-z0-9_-]{21}[AQgw]$/.test(message.id ?? '')) return;
    showPill(message.id);
    respond(true);
  });
})();
