/* Resolve links from the articles an Apple News channel features, and the stories those link to. */
const CHANNEL_LOOKUP_URL = 'https://api.apple-cloudkit.com/database/1/com.apple.news.public/production/public/records/lookup';
const CHANNEL_CACHE_MS = 5 * 60 * 1000;   // how long background.js trusts a miss
const CHANNEL_REQUEST_MS = 6000;          // one request to Apple
const CHANNEL_DEADLINE_MS = 8000;         // the whole channel lookup, as the page waits for it

/*
 * Finds a web article among the stories the News Corp Australia channels in
 * Apple News are featuring, or that those stories link to, using Apple's
 * public CloudKit lookup (no sign-in, and nothing about the page is sent:
 * only channel and article codes).
 *
 * Apple only answers lookups by code, so there is no way to ask for a
 * channel's full list. What can be learned is gathered a little at a time and
 * remembered:
 *   - each channel's featured stories, refreshed at most once per REFRESH_MS;
 *   - the "related" stories those link to, up to LINK_DEPTH links away,
 *     LINK_BUDGET at a time, following links only out of News Corp stories.
 * Everything seen is kept for HISTORY_MS in a compact form, so older stories
 * stay findable. After any error from Apple nothing is requested for
 * BACKOFF_MS.
 *
 * env supplies the platform parts:
 *   post(body)  -> Promise<parsed JSON>   POST to the CloudKit lookup address
 *   load(key)   -> Promise<value|undefined>
 *   save(key, value) -> Promise
 */
