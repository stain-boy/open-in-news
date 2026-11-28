const $ = (id) => document.getElementById(id);
const send = (action, fields = {}) => browser.runtime.sendMessage({ action, ...fields });

$('archive-file').onchange = async (event) => {
  const input = event.target;
  const file = input.files?.[0];
  if (!file) return;
  input.disabled = true;
  $('archive-note').textContent = 'Reading cache…';
  try {
    if (file.size > CACHE_FILE_LIMIT) throw new Error('Apple News cache file exceeds 64 MB.');
    const articles = readAppleNewsCache(await file.arrayBuffer());
    if (!articles.length) throw new Error('No article links found in this cache.');
    const result = await send('importArchive', { articles });
    if (result?.error) throw new Error(result.error);
    $('archive-note').textContent = `Imported ${result.count} article links.`;
  } catch (error) {
    $('archive-note').textContent = error.message;
  } finally {
    input.disabled = false;
    input.value = '';
  }
};
