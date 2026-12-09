// Safari extensions can use the companion app's native handler.
useNativeApp = browser.runtime.getURL('').startsWith('safari-web-extension:') &&
  typeof browser.runtime.sendNativeMessage === 'function';

// Callback style: Chrome ignores a promise returned from the listener.
browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const handler = message.action === 'popupShown' ? () => settingsShown(true) : handlers[message.action];
  if (!handler) return false;
  Promise.resolve(handler(message, sender)).then(sendResponse, (e) => sendResponse({ error: String(e) }));
  return true;
});

// A new page starts with the normal icon and the popup; checkPage changes them.
browser.tabs.onUpdated.addListener((tabId, change) => {
  if (change.status !== 'loading') return;
  setTabIcon(tabId, undefined).catch(() => {});
  setTabPopup(tabId, true).catch(() => {});
});

browser.tabs.onRemoved?.addListener((tabId) => pendingHandoffs.delete(tabId));

/*
 * Shows the settings popup for a tab. If the popup doesn't report in shortly,
 * the settings open in a new tab instead. With `oneClick`, a one-click page
 * gets its popup removed again once the popup has shown.
 */
const SETTINGS_WAIT_MS = 1500;
let settingsShown = () => {};

async function showSettings(tab, { oneClick = false } = {}) {
  let resolve;
  const shown = new Promise((r) => { resolve = settingsShown = r; });
  setTimeout(() => resolve(false), SETTINGS_WAIT_MS);
  // No await before openPopup: Safari may only open it straight from the click.
  setTabPopup(tab.id, true).catch(() => {});
  browser.action.openPopup().catch(() => resolve(false));
  if (!(await shown)) await browser.tabs.create({ url: browser.runtime.getURL(`popup.html?tab=${tab.id}`) });
  if (oneClick && await opensOnClick(tab.url).catch(() => false)) await setTabPopup(tab.id, false);
}

// Only fires on a tab whose popup checkPage removed.
browser.action.onClicked.addListener(async (tab) => {
  // The site may have been turned off since checkPage.
  if (await siteIsOn(tab.url).catch(() => false)) {
    const storefront = await selectedStorefront();
    const id = wantsDailyMailAustralia(tab.url, storefront)
      ? (await lookupWithRelay(tab.url, tab.title, await willCheck(tab.url), storefront)).id
      : await lookup(tab.url, storefront);
    if (id) return openInTab(tab, id);
  }
  // The site is off, or the article can't be found now (lookup failed, or the page changed).
  return showSettings(tab);
});

// Safari passes no click modifiers, so the settings sit in the button's right-click
// menu. iOS has no such menu.
// Caught: in Chrome's service worker a throw here would stop the whole script loading.
try {
  browser.contextMenus?.removeAll().then(() =>
    browser.contextMenus.create({ id: 'settings', title: 'Settings\u2026', contexts: ['action'] })).catch((e) => console.error('Settings menu:', e));
  browser.contextMenus?.onClicked.addListener((info, tab) => {
    if (info.menuItemId === 'settings' && tab) showSettings(tab, { oneClick: true });
  });
} catch (e) {
  console.error('Settings menu:', e);
}
