const form = document.getElementById('settings');
const address = document.getElementById('address');
const token = document.getElementById('token');
const status = document.getElementById('status');

relayConfig().then((current) => {
  address.value = current?.base ?? RELAY_SUGGESTED_ADDRESS;
  token.value = current?.token ?? '';
  if (!current) status.textContent = 'Relay is off.';
  else if (current === RELAY_DEFAULT) status.textContent = 'Using the relay built into this copy.';
  else status.textContent = 'Relay is on.';
}, (error) => { status.textContent = error.message; });

/* Access to the relay's address: already held for a built-in relay, otherwise asked for. */
async function allowed(pattern) {
  try {
    if (await browser.permissions.contains({ origins: [pattern] })) return true;
  } catch {}
  return browser.permissions.request({ origins: [pattern] });
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  status.textContent = 'Testing connection\u2026';
  try {
    const { base, pattern } = relayAddress(address.value);
    if (!await allowed(pattern)) throw new Error('Grant access to the relay address to connect.');
    const config = { base, token: token.value.trim() };
    const result = await relayRequest(config, '/health', {});
    if (result?.status !== 'ready' || result.api !== 1) throw new Error('The server did not identify itself as an Apple News relay.');
    await browser.storage.local.set({ [RELAY_SETTINGS]: config });
    status.textContent = 'Relay connected. Open an article to test the search.';
  } catch (error) {
    status.textContent = error.message || 'Unable to connect to the relay.';
  }
});

document.getElementById('disable').onclick = async () => {
  await browser.storage.local.set({ [RELAY_SETTINGS]: { disabled: true } });
  address.value = RELAY_SUGGESTED_ADDRESS;
  token.value = '';
  status.textContent = 'Relay turned off.';
};
