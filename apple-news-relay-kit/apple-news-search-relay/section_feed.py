"""Bounded, anonymous live section-feed fallback for the Apple News relay.

The search resolver is deliberately left intact. This wrapper is consulted only
after a completed search returns not_found. It reads link metadata, not content.
"""

from collections import OrderedDict
import json
import logging
import re
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4


LOOKUP_URL = "https://api.apple-cloudkit.com/database/1/com.apple.news.public/production/public/records/lookup"
FEED_URL = "https://gateway.icloud.com/ckdatabase/api/client/query/retrieve"
CHANNELS = {
    "adelaidenow.com.au": "TYPV6h6VLQ_CDBRxAMumhzw",
    "codesports.com.au": "TiCwAQRJHT5yi9Zr6GnLMsw",
    "couriermail.com.au": "TH_nt906ARNKE5bvjsjrsbw",
    "dailytelegraph.com.au": "T9GFPJWBtSxeI1RtStEOjNQ",
    "heraldsun.com.au": "TGjJdmc6zSYaP_4P28P7voQ",
    "ntnews.com.au": "Tx0RDFg2ASae6NHhnkiCR_g",
    "theaustralian.com.au": "TgFxs8am8R_uHkx4iqj4lTw",
    "themercury.com.au": "TiY65jJEsQ9ig2IVLi-AZMA",
}
REGIONS = {
    "south-australia": ("sa", "adelaidenow.com.au"),
    "northern-territory": ("nt", "ntnews.com.au"),
    "queensland": ("qld", "couriermail.com.au"),
    "new-south-wales": ("nsw", "dailytelegraph.com.au"),
    "victoria": ("vic", "heraldsun.com.au"),
    "tasmania": ("tas", "themercury.com.au"),
}
TAG_ID = re.compile(r"T[A-Za-z0-9_-]{22}\Z")
FEED_ID = re.compile(r"T[A-Za-z0-9_-]{22}(?:#P)?\$en-AU\Z")
MAX_BYTES = 4 * 1024 * 1024
MAX_FEEDS = 6
PER_FEED = 60
FALLBACK_SECONDS = 12
TOTAL_SECONDS = 24  # Leave room inside the existing extension's 27-second timeout.
FIELDS = ("articleID", "contentURL", "title", "tagID", "order")


def _varint(number):
    if not 0 <= number < 1 << 64:
        raise ValueError("Invalid protobuf integer.")
    result = bytearray()
    while number > 127:
        result.append((number & 127) | 128)
        number >>= 7
    result.append(number)
    return bytes(result)


def _pb(field, value):
    if isinstance(value, str):
        value = value.encode()
    if isinstance(value, bytes):
        return _varint(field << 3 | 2) + _varint(len(value)) + value
    return _varint(field << 3) + _varint(value)


def _readvar(data, offset):
    number = 0
    for shift in range(0, 70, 7):
        if offset >= len(data):
            raise ValueError("Truncated protobuf integer.")
        byte = data[offset]
        offset += 1
        number |= (byte & 127) << shift
        if byte < 128:
            if number >= 1 << 64:
                break
            return number, offset
    raise ValueError("Invalid protobuf integer.")


def _wire(data):
    """Read one protobuf layer; nested messages are parsed only when needed."""
    result = {}
    offset = 0
    count = 0
    while offset < len(data):
        tag, offset = _readvar(data, offset)
        field, kind = tag >> 3, tag & 7
        count += 1
        if not field or field >= 1 << 29 or count > 10000:
            raise ValueError("Invalid or oversized protobuf message.")
        if kind == 0:
            value, offset = _readvar(data, offset)
        elif kind in (1, 2, 5):
            if kind == 2:
                length, offset = _readvar(data, offset)
            else:
                length = 8 if kind == 1 else 4
            end = offset + length
            if end > len(data):
                raise ValueError("Truncated protobuf field.")
            value, offset = data[offset:end], end
        else:
            raise ValueError("Unsupported protobuf field.")
        result.setdefault(field, []).append(value)
    return result


def _first(message, field, default=b""):
    return message.get(field, [default])[0]


def _value(value):
    if isinstance(value, list):
        return _pb(1, 15 if isinstance(value[0], str) else 17) + b"".join(_pb(11, _value(item)) for item in value)
    return _pb(1, 3) + _pb(7, value) if isinstance(value, str) else _pb(1, 7) + _pb(4, value)


