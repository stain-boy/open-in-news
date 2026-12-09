const $ = (id) => document.getElementById(id);
const send = async (action, fields = {}) => browser.runtime.sendMessage({ action, ...fields });
let usePopupLookup = false;

async function request(action, fields = {}) {
  const reply = await (usePopupLookup ? handlers[action](fields) : send(action, fields));
  if (reply?.error) throw new Error(reply.error);
  return reply;
}

async function lookupArticle(article) {
  if (!usePopupLookup) {
    const reply = await request('lookup', article).catch(() => null);
    if (reply) return reply;
    usePopupLookup = true;
  }
  return request('lookup', article);
}

// An external link can leave Orion's background process unable to reply.
async function waitForReply(sendRequest) {
  let timer;
  try {
    return await Promise.race([sendRequest(), new Promise((resolve) => { timer = setTimeout(resolve, 1800); })]);
  } catch {
    return undefined;
  } finally {
    clearTimeout(timer);
  }
}

function validSettings(settings) {
  return typeof settings?.site === 'string' && typeof settings.on === 'boolean' &&
    typeof settings.auto === 'boolean' && typeof settings.siteAuto === 'boolean';
}

$('relay').onclick = async () => {
  await browser.tabs.create({ url: browser.runtime.getURL('relay-settings.html') });
  window.close();
};

$('archive').onclick = async () => {
  await browser.tabs.create({ url: browser.runtime.getURL('archive-import.html') });
  window.close();
};

$('show-log').onclick = async () => {
  $('log-box').hidden = false;
  try {
    $('log').value = (await request('getLog')).join('\n') || 'Nothing logged yet.';
  } catch {
    $('log').value = 'Could not load the log.';
  }
  $('log').scrollTop = $('log').scrollHeight;
};
$('copy-log').onclick = async () => {
  $('log').select();
  try { await navigator.clipboard.writeText($('log').value); } catch { document.execCommand('copy'); }
  $('copy-log').textContent = 'Copied';
};
$('clear-log').onclick = async () => {
  try {
    await request('clearLog');
    $('log').value = '';
  } catch {
    $('log').value = 'Could not clear the log.';
  }
};

/* The version each part of the extension is running: they should all match. */
const POPUP_VERSION = '2.0.6';
async function showVersions(tab) {
  const part = async (request) => {
    try {
      const version = await waitForReply(request);
      return typeof version === 'string' ? version : 'none';
    } catch {
      return 'none';
    }
  };
  const [background, page] = await Promise.all([
    part(() => send('version')),
    tab ? part(() => browser.tabs.sendMessage(tab.id, { action: 'version' })) : 'none'
  ]);
  if (background === 'none') {
    $('versions').textContent = `Background did not respond (popup ${POPUP_VERSION}, page ${page}). Automatic opening may be unavailable.`;
    return;
  }
  // A page opened before the extension was installed has no page script yet: that isn't a mismatch.
  const same = background === POPUP_VERSION && (page === 'none' || page === POPUP_VERSION);
  $('versions').textContent = same ? `Version ${POPUP_VERSION}`
    : `Parts differ (popup ${POPUP_VERSION}, background ${background}, page ${page}). Delete the extension, quit the browser and install it again.`;
}

(async () => {
  send('popupShown').catch(() => {});
  // Opened in a tab of its own (see showSettings), the page names the tab it is for.
  const forTab = new URLSearchParams(location.search).get('tab');
  // A closed tab leaves `tab` empty, which shows "Open a web page first."
  const tab = forTab ? await browser.tabs.get(Number(forTab)).catch(() => null) : (await browser.tabs.query({ active: true, currentWindow: true }))[0];
  showVersions(tab);
  if (!/^https?:/.test(tab?.url ?? '')) {
    $('open').disabled = true;
    $('note').textContent = 'Open a web page first.';
    document.querySelectorAll('.row').forEach((row) => row.hidden = true);
    return;
  }

  const article = { url: tab.url, title: tab.title };
  let settings = await waitForReply(() => send('siteStatus', article));
  if (!validSettings(settings)) {
    usePopupLookup = true;
    settings = await request('siteStatus', article).catch(() => null);
  }
  if (!validSettings(settings)) {
    $('note').textContent = 'Could not load settings. Quit and reopen the browser.';
    return;
  }
  if (usePopupLookup) $('note').textContent = 'Use Open in News to look up this article manually.';
  const { site, on, auto, siteAuto } = settings;
  $('site').textContent = site;
  $('site-on').checked = on;
  $('auto').checked = auto;
  $('site-auto').checked = siteAuto;
  $('site-on').disabled = false;
  $('auto').disabled = false;
  $('open').disabled = false;
  const edition = $('edition');
  browser.storage.local.get(OWL_EDITION_SETTING).then((stored) => {
    const saved = stored[OWL_EDITION_SETTING];
    let currentEdition = Object.hasOwn(OWL_STOREFRONTS, saved) ? saved : 'auto';
    edition.value = currentEdition;
    edition.disabled = false;
    edition.onchange = async () => {
      edition.disabled = true;
      try {
        await browser.storage.local.set({ [OWL_EDITION_SETTING]: edition.value });
        currentEdition = edition.value;
      } catch {
        edition.value = currentEdition;
        $('note').textContent = 'Could not save the Apple News edition.';
      } finally {
        edition.disabled = false;
      }
    };
  }, () => {});
  // Only matters when the site is on and automatic opening is on.
  const showSiteAuto = () => { $('site-auto').disabled = !($('site-on').checked && $('auto').checked); };
  showSiteAuto();

  const save = (action) => async ({ target }) => {
    const on = target.checked;
    target.disabled = true;
    try {
      await request(action, { site, on });
    } catch {
      target.checked = !on;
      $('note').textContent = 'Could not save this setting.';
    } finally {
      target.disabled = false;
      showSiteAuto();
    }
  };
  $('site-on').onchange = save('setSite');
  $('auto').onchange = save('setAuto');
  $('site-auto').onchange = save('setSiteAuto');

  $('open').onclick = async () => {
    $('open').disabled = true;
    $('note').textContent = 'Looking it up\u2026';
    const { id, relay, error } = await lookupArticle(article)
      .catch(() => ({ error: 'Could not complete the lookup. Try again shortly.' }));
    if (!id) {
      $('note').textContent = relay || error || (id === undefined ? 'Lookup incomplete. Try again shortly.' : 'No Apple News link found.');
      $('open').disabled = false;
      return;
    }
    // On iPhone and iPad a browser hands over to News only from a link the person taps,
    // so show that link here and on the page; a redirect just leaves applenewss: in the address bar.
    if (/iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.maxTouchPoints > 0) {
      // A link inside this popup doesn't hand over either; the button on the page does.
      const shown = await waitForReply(() => browser.tabs.sendMessage(tab.id, { action: 'showPill', id }));
      if (!shown) {
        const link = document.createElement('a');
        link.href = `https://apple.news/${encodeURIComponent(id)}`;
        link.textContent = 'Open the Apple News link';
        link.target = '_blank';
        link.rel = 'noopener';
        $('note').replaceChildren(link);
        $('open').disabled = false;
        return;
      }
      $('note').textContent = 'Found. Close this and tap the red \u201cOpen in News\u201d button on the page.';
      $('open').disabled = false;
      setTimeout(() => window.close(), 1200);
      return;
    }
    try {
      const { opened } = await request('open', { id });
      if (!opened) await browser.tabs.update(tab.id, { url: `applenewss:///${id}` });
      window.close();
    } catch {
      $('note').textContent = 'Could not open Apple News.';
      $('open').disabled = false;
    }
  };
})();
