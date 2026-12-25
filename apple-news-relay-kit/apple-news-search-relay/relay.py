#!/usr/bin/env python3
"""Resolve publisher URLs through the public Apple News link index and search."""

import base64
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import hashlib
import hmac
import html
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import threading
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

RELAY_VERSION = Path(__file__).with_name("VERSION").read_text().strip()

SEARCH_URL = "https://news-client-search.apple.com/v1/search"
LOOKUP_URL = "https://api.apple-cloudkit.com/database/1/com.apple.news.public/production/public/records/lookup"
PUBLIC_INDEX_URL = "https://news-assets.apple.com/owl-bucket-groups/"
ARTICLE_ID = re.compile(r"A[A-Za-z0-9_-]{21}[AQgw]\Z")
STORY_ID = re.compile(r"/news-story/([a-f0-9]{24,40})(?:/|$)", re.I)
URL_UNRESERVED = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
SIGNATURE_MESSAGE = "SIGNATURE-MESSAGE"
STOP_WORDS = set("a an and are as at be been but by can for from has have how in into is it its of on or our s set t that the their this to was we what when where which who why will with would your".split())


def article_url(value):
    for _ in range(4):
        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Supply a publisher HTTP or HTTPS URL.")
        destination = parse_qs(parsed.query).get("dest", [])
        if not parsed.path.startswith("/subscribe/") or not destination:
            return value
        value = destination[0]
    raise ValueError("Too many subscription redirects.")