def feed_request(feed_ids):
    """CloudKit's public OrderFeed metadata query, without an account token."""
    if not feed_ids or len(feed_ids) > MAX_FEEDS or any(not FEED_ID.fullmatch(item) for item in feed_ids):
        raise ValueError("Invalid section feed IDs.")
    query = _pb(1, _pb(1, "OrderFeed"))
    for name, values in (
        ("tagID", feed_ids),
        ("minOrder", [0] * len(feed_ids)),
        ("maxOrder", [(1 << 63) - 1] * len(feed_ids)),
        ("hardLimit", [PER_FEED] * len(feed_ids)),
        ("topK", [PER_FEED] * len(feed_ids)),
    ):
        # Per-feed arrays are aligned with tagID and use CloudKit's IN filter.
        predicate = _pb(1, _pb(1, name)) + _pb(2, _value(values)) + _pb(4, 3)
        query += _pb(2, predicate)
    query += _pb(5, 1)
    wanted = b"".join(_pb(1, _pb(1, name)) for name in FIELDS)
    retrieve = _pb(1, query) + _pb(3, len(feed_ids) * PER_FEED + 1) + _pb(5, wanted)
    header = (
        _pb(2, "com.apple.news.public") + _pb(3, "com.apple.news")
        + _pb(4, "10.5") + _pb(16, 1) + _pb(19, 1) + _pb(23, 2)
    )
    operation = _pb(1, str(uuid4())) + _pb(2, 220)
    message = _pb(1, header) + _pb(2, operation) + _pb(220, retrieve)
    return _varint(len(message)) + message


def feed_records(data, article_id):
    """Decode only the IDs and publisher link metadata needed for verification."""
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Empty or oversized section response.")
    offset, records, seen = 0, [], set()
    while offset < len(data):
        length, offset = _readvar(data, offset)
        end = offset + length
        if end > len(data) or not length:
            raise ValueError("Truncated section response.")
        response = _wire(data[offset:end])
        offset = end
        result = _wire(_first(response, 3))
        if _first(result, 1, 0) != 1:
            raise RuntimeError("Apple rejected the section query.")
        for payload in response.get(220, []):
            for row in _wire(payload).get(1, []):
                record = _wire(_first(_wire(row), 4))
                record_type = _first(_wire(_first(record, 3)), 1)
                if record_type != b"FeedItemAndArticle":
                    continue
                fields = {}
                for field in record.get(7, []):
                    field = _wire(field)
                    name = _first(_wire(_first(field, 1)), 1).decode("utf-8")
                    if name not in FIELDS:
                        continue
                    value = _wire(_first(field, 2))
                    if _first(value, 1, 0) == 3:
                        fields[name] = _first(value, 7).decode("utf-8")
                identifier = fields.get("articleID", "")
                if article_id.fullmatch(identifier) and identifier not in seen:
                    records.append({"id": identifier, **fields})
                    seen.add(identifier)
                    if len(records) > MAX_FEEDS * PER_FEED:
                        raise ValueError("Too many section articles.")
    return records


