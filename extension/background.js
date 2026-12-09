/*
 * Shared settings and article lookups. The popup can use these directly
 * when browser messaging to the background process is unavailable.
 */

const COOLDOWN_MS = 15 * 60 * 1000; // don't auto-open the same URL twice in this window
const HANDOFF_RETRY_MS = 15000;
const pendingHandoffs = new Map(); // matched article awaiting a mobile handoff, per tab
const SYNC_INTERVAL_MS = 10 * 60 * 1000; // report activity to the app at most this often
const APP_ID = 'org.ajdn.AutoOpenInNews';

// Native messaging is set up by the background entry point. The popup uses local storage and lookups.
let useNativeApp = false;

async function settings() {
  const stored = await browser.storage.local.get(['sites', 'auto', 'opened', 'manual', 'stamps', OWL_EDITION_SETTING]);
  return {
    sites: stored.sites ?? Object.fromEntries(self.SEED_SITES.map((s) => [s, true])),
    auto: stored.auto ?? true,
    opened: stored.opened ?? {},
    manual: stored.manual ?? {}, // site -> true: show the pill, never open News by itself
    stamps: stored.stamps ?? {}, // setting key (see sync.js) -> when it last changed here
    storefront: owlStorefront(stored[OWL_EDITION_SETTING])
  };
}

async function selectedStorefront() {
  const stored = await browser.storage.local.get(OWL_EDITION_SETTING);
  return owlStorefront(stored[OWL_EDITION_SETTING]);
}

/* The configured site that covers this host: itself or its nearest parent. */
function siteFor(host, sites) {
  for (let h = host; h.includes('.'); h = h.slice(h.indexOf('.') + 1)) {
    if (h in sites) return h;
  }
  return null;
}

/*
 * Article URLs end in a slug or a numeric ID; section fronts don't. Checking
 * this first saves fetching an index bucket for every page on a site.
 */
/*
 * News Corp Australia sends non-subscribers to /subscribe/...?dest=<article URL>.
 * The article's own address is the one Apple's index knows.
 */
