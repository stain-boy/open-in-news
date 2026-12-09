const $ = (id) => document.getElementById(id);
const send = async (action, fields = {}) => browser.runtime.sendMessage({ action, ...fields });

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
  $('log').value = (await send('getLog')).join('\n') || 'Nothing logged yet.';
  $('log').scrollTop = $('log').scrollHeight;
};
$('copy-log').onclick = async () => {
  $('log').select();
  try { await navigator.clipboard.writeText($('log').value); } catch { document.execCommand('copy'); }
  $('copy-log').textContent = 'Copied';
};
$('clear-log').onclick = async () => { await send('clearLog'); $('log').value = ''; };

/* The version each part of the extension is running: they should all match. */
const POPUP_VERSION = '2.0.1';
async function showVersions(tab) {
  const part = async (request) => {
    try {
      const version = await request();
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
    $('versions').textContent = `Background did not respond (popup ${POPUP_VERSION}, page ${page}). Quit and reopen the browser.`;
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

  const settings = await send('siteStatus', { url: tab.url }).catch(() => null);
  if (typeof settings?.site !== 'string' || typeof settings.on !== 'boolean' ||
      typeof settings.auto !== 'boolean' || typeof settings.siteAuto !== 'boolean') {
    $('note').textContent = 'Could not load settings. Quit and reopen the browser.';
    return;
  }
  const { site, on, auto, siteAuto } = settings;
  $('site').textContent = site;
  $('site-on').checked = on;
  $('auto').checked = auto;
  $('site-auto').checked = siteAuto;
  $('site-on').disabled = false;
  $('auto').disabled = false;
  $('open').disabled = false;
  // Only matters when the site is on and automatic opening is on.
  const showSiteAuto = () => { $('site-auto').disabled = !($('site-on').checked && $('auto').checked); };
  showSiteAuto();

  $('site-on').onchange = (e) => { send('setSite', { site, on: e.target.checked }); showSiteAuto(); };
  $('auto').onchange = (e) => { send('setAuto', { on: e.target.checked }); showSiteAuto(); };
  $('site-auto').onchange = (e) => send('setSiteAuto', { site, on: e.target.checked });

  $('open').onclick = async () => {
    $('open').disabled = true;
    $('note').textContent = 'Looking it up\u2026';
    const { id, relay, error } = await send('lookup', { url: tab.url, title: tab.title });
    if (!id) {
      $('note').textContent = relay || error || (id === undefined ? 'Lookup incomplete. Try again shortly.' : 'No Apple News link found.');
      $('open').disabled = false;
      return;
    }
    // On iPhone and iPad a browser hands over to News only from a link the person taps,
    // so show that link here and on the page; a redirect just leaves applenewss: in the address bar.
    if (/iPhone|iPad|iPod/.test(navigator.userAgent) || navigator.maxTouchPoints > 0) {
      // A link inside this popup doesn't hand over either; the button on the page does.
      await browser.tabs.sendMessage(tab.id, { action: 'showPill', id }).catch(() => {});
      $('note').textContent = 'Found. Close this and tap the red \u201cOpen in News\u201d button on the page.';
      $('open').disabled = false;
      setTimeout(() => window.close(), 1200);
      return;
    }
    const { opened } = await send('open', { id });
    if (!opened) await browser.tabs.update(tab.id, { url: `applenewss:///${id}` });
    window.close();
  };
})();