function makeChannelLookup(env) {
  const DAY_MS = 24 * 60 * 60 * 1000;
  const REFRESH_MS = 5 * 60 * 1000;
  const HISTORY_MS = 365 * DAY_MS;
  const BACKOFF_MS = 10 * 60 * 1000;
  const BATCH = 40;          // records per request
  const PARALLEL = 4;        // requests at once
  const MAX_ROWS = 3000;     // stories remembered per channel
  const LINK_DEPTH = 2;      // how many links away from a featured story to look
  const LINK_BUDGET = 80;    // linked stories looked up per refresh (two requests)
  const MAX_QUEUE = 600;     // linked stories waiting to be looked up, per channel
  const MAX_SKIP = 3000;     // other publishers' stories, remembered so they aren't asked for twice
  const ARCHIVE_KEY = "channelImportedArchive";
  const MAX_IMPORTED = 12000;
  let pendingImport = Promise.resolve();

  const CHANNELS = {
    'adelaidenow.com.au': 'TYPV6h6VLQ_CDBRxAMumhzw',
    'codesports.com.au': 'TiCwAQRJHT5yi9Zr6GnLMsw',
    'couriermail.com.au': 'TH_nt906ARNKE5bvjsjrsbw',
    'dailytelegraph.com.au': 'T9GFPJWBtSxeI1RtStEOjNQ',
    'heraldsun.com.au': 'TGjJdmc6zSYaP_4P28P7voQ',
    'ntnews.com.au': 'Tx0RDFg2ASae6NHhnkiCR_g',
    'theaustralian.com.au': 'TgFxs8am8R_uHkx4iqj4lTw',
    'themercury.com.au': 'TiY65jJEsQ9ig2IVLi-AZMA'
  };
  const SPORT = CHANNELS['codesports.com.au'];
  const ALL = Object.keys(CHANNELS).map((h) => CHANNELS[h]);

  // Confirmed against Apple's Article record and its publisher's shared story ID.
  const VERIFIED = { ab6dcd3ca2ead8d5b6196887cf37a568: 'ALl9y6xkBThiBKsB8NaCxUw' };

  const ARTICLE_ID = /^A[A-Za-z0-9_-]{21}[AQgw]$/;
  const ARTICLE_IDS = /A[A-Za-z0-9_-]{21}[AQgw](?![A-Za-z0-9_-])/g;
  const TAG_ID = /^T[A-Za-z0-9_-]{22}$/;
  const SELECTION_FIELDS = ['publisherSpecifiedArticleIDs', 'publisherSpecifiedArticles', 'pinnedArticles'];
  const TAG_FIELDS = ['sectionTagIDs', 'defaultSectionTagID', 'currentNonIssueBundleFeaturedArticleListID']
    .concat(SELECTION_FIELDS);
  const ARTICLE_FIELDS = ['contentURL', 'sourceChannelTagID', 'relatedArticleIDs', 'relatedArticleIDs2'];

  const pending = {};        // channel code -> refresh in flight
  let backoffUntil = null;   // loaded from storage on first use

  // --- addresses ---------------------------------------------------------

  function parse(address) {
    const m = /^https?:\/\/(?:www\.)?([^/:?#]+)(?::\d+)?([^?#]*)/i.exec(String(address || ''));
    return m ? { host: m[1].toLowerCase(), path: m[2].replace(/\/$/, '') } : null;
  }

  /* News Corp's story ID is the same on every masthead that runs the story. */
  function storyID(parsed) {
    const m = /\/news-story\/([0-9a-f]{32})$/i.exec(parsed.path);
    return m ? m[1].toLowerCase() : null;
  }

  /* What a story is remembered under: its News Corp story ID, or failing that its address. */
  function keyOf(address) {
    const parsed = parse(address);
    if (!parsed) return null;
    const story = storyID(parsed);
    return story ? 's:' + story : 'u:' + parsed.host + parsed.path;
  }

  const isNewsCorp = (key, channel) => Boolean(key) && (key.slice(0, 2) === 's:' || ALL.indexOf(channel) >= 0);

  // --- CloudKit ----------------------------------------------------------

  async function records(names, keys) {
    const ids = Array.from(new Set(names));
    const chunks = [];
    for (let i = 0; i < ids.length; i += BATCH) chunks.push(ids.slice(i, i + BATCH));
    const rows = [];
    for (let i = 0; i < chunks.length; i += PARALLEL) {
      const answers = await Promise.all(chunks.slice(i, i + PARALLEL).map((chunk) => env.post({
        records: chunk.map((recordName) => ({ recordName })),
        desiredKeys: keys
      })));
      for (const data of answers) {
        if (!data || !Array.isArray(data.records)) throw new Error('Unexpected CloudKit lookup response');
        for (const r of data.records) rows.push(r);
      }
    }
    return rows;
  }

  const field = (record, key) => record && record.fields && record.fields[key] ? record.fields[key].value : undefined;

  /* The article codes a channel and its sections are featuring right now. */
  async function featuredArticleIDs(channelId) {
    const roots = (await records([channelId], TAG_FIELDS)).filter((r) => r.recordType === 'Tag');
    if (!roots.length) throw new Error('Apple News channel record unavailable');
    const listsOf = (tags) => tags.map((t) => field(t, 'currentNonIssueBundleFeaturedArticleListID'))
      .filter((id) => typeof id === 'string' && id);
    const sectionIds = [];
    for (const root of roots) {
      for (const id of (field(root, 'sectionTagIDs') || []).concat([field(root, 'defaultSectionTagID')])) {
        if (TAG_ID.test(id || '') && id !== channelId) sectionIds.push(id);
      }
    }
    const rootLists = listsOf(roots);
    const related = sectionIds.length || rootLists.length
      ? await records(sectionIds.concat(rootLists), TAG_FIELDS.concat(['articleIDs'])) : [];
    const sections = related.filter((r) => r.recordType === 'Tag');
    const moreLists = listsOf(sections).filter((id) => rootLists.indexOf(id) < 0);
    const lists = related.filter((r) => r.recordType === 'ArticleList')
      .concat(moreLists.length ? await records(moreLists, ['articleIDs']) : []);
    const selections = [];
    for (const tag of roots.concat(sections)) for (const key of SELECTION_FIELDS) selections.push(field(tag, key));
    for (const list of lists) selections.push(field(list, 'articleIDs'));
    return Array.from(new Set(JSON.stringify(selections).match(ARTICLE_IDS) || []));
  }

  /* Article records as { id, key, channel, links }; key is null when the record is unusable. */
  async function articles(ids) {
    const out = {};
    if (!ids.length) return out;
    for (const r of await records(ids, ARTICLE_FIELDS)) {
      if (r.recordType !== 'Article' || !ARTICLE_ID.test(r.recordName || '')) continue;
      const links = (field(r, 'relatedArticleIDs') || []).concat(field(r, 'relatedArticleIDs2') || [])
        .filter((id) => ARTICLE_ID.test(id || ''));
      out[r.recordName] = {
        id: r.recordName, key: keyOf(field(r, 'contentURL')), channel: field(r, 'sourceChannelTagID'),
        links: Array.from(new Set(links))
      };
    }
    return out;
  }

  // --- one channel's catalogue --------------------------------------------
  //
  // Stored as { expires, v: 2, rows, queue, skip }:
  //   rows   [articleID, key, sourceChannel, dayLastSeen]   stories that can be matched
  //   queue  [articleID, linksAway]                         linked stories still to look up
  //   skip   [articleID, ...]                               looked up, not ours or unusable

  async function inBackoff() {
    if (backoffUntil === null) backoffUntil = Number(await env.load('channelBackoffUntil').catch(() => 0)) || 0;
    return backoffUntil > Date.now();
  }

  const today = () => Math.floor(Date.now() / DAY_MS);

  async function stored(channelId) {
    const saved = await env.load('channelCatalogue:' + channelId).catch(() => undefined);
    const oldest = today() - HISTORY_MS / DAY_MS;
    let rows = [];
    if (saved && saved.v === 2 && Array.isArray(saved.rows)) {
      rows = saved.rows.filter((r) => Array.isArray(r) && ARTICLE_ID.test(r[0] || '') && r[1] && r[3] > oldest);
    } else if (saved && Array.isArray(saved.articles)) {
      // Versions 1.1 to 1.4 kept { id, url, sourceChannelId, seen }.
      for (const old of saved.articles) {
        const key = old && keyOf(old.url);
        if (key && ARTICLE_ID.test(old.id || '')) rows.push([old.id, key, old.sourceChannelId, today()]);
      }
    }
    return {
      rows,
      queue: saved && saved.v === 2 && Array.isArray(saved.queue) ? saved.queue : [],
      skip: saved && saved.v === 2 && Array.isArray(saved.skip) ? saved.skip : [],
      expires: saved && saved.v === 2 && saved.expires || 0
    };
  }

  /*
   * A channel's remembered stories, refreshed from Apple when due.
   * Resolves to { rows, current }: current is false when a refresh was due but
   * could not be done, so a miss can't be trusted. Never rejects.
   */
  function catalogue(channelId) {
    if (pending[channelId]) return pending[channelId];
    const done = () => { delete pending[channelId]; };
    pending[channelId] = (async () => {
      const have = await stored(channelId);
      if (have.expires > Date.now()) return { rows: have.rows, current: true };
      if (await inBackoff()) return { rows: have.rows, current: false };
      try {
        const day = today();
        const known = {};                       // article code -> its row
        for (const row of have.rows) known[row[0]] = row;
        const skip = new Set(have.skip);
        let queue = have.queue.filter((q) => !known[q[0]] && !skip.has(q[0]));
        const queued = new Set(queue.map((q) => q[0]));

        // Take in looked-up articles: remember ours, note the rest, and line up what ours link to.
        const absorb = (ids, found, linksAway) => {
          for (const id of ids) {
            const a = found[id];
            if (!a || !isNewsCorp(a.key, a.channel)) { skip.add(id); continue; }
            known[id] = [id, a.key, a.channel, day];
            if (linksAway >= LINK_DEPTH) continue;
            for (const link of a.links) {
              if (known[link] || skip.has(link) || queued.has(link)) continue;
              queued.add(link);
              queue.push([link, linksAway + 1]);
            }
          }
        };

        // Featured now. Only codes not seen before are fetched.
        const featured = await featuredArticleIDs(channelId);
        const unseen = featured.filter((id) => !known[id] && !skip.has(id));
        absorb(unseen, await articles(unseen), 0);
        for (const id of featured) if (known[id]) known[id][3] = day;

        // Then a limited number of linked stories, nearest first.
        queue.sort((a, b) => a[1] - b[1]);
        const batch = queue.slice(0, LINK_BUDGET);
        queue = queue.slice(LINK_BUDGET);
        const byDepth = {};
        for (const [id, linksAway] of batch) (byDepth[linksAway] = byDepth[linksAway] || []).push(id);
        const found = await articles(batch.map((q) => q[0]));
        for (const linksAway of Object.keys(byDepth)) absorb(byDepth[linksAway], found, Number(linksAway));
        queue = queue.filter((q) => !known[q[0]] && !skip.has(q[0]));

        // Newest first, so the cap drops what was seen longest ago.
        const rows = Object.keys(known).map((id) => known[id]).sort((a, b) => b[3] - a[3]).slice(0, MAX_ROWS);
        await env.save('channelCatalogue:' + channelId, {
          v: 2, expires: Date.now() + REFRESH_MS, rows,
          queue: queue.slice(0, MAX_QUEUE), skip: Array.from(skip).slice(-MAX_SKIP)
        }).catch(() => {});
        return { rows, current: true };
      } catch (e) {
        backoffUntil = Date.now() + BACKOFF_MS;
        await env.save('channelBackoffUntil', backoffUntil).catch(() => {});
        return { rows: have.rows, current: false };
      }
    })();
    pending[channelId].then(done, done);
    return pending[channelId];
  }

  // --- matching ------------------------------------------------------------

  /* The remembered article for a story; the visited paper's own copy if there is one. */
  function match(key, own, rows) {
    let best = null;
    for (const row of rows) {
      if (row[1] !== key) continue;
      const ownCopy = Boolean(own && row[2] === own);
      if (!best || (ownCopy && !best.ownCopy)) best = { id: row[0], ownCopy };
      if (ownCopy) break;
    }
    return best;
  }

  function channelsFor(page) {
    const own = Object.prototype.hasOwnProperty.call(CHANNELS, page.host) ? CHANNELS[page.host] : undefined;
    const story = storyID(page);
    const first = [];
    if (own) first.push(own);
    if (story && /^\/sport\//i.test(page.path) && first.indexOf(SPORT) < 0) first.push(SPORT);
    // A syndicated story can be featured by a masthead other than the visited one.
    const rest = story ? ALL.filter((id) => first.indexOf(id) < 0) : [];
    return { own, story, first, rest };
  }

  /*
   * The News article for a web address: its code, null when nothing remembered
   * or featured matches, undefined when Apple couldn't be asked (try again later).
   */
  async function resolve(address, { localOnly = false } = {}) {
    const page = parse(address);
    if (!page) return null;
    const { own, story, first, rest } = channelsFor(page);
    if (story && VERIFIED[story]) return VERIFIED[story];
    const key = story ? 's:' + story : 'u:' + page.host + page.path;

    // Existing catalogue records, explicit imports and the bundled public snapshot.
    const history = first.concat(rest);
    if (story) history.push('syndicated'); // Legacy catalogue from version 1.3.
    const [remembered, imported] = await Promise.all([
      Promise.all(history.map(stored)),
      env.load(ARCHIVE_KEY).catch(() => undefined)
    ]);
    const local = [].concat(...remembered.map((s) => s.rows),
      Array.isArray(imported) ? imported : [], env.archive?.[key] ?? []);
    let best = match(key, own, local);
    if (localOnly || (!first.length && !rest.length)) return best?.id ?? null;
    if (best && (best.ownCopy || !own)) return best.id;

    let current = true;
    for (const group of [first, rest]) {
      if (!group.length) continue;
      const got = await Promise.all(group.map(catalogue));
      if (got.some((c) => !c.current)) current = false;
      const hit = match(key, own, [].concat(...got.map((c) => c.rows)));
      if (hit && (!best || (hit.ownCopy && !best.ownCopy))) best = hit;
      if (best) return best.id;
    }
    return current ? null : undefined;
  }

  /* An explicit import contains IDs and publisher URLs from a user-selected local file. */
  function importArchive(articles) {
    if (!Array.isArray(articles) || articles.length > MAX_IMPORTED) throw new Error('Invalid archive batch.');
    const next = pendingImport.catch(() => {}).then(async () => {
      const previous = await env.load(ARCHIVE_KEY);
      const rows = new Map((Array.isArray(previous) ? previous : []).map((row) => [row[0], row]));
      let imported = 0;
      for (const article of articles) {
        if (!Array.isArray(article)) continue;
        const [id, url, channel] = article;
        if (typeof id !== 'string' || !ARTICLE_ID.test(id) ||
            typeof url !== 'string' || url.length > 4096) continue;
        let parsed;
        try { parsed = new URL(url); } catch { continue; }
        if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) continue;
        const key = keyOf(parsed.href);
        if (!key) continue;
        const sourceChannel = typeof channel === 'string' && TAG_ID.test(channel) ? channel : null;
        rows.delete(id);
        rows.set(id, [id, key, sourceChannel]);
        imported++;
      }
      if (imported) await env.save(ARCHIVE_KEY, Array.from(rows.values()).slice(-MAX_IMPORTED));
      return imported;
    });
    pendingImport = next;
    return next;
  }

  /* Refreshes the channels a page belongs to, so their stories are remembered before they are needed. */
  function warm(address) {
    const page = parse(address);
    if (!page) return;
    const own = Object.prototype.hasOwnProperty.call(CHANNELS, page.host) ? CHANNELS[page.host] : undefined;
    if (!own) return;
    catalogue(own);
    if (/^\/sport(\/|$)/i.test(page.path)) catalogue(SPORT);
  }

  return { resolve, warm, importArchive };
}

const channelLookup = makeChannelLookup({
  archive: typeof OPEN_IN_NEWS_ARCHIVE === 'undefined' ? {} : OPEN_IN_NEWS_ARCHIVE,
  async post(body) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), CHANNEL_REQUEST_MS);
    try {
      const response = await fetch(CHANNEL_LOOKUP_URL, {
        method: 'POST',
        // Apple also accepts the JSON body as a simple cross-origin request.
        headers: { 'Content-Type': 'text/plain;charset=UTF-8' },
        credentials: 'omit',
        referrerPolicy: 'no-referrer',
        redirect: 'error',
        signal: controller.signal,
        body: JSON.stringify(body)
      });
      if (!response.ok) throw new Error(`CloudKit lookup: HTTP ${response.status}`);
      return await response.json();
    } finally {
      clearTimeout(timeout);
    }
  },
  load: async (key) => (await browser.storage.local.get(key))[key],
  save: (key, value) => browser.storage.local.set({ [key]: value })
});

/*
 * The News article for a web address: its code, null when no channel is
 * featuring it, undefined when Apple couldn't be asked in time. The lookup
 * carries on after the deadline, so the next visit finds what it fetched.
 */
function channelResolve(url) {
  let timeout;
  const deadline = new Promise((done) => {
    timeout = setTimeout(async () => {
      const known = await channelLookup.resolve(url, { localOnly: true }).catch(() => undefined);
      done(known ?? undefined);
    }, CHANNEL_DEADLINE_MS);
  });
  return Promise.race([channelLookup.resolve(url).catch(() => undefined), deadline])
    .finally(() => clearTimeout(timeout));
}

/* Called for every page on a site that is turned on, so stories are remembered before they are needed. */
function channelWarm(url) {
  try { channelLookup.warm(url); } catch {}
}
