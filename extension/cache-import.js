/* Parse the Apple News article-record-source format sampled on macOS. */
const CACHE_FILE_LIMIT = 64 * 1024 * 1024;
const CACHE_ARTICLE_ID = /^A[A-Za-z0-9_-]{21}[AQgw]$/;
const cacheDecoder = new TextDecoder('utf-8', { fatal: true });

function* cacheFields(bytes) {
  let position = 0;
  function varint() {
    let value = 0;
    for (let shift = 0; shift < 70 && position < bytes.length; shift += 7) {
      const next = bytes[position++];
      value += (next & 127) * 2 ** shift;
      if (next < 128) return value;
    }
    throw new Error('Truncated Apple News cache record.');
  }
  while (position < bytes.length) {
    const key = varint();
    const field = Math.floor(key / 8);
    const wire = key % 8;
    if (!Number.isSafeInteger(key) || !field) throw new Error('Unrecognised Apple News cache field.');
    if (wire === 0) {
      varint();
    } else if (wire === 1 || wire === 5) {
      position += wire === 1 ? 8 : 4;
      if (position > bytes.length) throw new Error('Truncated Apple News cache record.');
    } else if (wire === 2) {
      const size = varint();
      if (!Number.isSafeInteger(size) || size > bytes.length - position) {
        throw new Error('Truncated Apple News cache record.');
      }
      const start = position;
      position += size;
      yield [field, bytes.subarray(start, position)];
    } else {
      throw new Error('Unrecognised Apple News cache field.');
    }
  }
}

function readAppleNewsCache(buffer) {
  const bytes = new Uint8Array(buffer);
  if (bytes.length > CACHE_FILE_LIMIT) throw new Error('Apple News cache file exceeds 64 MB.');
  if (bytes[0] !== 0 || bytes[1] !== 7) throw new Error('Select a supported article-record-source file.');
  const articles = [];
  for (const [field, entry] of cacheFields(bytes.subarray(2))) {
    if (field !== 2 || entry[0] !== 2 || entry.length < 2 + entry[1]) continue;
    for (const [kind, message] of cacheFields(entry.subarray(2 + entry[1]))) {
      if (kind !== 7) continue;
      const parts = new Map(cacheFields(message));
      let id, url, channel;
      try {
        id = cacheDecoder.decode(parts.get(2));
        url = cacheDecoder.decode(parts.get(15));
        channel = cacheDecoder.decode(parts.get(5));
      } catch {
        continue;
      }
      if (CACHE_ARTICLE_ID.test(id) && /^https?:\/\//i.test(url)) articles.push([id, url, channel]);
    }
  }
  return articles;
}