class SectionFeedClient:
    def __init__(self, article_id):
        self.article_id = article_id
        self.cache = OrderedDict()

    def _fetch(self, url, data, headers, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Section fallback deadline reached.")
        request = Request(url, data, headers={"User-Agent": "AppleNews/5698 Version/10.5", **headers})
        with urlopen(request, timeout=min(remaining, 6)) as response:
            chunks, size = [], 0
            while True:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Section fallback deadline reached.")
                chunk = response.read(65536)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("Oversized section response.")
                chunks.append(chunk)
        return b"".join(chunks)

    def _cached(self, key, seconds, load):
        have = self.cache.get(key)
        if have and time.monotonic() < have[0]:
            self.cache.move_to_end(key)
            return have[1]
        result = load()  # Errors are never cached as empty feed results.
        self.cache[key] = (time.monotonic() + seconds, result)
        self.cache.move_to_end(key)
        while len(self.cache) > 64:
            self.cache.popitem(last=False)
        return result

    def _tags(self, ids, deadline):
        def load():
            keys = ["name", "sectionTagIDs", "defaultSectionTagID", "feedConfiguration_143460", "sectionFeedConfiguration_143460"]
            payload = json.dumps({"records": [{"recordName": item} for item in ids], "desiredKeys": keys}).encode()
            response = json.loads(self._fetch(LOOKUP_URL, payload, {"Content-Type": "application/json"}, deadline))
            if not isinstance(response, dict) or not isinstance(response.get("records"), list):
                raise ValueError("Invalid section metadata.")
            return {
                row["recordName"]: {key: item.get("value") for key, item in row.get("fields", {}).items()}
                for row in response["records"] if row.get("recordType") == "Tag" and row.get("recordName") in ids
            }
        return self._cached(("tags", *ids), 300, load)

    def _feed_ids(self, channel, path, deadline):
        root = self._tags([channel], deadline).get(channel)
        if not root:
            return []
        configs = json.loads(root.get("sectionFeedConfiguration_143460") or "{}").get("sectionFeedConfigurations", {})
        section_ids = [item for item in (root.get("sectionTagIDs") or []) if isinstance(item, str) and TAG_ID.fullmatch(item)][:40]
        sections = self._tags(section_ids, deadline) if section_ids else {}
        # Ignore the headline/slug. Section names only narrow candidate discovery.
        parts = path.strip("/").split("/")
        parts = parts[:parts.index("news-story") - 1] if "news-story" in parts else parts[:-1]
        words = set(re.findall(r"[a-z]+", " ".join(parts).lower())) - {"news", "article", "story"}
        for segment, (abbreviation, _) in REGIONS.items():
            if segment in parts:
                words.add(abbreviation)
        if words & {"police", "courts", "court", "crime", "law"}:
            words.update(("police", "courts"))
        ranked = []
        for item in section_ids:
            name = sections.get(item, {}).get("name", "")
            overlap = words & set(re.findall(r"[a-z]+", str(name).lower()))
            if overlap:
                ranked.append((len(overlap), item))
        ranked.sort(key=lambda pair: -pair[0])
        # Two relevant sections, then the masthead's general feed; paid and free
        # metadata are separate feeds. A maximum of six feeds bounds every query.
        selected = [item for _, item in ranked[:2]]
        default = root.get("defaultSectionTagID")
        if isinstance(default, str) and default not in selected:
            selected.append(default)
        feed_ids = []
        for item in selected:
            config = configs.get(item, {})
            if item == default and not config:
                config = json.loads(root.get("feedConfiguration_143460") or "{}")
            for key in ("everythingFeedID", "paidEverythingFeedID"):
                feed = config.get(key)
                if isinstance(feed, str) and FEED_ID.fullmatch(feed) and feed not in feed_ids:
                    feed_ids.append(feed)
        return feed_ids[:MAX_FEEDS]

    def candidates(self, url, deadline):
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        own = CHANNELS.get(host)
        if not own:
            return
        channels = [own]
        for segment, (_, masthead) in REGIONS.items():
            other = CHANNELS[masthead]
            if segment in parsed.path.split("/") and other not in channels:
                # A regional path is a useful syndication hint. Try the home
                # masthead first so a cold second-channel lookup cannot use up
                # the budget before reaching the likely originating section.
                channels.insert(0, other)
                break
        for channel in channels:
            ids = self._feed_ids(channel, parsed.path, deadline)
            if not ids:
                continue
            key = ("feed", *ids)
            def load():
                headers = {
                    "Content-Type": "application/x-protobuf; messageType=RequestOperation; delimited=true",
                    "Accept": "application/x-protobuf", "X-CloudKit-ContainerId": "com.apple.news.public",
                    "X-CloudKit-BundleId": "com.apple.news", "X-CloudKit-DatabaseScope": "Public",
                    "X-CloudKit-ProtocolVersion": "client=1;comments=1;device=1;presence=1;records=1;sharing=1;subscriptions=1;users=1;",
                }
                return feed_records(self._fetch(FEED_URL, feed_request(ids), headers, deadline), self.article_id)
            yield from self._cached(key, 60, load)


class SectionFeedResolver:
    """Add a final fallback without changing the primary resolver's code or API."""
    def __init__(self, primary, *, article_url, canonical_url, story_id, article_id):
        self.primary = primary
        self.article_url = article_url
        self.canonical_url = canonical_url
        self.story_id = story_id
        self.article_id = article_id
        self.feeds = SectionFeedClient(article_id)
        self.lock = threading.Lock()

    def resolve(self, raw_url, title):
        started = time.monotonic()
        result = self.primary.resolve(raw_url, title)
        if result.get("status") != "not_found":
            return result
        deadline = min(started + TOTAL_SECONDS, time.monotonic() + FALLBACK_SECONDS)
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not self.lock.acquire(timeout=remaining):
            return result
        try:
            url = self.article_url(raw_url)
            canonical = self.canonical_url(url)
            story = self.story_id.search(urlsplit(url).path)
            for record in self.feeds.candidates(url, deadline):
                identifier, candidate = record.get("id"), record.get("contentURL")
                if not isinstance(identifier, str) or not self.article_id.fullmatch(identifier) or not isinstance(candidate, str):
                    continue
                candidate_story = self.story_id.search(urlsplit(candidate).path)
                same_story = story and candidate_story and story[1].lower() == candidate_story[1].lower()
                try:
                    same_url = self.canonical_url(candidate) == canonical
                except ValueError:
                    continue
                if same_story or same_url:
                    return {"status": "found", "appleNewsUrl": "https://apple.news/" + identifier, "publisherUrl": candidate, "title": record.get("title", ""), "match": "story_id" if same_story else "url"}
        except Exception as error:
            logging.warning("Section-feed fallback unavailable (%s); preserving search result.", type(error).__name__)
        finally:
            self.lock.release()
        return result
