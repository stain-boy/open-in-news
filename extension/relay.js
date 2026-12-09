/* The search backend can change without changing this HTTP client. */
const RELAY_SETTINGS = 'appleNewsRelay';
/* A relay built into this copy of the extension. null means none: enter one under Search relay. */
const RELAY_DEFAULT = null;
/* A suggested address for the settings form. Saving it enables the relay. */
const RELAY_SUGGESTED_ADDRESS = 'https://awesomesauce.niobe.usbx.me/applenewsrelay';
const RELAY_ARTICLE = /^https:\/\/apple\.news\/(A[A-Za-z0-9_-]{21}[AQgw])$/;

function relayAddress(value) {
  const url = new URL(value.trim());
  const loopback = ['localhost', '127.0.0.1'].includes(url.hostname);
  if ((!loopback || url.protocol !== 'http:') && url.protocol !== 'https:') {
    throw new Error('Use HTTPS for a remote relay, or HTTP on this Mac.');
  }
  if (url.username || url.password || url.search || url.hash) {
    throw new Error('Use a relay base URL without credentials, query or fragment.');
  }
  return { base: url.href.replace(/\/+$/, ''), pattern: url.protocol + '//' + url.hostname + '/*' };
}

async function relayRequest(config, endpoint, payload, timeoutMs = 27000) {
  const { base } = relayAddress(config.base);
  const headers = { 'Content-Type': 'application/json' };
  if (config.token) headers.Authorization = 'Bearer ' + config.token;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(base + endpoint, {
      method: 'POST', credentials: 'omit', redirect: 'error', cache: 'no-store',
      headers,
      body: JSON.stringify(payload), signal: controller.signal
    });
    const result = await response.json().catch(() => null);
    if (!response.ok) throw new Error(result?.message ?? 'Relay returned HTTP ' + response.status + '.');
    return result;
  } finally {
    clearTimeout(timer);
  }
}

/* The relay to use: the saved one, else the built-in one; null when there is none or it is turned off. */
async function relayConfig() {
  const { [RELAY_SETTINGS]: saved } = await browser.storage.local.get(RELAY_SETTINGS);
  if (saved?.disabled) return null;
  return saved?.base ? saved : RELAY_DEFAULT;
}