def canonical_url(value):
    parsed = urlsplit(article_url(value))
    host = parsed.netloc.lower().removeprefix("www.")
    tracking = {"sourcecode", "memtype", "mode", "v21", "nk", "fbclid", "gclid"}
    query = sorted((k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in tracking and not k.lower().startswith("utm_"))
    return urlunsplit(("https", host, unquote(parsed.path).rstrip("/"), urlencode(query), ""))


def public_index_url(value):
    """Use the same URL spelling as the browser extension's public index lookup."""
    parsed = urlsplit(value)
    path = re.sub(r"[^\x00-\x7f]", lambda match: quote(match[0]), parsed.path)

    def normalize_escape(match):
        character = chr(int(match[1], 16))
        return character if character in URL_UNRESERVED else match[0].upper()

    path = re.sub(r"%([a-fA-F0-9]{2})", normalize_escape, path).removesuffix("/")
    return urlunsplit((parsed.scheme, parsed.netloc.lower(), path, "", ""))


def read_varint(data, offset):
    number = 0
    for shift in range(0, 64, 7):
        if offset >= len(data):
            break
        byte = data[offset]
        offset += 1
        number |= (byte & 0x7f) << shift
        if byte < 0x80:
            return number, offset
    raise ValueError("Invalid public index integer.")


def protobuf_fields(data):
    offset = 0
    while offset < len(data):
        key, offset = read_varint(data, offset)
        field, wire_type = divmod(key, 8)
        if not field:
            raise ValueError("Invalid public index field.")
        if wire_type == 0:
            value, offset = read_varint(data, offset)
            yield field, value
            continue
        if wire_type == 2:
            length, offset = read_varint(data, offset)
        elif wire_type in (1, 5):
            length = 8 if wire_type == 1 else 4
        else:
            raise ValueError("Unsupported public index field.")
        end = offset + length
        if end > len(data):
            raise ValueError("Truncated public index field.")
        yield field, data[offset:end]
        offset = end


def fetch_public_index(path, limit):
    with urlopen(PUBLIC_INDEX_URL + path, timeout=3) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Apple returned an oversized public index response.")
    return data


@lru_cache(maxsize=2)
def public_index_config(_refresh_window):
    # The refresh window keeps the current bucket group cached for up to five minutes.
    data = fetch_public_index("currentBucketGroupConfig", 4096)
    config = dict(protobuf_fields(data)).get(1)
    if not isinstance(config, bytes):
        raise ValueError("Missing public index configuration.")
    fields = dict(protobuf_fields(config))
    group, buckets, hash_length = (fields.get(field) for field in (1, 2, 3))
    if not all(isinstance(value, int) and value > 0 for value in (group, buckets, hash_length)) or hash_length > 32:
        raise ValueError("Invalid public index configuration.")
    return group, buckets, hash_length


def public_index_id(url):
    group, buckets, hash_length = public_index_config(int(time.monotonic() // 300))
    digest = hashlib.sha256(url.encode()).digest()[:hash_length]
    bucket = int.from_bytes(digest, "little") % buckets
    data = fetch_public_index(f"{group}/index/{bucket}", 2 * 1024 * 1024)
    for field, entry in protobuf_fields(data):
        if field != 2 or not isinstance(entry, bytes):
            continue
        fields = dict(protobuf_fields(entry))
        record = fields.get(2)
        if fields.get(1) != digest or not isinstance(record, bytes):
            continue
        article = dict(protobuf_fields(record)).get(1)
        if isinstance(article, bytes):
            article_id = article.decode("ascii")
            if ARTICLE_ID.fullmatch(article_id):
                return article_id
    return None


def search_queries(title, url):
    parts = urlsplit(url).path.strip("/").split("/")
    slug = parts[parts.index("news-story") - 1] if "news-story" in parts and parts.index("news-story") else parts[-1]
    sources = [html.unescape(title), unquote(slug).replace("-", " ")]
    queries = []
    keyword_lists = []
    for source in sources:
        words = re.findall(r"[a-z0-9]+", source.lower())
        if not words:
            continue
        queries.append(" ".join(words[:35]))
        keywords = [word for word in words if word.lower() not in STOP_WORDS and len(word) > 2]
        if keywords and keywords not in keyword_lists:
            keyword_lists.append(keywords)
    for keywords in keyword_lists:
        if len(keywords) > 4:
            queries.append(" ".join(keywords[:4]))
            start = max(0, len(keywords) // 2 - 2)
            queries.append(" ".join(keywords[start:start + 4]))
            queries.append(" ".join(keywords[-4:]))
        middle = (len(keywords) - 1) / 2
        positions = sorted(range(len(keywords) - 1), key=lambda i: abs(i + 0.5 - middle))
        queries.extend(" ".join(keywords[i:i + 2]) for i in positions)
    phrases = list(dict.fromkeys(q for q in queries if q))[:12]
    # Broad terms only discover candidates; exact URL/story-ID checks select them.
    keywords = dict.fromkeys(word for words in keyword_lists for word in words if len(word) >= 5)
    singles = sorted(keywords, key=len, reverse=True)[:6]
    return phrases + [word for word in singles if word not in phrases]


def request_json(url, headers=None, payload=None):
    request_headers = {"Accept": "application/json", "User-Agent": "AppleNews/5698 Version/10.5", "Accept-Language": "en-AU"}
    request_headers.update(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        request_headers["Content-Type"] = "application/json"
    with urlopen(Request(url, data=data, headers=request_headers), timeout=15) as response:
        body = response.read(4 * 1024 * 1024 + 1)
    if len(body) > 4 * 1024 * 1024:
        raise RuntimeError("Apple returned an oversized response.")
    return json.loads(body)


class Signer:
    def __init__(self, binary):
        self.binary = binary
        self.lock = threading.Lock()
        self.signature = None
        self.created = 0

    def headers(self, rejected=None):
        with self.lock:
            expired = time.monotonic() - self.created > 1800
            if self.signature is None or expired or self.signature == rejected:
                digest = hashlib.sha1(SIGNATURE_MESSAGE.encode()).hexdigest()
                result = subprocess.run(
                    [self.binary, "sap", "--sign", digest],
                    capture_output=True, text=True, timeout=90,
                )
                match = re.search(r"\[sap\] signature: ([0-9a-f]+)", result.stdout)
                if result.returncode or not match:
                    raise RuntimeError("The SAP signer failed. Check outbound access to Apple's servers and the persistent data directory.")
                self.signature = base64.b64encode(bytes.fromhex(match[1])).decode()
                self.created = time.monotonic()
            return {"X-Apple-ActionSignature": self.signature, "X-SIGNATURE-MESSAGE": SIGNATURE_MESSAGE}


class Resolver:
    def __init__(self, signer):
        self.signer = signer

    def search(self, query):
        params = {"query": query, "storefrontID": "143460", "deviceLanguage": "en-AU", "keyboardLanguage": "en-AU", "newsPlusUser": "false"}
        url = SEARCH_URL + "?" + urlencode(params)
        headers = self.signer.headers()
        try:
            result = request_json(url, headers)
        except HTTPError as error:
            if error.code != 401:
                raise
            result = request_json(url, self.signer.headers(rejected=headers["X-Apple-ActionSignature"]))
        if not isinstance(result.get("searchResult"), dict):
            raise RuntimeError("Apple returned an unrecognised search response.")
        return list(dict.fromkeys(
            row["id"]
            for group in result["searchResult"].get("resultGroupsList", [])
            for row in group.get("searchResults", [])
            if row.get("resultType") == "Article" and ARTICLE_ID.fullmatch(row.get("id", ""))
        ))[:40]

    def records(self, ids):
        articles = []
        for offset in range(0, len(ids), 40):
            payload = {"records": [{"recordName": item} for item in ids[offset:offset + 40]], "desiredKeys": ["title", "contentURL"]}
            response = request_json(LOOKUP_URL, payload=payload)
            if not isinstance(response.get("records"), list):
                raise RuntimeError("Apple returned an unrecognised article lookup response.")
            for record in response["records"]:
                if record.get("recordType") == "Article" and ARTICLE_ID.fullmatch(record.get("recordName", "")):
                    fields = {key: value.get("value") for key, value in record.get("fields", {}).items()}
                    articles.append({"id": record["recordName"], **fields})
        return articles

    def resolve(self, raw_url, title):
        url = article_url(raw_url)
        canonical = canonical_url(url)
        # The index drops the query string, which may select an edition or story.
        if not urlsplit(canonical).query:
            try:
                indexed_url = public_index_url(url)
                article_id = public_index_id(indexed_url)
            except (OSError, ValueError, HTTPException):
                article_id = None
            if article_id:
                return {
                    "status": "found",
                    "appleNewsUrl": "https://apple.news/" + article_id,
                    "publisherUrl": indexed_url,
                    "title": "",
                    "match": "public_index",
                }
        story = STORY_ID.search(urlsplit(url).path)
        queries = search_queries(title, url)
        if not queries:
            raise ValueError("Supply an article headline or an article URL containing words.")
        seen = set()
        failures = 0
        with ThreadPoolExecutor(max_workers=3) as pool:
            for offset in range(0, len(queries), 3):
                futures = [pool.submit(self.search, query) for query in queries[offset:offset + 3]]
                ids = []
                for future in futures:
                    try:
                        ids.extend(future.result())
                    except Exception:
                        failures += 1
                fresh = [item for item in dict.fromkeys(ids) if item not in seen]
                seen.update(fresh)
                for record in self.records(fresh):
                    candidate = record.get("contentURL")
                    if not isinstance(candidate, str):
                        continue
                    candidate_story = STORY_ID.search(urlsplit(candidate).path)
                    same_story = story and candidate_story and story[1].lower() == candidate_story[1].lower()
                    try:
                        same_url = canonical_url(candidate) == canonical
                    except ValueError:
                        continue
                    if same_story or same_url:
                        return {"status": "found", "appleNewsUrl": "https://apple.news/" + record["id"], "publisherUrl": candidate, "title": record.get("title", ""), "match": "story_id" if same_story else "url"}
        if failures:
            raise RuntimeError("Some Apple searches failed. Try again shortly.")
        return {"status": "not_found"}


def relay_token(directory):
    if os.environ.get("RELAY_ALLOW_TOKENLESS") == "1":
        return None
    configured = os.environ.get("RELAY_TOKEN", "").strip()
    if configured:
        return configured
    path = directory / "relay-token"
    try:
        with open(path, "x", opener=lambda name, flags: os.open(name, flags, 0o600)) as output:
            output.write(secrets.token_urlsafe(32))
    except FileExistsError:
        pass
    token = path.read_text().strip()
    if not token:
        raise RuntimeError("The relay token file is empty.")
    return token


def serve(resolver, token, port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, payload):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
            self.end_headers()

        def do_POST(self):
            if token is not None and not hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + token):
                self.reply(401, {"message": "Incorrect relay token."})
                return
            if self.path == "/health":
                self.reply(200, {"status": "ready", "api": 1, "backend": "linux-sap", "version": RELAY_VERSION, "appleAccountRequired": False})
                return
            if self.path != "/resolve":
                self.reply(404, {"message": "Unknown endpoint."})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    raise ValueError("Supply a JSON request smaller than 16 KB.")
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("Supply a JSON object.")
                url, title = payload.get("url"), payload.get("title", "")
                if not isinstance(url, str) or len(url) > 8192 or not isinstance(title, str) or len(title) > 1000:
                    raise ValueError("Supply a valid URL and headline.")
                self.reply(200, resolver.resolve(url, title))
            except (ValueError, TypeError) as error:
                self.reply(400, {"message": str(error)})
            except Exception:
                self.reply(503, {"message": "Apple News lookup failed. Try again shortly."})

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    data_dir = Path(os.environ.get("DATA_DIR", "./data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("PERUN_SAP_DIR", str(data_dir.resolve() / "sap"))
    os.environ.setdefault("XDG_STATE_HOME", str(data_dir.resolve() / "state"))
    token = relay_token(data_dir)
    signer = Signer(os.environ.get("PERUN_BIN", "perun"))
    print("Initialising anonymous Apple request signing. First launch downloads about 36 MB.", flush=True)
    signer.headers()
    port = int(os.environ.get("PORT", "8765"))
    print(f"Relay ready on port {port}. Apple account sign-in is not required.", flush=True)
    if token is None:
        print("Relay requests do not require a token.", flush=True)
    else:
        print(f"Extension relay token: {token}", flush=True)
    resolver = Resolver(signer)
    if os.environ.get("SECTION_FEED_FALLBACK", "1").lower() not in ("0", "false", "off"):
        from section_feed import SectionFeedResolver
        resolver = SectionFeedResolver(resolver, article_url=article_url, canonical_url=canonical_url, story_id=STORY_ID, article_id=ARTICLE_ID)
    serve(resolver, token, port)