function articleURL(urlString) {
  let current = urlString;
  for (let i = 0; i < 4; i++) {
    let inner = null;
    try {
      const u = new URL(current);
      // The mobile sites pass through tags.news.com.au/.../newskey/generator.html?origin=<page>.
      if (/\/newskey\/generator\.html$/.test(u.pathname)) inner = u.searchParams.get('origin');
      else if (/^\/subscribe\//.test(u.pathname)) inner = u.searchParams.get('dest');
    } catch {}
    if (!inner || !/^https?:\/\//i.test(inner)) break;
    current = inner;
  }
  return current;
}

/*
 * News Corp Australia runs one story on many mastheads, with the same headline
 * slug and story ID. Apple indexes a story under the masthead that filed it, so
 * a miss is retried at the same path on the main mastheads. Checked against
 * Apple's live index (Nov 2026): this finds stories filed by another masthead
 * (couriermail /business/<story> -> theaustralian /business/<story>). Stories
 * that are missing from the index may still appear in channel selections.
 */
// Ordered by how often each site turned up in a sample of Apple's index.
const NC_HOSTS = ["theaustralian.com.au", "dailytelegraph.com.au", "news.com.au", "themercury.com.au",
  "couriermail.com.au", "adelaidenow.com.au", "ntnews.com.au", "heraldsun.com.au"];
const NINE_HOSTS = ["smh.com.au", "theage.com.au", "brisbanetimes.com.au", "watoday.com.au"];

// Other addresses to try for a page the index doesn't hold, likeliest first.
function alternatives(url) {
  const clean = url.split(/[?#]/)[0];
  const m = /^(https?:\/\/)(?:www\.)?([^/:]+)(\/.*)$/i.exec(clean);
  if (!m) return [];
  const host = m[2].toLowerCase();
  const group = NC_HOSTS.includes(host) || /\/news-story\/[0-9a-f]{20,}\/?$/i.test(m[3]) ? NC_HOSTS
    : NINE_HOSTS.includes(host) ? NINE_HOSTS : [];
  return group.filter((h) => h !== host).map((h) => m[1] + "www." + h + m[3]);
}

function hasArticleSlug(url) {
  const last = url.pathname.split('/').filter(Boolean).pop() ?? '';
  // News Corp Australia articles end in /news-story/<long hex id>.
  return (last.match(/-/g) ?? []).length >= 3 || /\d{6,}/.test(last) || /^[0-9a-f]{20,}$/i.test(last) ||
    isDailyMailArticle(url);
}

function isDailyMailArticle(url) {
  return /^(?:www\.)?dailymail\.com$/i.test(url.hostname) && /\/article-\d+\/[^/]+\.html\/?$/i.test(url.pathname);
}
const lookups = new Map(); // url -> in-flight lookup or recently cached result

/*
 * In Safari the native handler does the lookup (OWLResolver.swift), so the
 * request comes from the app extension rather than a browser context. owl.js
 * covers Chrome, and Safari if the native lookup fails.
 */
async function nativeLookup(url) {
  if (!useNativeApp) return null;
  const reply = await browser.runtime.sendNativeMessage(APP_ID, { action: 'resolve', url }).catch(() => null);
  return typeof reply?.found === 'boolean' ? reply : null;
}

async function resolve(url, storefront) {
  const started = Date.now();
  const native = await nativeLookup(url);
  let id, report;
  if (native) {
    id = native.found ? native.id : null;
    report = { ranged: native.ranged, native: true, newsHeaders: native.newsHeaders === true, ms: Date.now() - started };
  } else {
    id = await owlResolve(url, { storefront }).catch(() => undefined);
    report = { ...owlLastLookup, native: false, ms: Date.now() - started };
  }
  // Start a direct channel lookup on a miss while the sister-masthead lookups
  // run. Keep the URL index's existing priority when it returns a hit.
  const channel = id ? null : channelResolve(url).catch(() => undefined);
  // The page's own masthead was tried first, so its copy wins when Apple has it.
  // Not there: try the other addresses the story may be indexed under, a few at
  // a time, likeliest first.
  if (id === null) {
    const alts = alternatives(url);
    for (let i = 0; i < alts.length && !id; i += 4) {
      const ids = await Promise.all(alts.slice(i, i + 4).map((u) => owlResolve(u, { storefront }).catch(() => null)));
      id = ids.find((x) => x) ?? null;
    }
  }
  if (!id) {
    const channelId = await channel;
    if (channelId) {
      id = channelId;
      report.channel = true;
    } else if (channelId === undefined) {
      id = undefined; // Apple couldn't be asked: not a miss, so the next visit tries again
    }
  }
  report.ms = Date.now() - started;
  await browser.storage.local.set({ lastLookup: { ...report, at: Date.now() } });
  syncToApp().catch(() => {});
  return id;
}

/* Channel selections change. Expire misses and retry failed lookups on the next visit. */
async function lookup(url, storefront) {
  url = articleURL(url);
  if (storefront === undefined) storefront = await selectedStorefront();
  const key = JSON.stringify([url, storefront]);
  const cached = lookups.get(key);
  if (cached && cached.expires > Date.now()) return cached.promise;
  const entry = { promise: resolve(url, storefront), expires: Infinity };
  lookups.set(key, entry);
  const discard = () => { if (lookups.get(key) === entry) lookups.delete(key); };
  entry.promise.then((id) => {
    if (id === undefined) discard();
    else if (id === null) entry.expires = Date.now() + CHANNEL_CACHE_MS;
  }, discard);
  return entry.promise;
}

const relayLookups = new Map();

function wantsDailyMailAustralia(rawUrl, storefront) {
  return storefront === '143460' && isDailyMailArticle(new URL(articleURL(rawUrl)));
}

function relayInput(rawUrl, title) {
  const url = new URL(articleURL(rawUrl));
  const wrapped = articleURL(rawUrl) !== rawUrl; // a paywall or redirect page: its title isn't the headline
  const parts = url.pathname.split('/').filter(Boolean);
  const story = parts.at(-2) === 'news-story' ? parts.at(-3) : parts.at(-1);
  const slug = story?.replace(/-/g, ' ') ?? '';
  const supplied = typeof title === 'string' ? title.trim() : '';
  const headline = !wrapped && supplied.length >= 5 &&
    !/^\s*(?:subscribe|subscription|access denied|sign in|log in)\b/i.test(supplied) ? supplied : slug;
  if (headline.length < 5 || url.username || url.password) return null;
  url.search = '';
  url.hash = '';
  return { url: url.href, title: headline.slice(0, 300) };
}

const relayFound = new Map(); // article address -> code the relay found, kept while the browser runs

/* The pages' own account of what they did (content.js log), kept for the popup to show. */
let logLines = null;
async function readLog() {
  if (!logLines) logLines = (await browser.storage.local.get('log')).log ?? [];
  return logLines;
}
async function addLog(line) {
  const lines = await readLog();
  lines.push(String(line).slice(0, 200));
  if (lines.length > 80) lines.splice(0, lines.length - 80);
  await browser.storage.local.set({ log: lines });
}

/* What each page's check is doing, by article address, for the label the page shows on iPhone and iPad. */
const stages = new Map();
const stageKey = (rawUrl) => articleURL(rawUrl).split(/[?#]/)[0];
function note(rawUrl, part, text) {
  const key = stageKey(rawUrl);
  if (!stages.has(key) && stages.size > 50) stages.clear();
  stages.set(key, { ...stages.get(key), [part]: text });
}
function stageOf(rawUrl) {
  const s = stages.get(stageKey(rawUrl));
  return s ? Object.entries(s).map(([part, text]) => `${part} ${text}`).join(', ') : 'not started';
}

/* The first of these lookups to come back with a code, or null when none has one. */
function firstFound(results) {
  return new Promise((resolve) => {
    let left = results.length;
    for (const result of results) {
      result.then((r) => { if (r?.id) resolve(r); }, () => {}).finally(() => { if (--left === 0) resolve(null); });
    }
  });
}

/*
 * The quick lookups (Apple's index, sister mastheads, channel selections) can take
 * many seconds to finish on a miss. With `useRelay` the relay is asked alongside
 * them and whichever finds the article first answers. No timers here: the page
 * gives the quick lookups their head start, as a background page's timers can
 * be held back while no extension window is open.
 */
async function lookupWithRelay(rawUrl, title, useRelay, storefront) {
  if (storefront === undefined) storefront = await selectedStorefront();
  const regional = wantsDailyMailAustralia(rawUrl, storefront);
  const articleKey = stageKey(rawUrl);
  const foundKey = regional ? 'AU:' + articleKey : articleKey;
  const known = () => relayFound.get(foundKey);
  const started = Date.now();
  const took = () => `${((Date.now() - started) / 1000).toFixed(1)} s`;
  note(rawUrl, 'index', 'asked');
  const quick = lookup(rawUrl, storefront);
  quick.then((id) => note(rawUrl, 'index', `${id ? 'found' : id === null ? 'none' : 'failed'} ${took()}`),
    () => note(rawUrl, 'index', `failed ${took()}`));
  if (!useRelay) {
    const id = await quick;
    return { id: id || known() || id };
  }
  if (known()) return { id: known() };
  const config = await relayConfig();
  if (!config) return { id: await quick };
  const input = relayInput(rawUrl, title);
  if (!input) return { id: await quick, relay: 'No usable headline on this page.' };
  // The relay searches Australia's storefront. The Daily Mail puts its
  // storefront in the publisher URL, so supply the edition marker after
  // removing the page's original query and tracking parameters.
  if (regional) input.url += '?ITO=applenews-au';
  const key = JSON.stringify([config.base, config.token, input.url]);
  if (!relayLookups.has(key)) {
    note(rawUrl, 'relay', 'asked');
    const pending = relayRequest(config, '/resolve', input, regional ? 8000 : undefined).then((response) => {
      const match = response?.status === 'found' && RELAY_ARTICLE.exec(response.appleNewsUrl ?? '');
      if (match) {
        if (regional) {
          const expected = new URL(input.url);
          const actual = new URL(response.publisherUrl);
          if (actual.hostname.replace(/^www\./, '') !== expected.hostname.replace(/^www\./, '') ||
              actual.pathname.replace(/\/$/, '') !== expected.pathname.replace(/\/$/, '') ||
              actual.searchParams.get('ITO') !== 'applenews-au') {
            throw new Error('No verified Daily Mail Australia edition was returned.');
          }
        }
        note(rawUrl, 'relay', `found ${took()}`);
        relayFound.set(regional ? foundKey : input.url, match[1]);
        if (!regional) {
          // The general archive has no storefront field. Only save unscoped matches there.
          channelLookup.importArchive([[match[1], input.url, null]]).then(() => lookups.clear()).catch(() => {});
        }
        return { id: match[1] };
      }
      if (response?.status === 'not_found') {
        note(rawUrl, 'relay', `none ${took()}`);
        return { id: null, relay: 'News search found no verified match.' };
      }
      throw new Error('Unexpected response from the search relay.');
    }).catch((error) => {
      note(rawUrl, 'relay', `failed ${took()}`);
      return { id: undefined, relay: error.message || 'The search relay could not be reached.' };
    });
    relayLookups.set(key, pending);
    pending.finally(() => relayLookups.delete(key));
  }
  const relay = relayLookups.get(key);
  if (regional) {
    const local = await relay;
    if (local.id) return local;
    const id = await quick;
    return id ? { id } : local;
  }
  return await firstFound([quick.then((id) => ({ id })), relay]) ?? relay;
}

/*
 * The app shows the extension's settings and where it has run, which Safari
 * doesn't expose to it. Each report replaces the last one.
 */
async function syncToApp() {
  if (!useNativeApp) return;
  const current = await settings();
  const { sites, auto } = current;
  const { seen = {}, active = 0, lastLookup = null } = await browser.storage.local.get(['seen', 'active', 'lastLookup']);
  const reply = await browser.runtime.sendNativeMessage(APP_ID, { action: 'sync', state: { sites, auto, seen, active, lastLookup }, entries: settingsEntries(current) });
  await adoptFromApp(reply);
}

/*
 * The app and the other devices (through iCloud) can change settings too. The
 * native handler merges them key by key and replies with the result; we take
 * every key that changed after ours.
 */
async function adoptFromApp(reply) {
  const next = applyEntries(await settings(), reply?.entries);
  if (next) await browser.storage.local.set(next);
}

async function pullFromApp() {
  if (!useNativeApp) return;
  const entries = settingsEntries(await settings());
  await adoptFromApp(await browser.runtime.sendNativeMessage(APP_ID, { action: 'pull', entries }).catch(() => null));
}

/* Saves one changed setting with its time, then tells the app. */
async function changeSetting(key, patch) {
  const { stamps } = await settings();
  await browser.storage.local.set({ ...patch, stamps: { ...stamps, [key]: Date.now() } });
  await syncToApp().catch(() => {});
}

/* Records that the extension ran (on an enabled site, if given), reporting it when stale. */
async function noteActivity(site) {
  const now = Date.now();
  const { seen = {}, active = 0 } = await browser.storage.local.get(['seen', 'active']);
  const stale = (t) => now - (t ?? 0) > SYNC_INTERVAL_MS;
  if (!stale(active) && !(site && stale(seen[site]))) return;
  await browser.storage.local.set({ active: now, ...(site && { seen: { ...seen, [site]: now } }) });
  await syncToApp();
}

async function setTabIcon(tabId, id) {
  const { path, title } = iconFor(id, browser.runtime.getManifest());
  await Promise.all([browser.action.setIcon({ tabId, path }), browser.action.setTitle({ tabId, title })]);
}

/*
 * Whether the tab still shows this page. Query and fragment are ignored: sites
 * often rewrite them in place.
 */
async function stillOn(tabId, url) {
  if (tabId === undefined) return false;
  const page = (u) => { const { origin, pathname } = new URL(u); return origin + pathname; };
  const tab = await browser.tabs.get(tabId);
  return Boolean(tab.url) && page(tab.url) === page(url);
}

/* With no popup, a click on the toolbar button fires action.onClicked instead. */
async function setTabPopup(tabId, on) {
  await browser.action.setPopup({ tabId, popup: on ? browser.runtime.getManifest().action.default_popup : '' });
}

/* Opens the article as the popup's Open in News button does. */
async function openInTab(tab, id) {
  const { opened } = await openArticle(id);
  if (!opened) await browser.tabs.update(tab.id, { url: `applenewss:///${id}` });
}

function handoffPath(url) {
  return url.host.replace(/^www\./i, '') + url.pathname.replace(/\/$/, '');
}

function handoffKey(url) {
  const params = new URLSearchParams(url.search);
  for (const name of [...params.keys()]) {
    if (/^(?:utm_.*|fbclid|gclid)$/i.test(name)) params.delete(name);
  }
  params.sort();
  return handoffPath(url) + '?' + params.toString();
}

function pendingHandoff(tabId) {
  const entry = pendingHandoffs.get(tabId);
  if (!entry || entry.expires > Date.now()) return entry;
  pendingHandoffs.delete(tabId);
}

async function checkPage(urlString, tabId, title, fast, touch, pageStarted, fromApple = false) {
  const url = new URL(articleURL(urlString));
  const initial = await settings();
  const { sites, storefront } = initial;
  const site = siteFor(url.hostname, sites);
  noteActivity(site && sites[site] ? site : null).catch(() => {});
  if (site && sites[site]) channelWarm(url.href); // front pages too, so featured stories are remembered
  if (!site || !sites[site] || !hasArticleSlug(url)) return null;

  const key = url.origin + url.pathname;
  const trackHandoff = touch && Number.isInteger(tabId) && Number.isFinite(pageStarted);
  const articleKey = trackHandoff ? handoffKey(url) : null;
  const pending = trackHandoff ? pendingHandoff(tabId) : null;
  const waiting = pending?.key === articleKey && pending.storefront === storefront &&
    pending.pageStarted <= pageStarted && autoOpens(initial, site) && !fromApple;
  // The relay is asked for any page on a site that is turned on; whether News then opens by itself is decided below.
  const useRelay = !fast;
  // Give the full check a chance to find the Australian edition before opening a global match.
  if (!waiting && fast && wantsDailyMailAustralia(urlString, storefront) && await relayConfig()) return null;
  const { id } = waiting ? pending : await lookupWithRelay(urlString, title, useRelay, storefront);
  // Not awaited: the page is waiting for this answer.
  if (id === null) stillOn(tabId, urlString).then((on) => on && setTabIcon(tabId, null)).catch(() => {});
  if (!id) return null;

  await pullFromApp();
  const current = await settings();
  const { opened } = current;
  const now = Date.now();
  const automatic = autoOpens(current, site);
  const lastOpened = Math.max(opened[key] ?? 0, touch ? (opened['mobile:' + handoffPath(url)] ?? 0) : 0);
  let openNow = automatic && !fromApple && (now - lastOpened >= COOLDOWN_MS);
  let retry = false;
  let interruption = fromApple ? 'returned from Apple News' : '';
  if (openNow && trackHandoff) {
    const latest = pendingHandoff(tabId);
    if (latest?.key === articleKey && latest.dispatched) {
      openNow = false;
      interruption = 'recently sent to News';
    } else if (latest?.pageStarted > pageStarted) {
      openNow = false;
      interruption = 'the page changed';
    } else if (latest?.key !== articleKey || latest.storefront !== storefront) {
      pendingHandoffs.set(tabId, { key: articleKey, id, storefront, pageStarted, expires: now + HANDOFF_RETRY_MS, retried: false });
    } else if (latest.pageStarted < pageStarted) {
      if (latest.retried) {
        openNow = false;
        interruption = 'the page interrupted opening twice';
      } else {
        pendingHandoffs.set(tabId, { ...latest, pageStarted, retried: true });
        retry = true;
      }
    } else {
      retry = latest.retried;
    }
  }
  // Not opening by itself: the toolbar button opens the article in one click.
  if (!automatic) stillOn(tabId, urlString).then((on) => on && setTabPopup(tabId, false)).catch(() => {});
  // On mobile the content script records the cooldown when it sends the handoff.
  if (openNow && !touch) await markOpened(urlString);
  const why = openNow ? '' : interruption ||
    (!current.auto ? 'automatic opening is off' : !automatic ? 'this site is set to button only' : 'recently sent to News');
  return { id, openNow, why, retry };
}

/* Start the cooldown when handing this article to News, whether or not iOS accepts it. */
async function markOpened(urlString, tabId, pageStarted) {
  const url = new URL(articleURL(urlString));
  const pending = pendingHandoff(tabId);
  if (pending?.key === handoffKey(url) && pending.pageStarted === pageStarted) pending.dispatched = true;
  const { opened } = await settings();
  const now = Date.now();
  const recent = Object.fromEntries(Object.entries(opened).filter(([, t]) => now - t < COOLDOWN_MS));
  recent[url.origin + url.pathname] = now;
  if (Number.isFinite(pageStarted)) recent['mobile:' + handoffPath(url)] = now;
  await browser.storage.local.set({ opened: recent });
}

/* Whether checkPage will look this page up, so the page can show progress meanwhile. */
async function willCheck(urlString) {
  const url = new URL(articleURL(urlString));
  const { sites } = await settings();
  const site = siteFor(url.hostname, sites);
  return Boolean(site && sites[site] && hasArticleSlug(url));
}

async function siteIsOn(urlString) {
  const { sites } = await settings();
  const site = siteFor(new URL(urlString).hostname, sites);
  return Boolean(site && sites[site]);
}

/* Whether this page should be one-click, decided as checkPage does: an article News has that won't open by itself. */
async function opensOnClick(urlString) {
  const url = new URL(articleURL(urlString));
  const current = await settings();
  const site = siteFor(url.hostname, current.sites);
  if (!site || !current.sites[site] || !hasArticleSlug(url) || autoOpens(current, site)) return false;
  return Boolean(await lookup(urlString));
}

/* Opens News from the native handler, which only does so on the Mac. */
async function openArticle(id) {
  if (!useNativeApp) return { opened: false };
  const reply = await browser.runtime.sendNativeMessage(APP_ID, { action: 'open', id }).catch(() => null);
  return { opened: reply?.opened === true };
}

async function siteStatus(host) {
  await pullFromApp();
  const { sites, auto, manual } = await settings();
  const site = siteFor(host, sites);
  return { site: site ?? host.replace(/^www\./, ''), on: !!(site && sites[site]), auto, siteAuto: !(site && manual[site]) };
}

async function setSite(site, on) {
  const { sites } = await settings();
  await changeSetting(`site:${site}`, { sites: { ...sites, [site]: on } });
}

async function setSiteAuto(site, on) {
  const { manual } = await settings();
  await changeSetting(`manual:${site}`, { manual: { ...manual, [site]: !on } });
}

async function setAuto(on) {
  await changeSetting('auto', { auto: on });
}

const handlers = {
  checkPage: (m, sender) => checkPage(m.url, sender.tab?.id, m.title, m.fast === true, m.touch === true, m.pageStarted, m.fromApple === true),
  opened: (m, sender) => markOpened(m.url, sender.tab?.id, m.pageStarted),
  stage: (m) => stageOf(m.url),
  log: (m) => addLog(m.line),
  version: () => '2.0.6',
  getLog: () => readLog(),
  clearLog: () => { logLines = []; return browser.storage.local.set({ log: [] }); },
  willCheck: (m) => willCheck(m.url),
  lookup: async (m) => lookupWithRelay(m.url, m.title, await willCheck(m.url)),
  open: (m) => openArticle(m.id),
  siteStatus: (m) => siteStatus(m.url ? new URL(articleURL(m.url)).hostname : m.host),
  setSite: (m) => setSite(m.site, m.on),
  setAuto: (m) => setAuto(m.on),
  setSiteAuto: (m) => setSiteAuto(m.site, m.on),
  importArchive: async (m, sender) => {
    if (sender.url?.split(/[?#]/)[0] !== browser.runtime.getURL('archive-import.html')) {
      throw new Error('Open the extension’s cache import page.');
    }
    const count = await channelLookup.importArchive(m.articles);
    if (count) lookups.clear();
    return { count };
  }
};
