import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

import relay
import section_feed as feeds


URL = "https://www.adelaidenow.com.au/news/south-australia/original-headline/news-story/" + "1" * 32
APPLE_ID = "A" + "b" * 21 + "A"
OTHER_ID = "A" + "c" * 21 + "g"
CHANNEL = feeds.CHANNELS["adelaidenow.com.au"]
SECTION = "T" + "s" * 22
DEFAULT = "T" + "d" * 22


def wrapped(primary):
    return feeds.SectionFeedResolver(primary, article_url=relay.article_url, canonical_url=relay.canonical_url,
                                     story_id=relay.STORY_ID, article_id=relay.ARTICLE_ID)


def candidate(**changes):
    return {"id": APPLE_ID, "contentURL": URL, "title": "Completely different Apple headline", **changes}


def envelope(rows, status=1):
    # Explicit CloudKit wire field numbers, with deliberately unrelated record
    # names. The Apple article ID comes from articleID, never the row number.
    result_rows = b""
    for fields in rows:
        record = feeds._pb(3, feeds._pb(1, "FeedItemAndArticle"))
        for name, value in fields.items():
            field = feeds._pb(1, feeds._pb(1, name)) + feeds._pb(2, feeds._pb(1, 3) + feeds._pb(7, value))
            record += feeds._pb(7, field)
        result_rows += feeds._pb(1, feeds._pb(4, record))
    message = feeds._pb(3, feeds._pb(1, status)) + feeds._pb(220, result_rows)
    return feeds._varint(len(message)) + message


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.primary = Mock()
        self.miss = {"status": "not_found"}
        self.primary.resolve.return_value = self.miss
        self.resolver = wrapped(self.primary)
        self.resolver.feeds = Mock()
        self.resolver.feeds.candidates.return_value = []

    def test_search_success_is_identical_and_never_calls_feed(self):
        found = {"status": "found", "appleNewsUrl": "https://apple.news/" + OTHER_ID, "match": "story_id"}
        self.primary.resolve.return_value = found
        self.assertIs(self.resolver.resolve(URL, "headline"), found)
        self.resolver.feeds.candidates.assert_not_called()
        self.primary.resolve.assert_called_once_with(URL, "headline")

    def test_original_search_error_is_unchanged(self):
        error = RuntimeError("Some Apple searches failed. Try again shortly.")
        self.primary.resolve.side_effect = error
        with self.assertRaises(RuntimeError) as raised:
            self.resolver.resolve(URL, "headline")
        self.assertIs(raised.exception, error)
        self.resolver.feeds.candidates.assert_not_called()

    def test_unrelated_headline_matches_exact_story(self):
        self.resolver.feeds.candidates.return_value = [candidate()]
        result = self.resolver.resolve(URL, "original headline")
        self.assertEqual(result["appleNewsUrl"], "https://apple.news/" + APPLE_ID)
        self.assertEqual(result["match"], "story_id")

    def test_same_title_wrong_story_is_rejected(self):
        self.resolver.feeds.candidates.return_value = [candidate(contentURL=URL.replace("1" * 32, "2" * 32), title="original headline")]
        self.assertIs(self.resolver.resolve(URL, "original headline"), self.miss)

    def test_cross_masthead_story_match(self):
        self.resolver.feeds.candidates.return_value = [candidate()]
        result = self.resolver.resolve(URL.replace("adelaidenow", "themercury"), "headline")
        self.assertEqual(result["match"], "story_id")

    def test_subscription_wrapper_is_unwrapped(self):
        from urllib.parse import quote
        wrapper = "https://www.adelaidenow.com.au/subscribe/news/1/?dest=" + quote(URL, safe="")
        self.resolver.feeds.candidates.return_value = [candidate()]
        self.assertEqual(self.resolver.resolve(wrapper, "headline")["status"], "found")
        self.assertEqual(self.resolver.feeds.candidates.call_args.args[0], URL)

    def test_canonical_url_match_with_tracking(self):
        url = "https://www.adelaidenow.com.au/lifestyle/original-headline"
        self.resolver.feeds.candidates.return_value = [candidate(contentURL=url + "/?utm_source=test")]
        self.assertEqual(self.resolver.resolve(url, "headline")["match"], "url")

    def test_invalid_candidate_ids_and_urls_are_rejected(self):
        self.resolver.feeds.candidates.return_value = [candidate(id="invalid"), candidate(contentURL=None), candidate(contentURL="javascript:alert(1)")]
        self.assertIs(self.resolver.resolve(URL, "headline"), self.miss)

    def test_feed_failures_preserve_completed_search_miss(self):
        for error in (TimeoutError(), ValueError(), RuntimeError(), OSError()):
            with self.subTest(error=type(error).__name__), self.assertLogs(level="WARNING"):
                self.resolver.feeds.candidates.side_effect = error
                self.assertIs(self.resolver.resolve(URL, "headline"), self.miss)
                self.assertFalse(self.resolver.lock.locked())

    def test_no_extra_work_after_existing_client_budget(self):
        with patch.object(feeds.time, "monotonic", side_effect=[0, 25, 25]):
            self.assertIs(self.resolver.resolve(URL, "headline"), self.miss)
        self.resolver.feeds.candidates.assert_not_called()


class ProtocolTests(unittest.TestCase):
    def test_link_metadata_round_trip_and_deduplication(self):
        row = {"articleID": APPLE_ID, "contentURL": URL, "title": "SA’s harvest – Christmas"}
        result = feeds.feed_records(envelope([row, row]), relay.ARTICLE_ID)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0], {"id": APPLE_ID, **row})

    def test_errors_and_truncation_are_not_clean_empty_feeds(self):
        valid = envelope([{"articleID": APPLE_ID, "contentURL": URL}])
        for data in (b"", b"\xff" * 12, valid[:-1], envelope([], status=3), valid + b"\x03\x08"):
            with self.subTest(data=data[:8]):
                with self.assertRaises((ValueError, RuntimeError)):
                    feeds.feed_records(data, relay.ARTICLE_ID)

    def test_query_uses_explicit_free_and_paid_feed_ids(self):
        ids = [SECTION + "$en-AU", SECTION + "#P$en-AU"]
        data = feeds.feed_request(ids)
        self.assertIn(b"OrderFeed", data)
        self.assertIn(ids[0].encode(), data)
        self.assertIn(ids[1].encode(), data)
        self.assertNotIn(b"headline", data)
        self.assertNotIn(b"userToken", data)
        for names in ([], ["https://untrusted.example/feed"], ids * 4):
            with self.assertRaises(ValueError):
                feeds.feed_request(names)

    def test_oversized_response_is_rejected(self):
        with self.assertRaises(ValueError):
            feeds.feed_records(b"x" * (feeds.MAX_BYTES + 1), relay.ARTICLE_ID)


class ExistingSearchTests(unittest.TestCase):
    def setUp(self):
        index = patch.object(relay, "public_index_id", return_value=None)
        index.start()
        self.addCleanup(index.stop)

    def test_public_index_still_precedes_search_and_feed(self):
        primary = relay.Resolver(Mock())
        primary.search = Mock(side_effect=AssertionError("Index already found it"))
        resolver = wrapped(primary)
        resolver.feeds.candidates = Mock()
        with patch.object(relay, "public_index_id", return_value=APPLE_ID):
            result = resolver.resolve(URL, "headline")
        self.assertEqual(result["match"], "public_index")
        primary.search.assert_not_called()
        resolver.feeds.candidates.assert_not_called()

    def test_original_phrase_sequence_is_preserved(self):
        title = "South Australian farmers deliver $5bn economic boost as record grain harvest wraps up"
        url = URL.replace("original-headline", "south-australian-farmers-deliver-5bn-economic-boost-as-record-grain-harvest-wraps-up")
        queries = relay.search_queries(title, url)
        self.assertEqual(queries[:12], [
            "south australian farmers deliver 5bn economic boost as record grain harvest wraps up",
            "south australian farmers deliver", "deliver 5bn economic boost", "record grain harvest wraps",
            "5bn economic", "economic boost", "deliver 5bn", "boost record", "farmers deliver",
            "record grain", "australian farmers", "grain harvest",
        ])
        self.assertIn("harvest", queries[12:])
        self.assertLessEqual(len(queries), 18)

    def test_real_search_resolver_hit_never_uses_fallback(self):
        primary = relay.Resolver(Mock())
        primary.search = Mock(return_value=[OTHER_ID, APPLE_ID])
        primary.records = Mock(return_value=[candidate(id=OTHER_ID, contentURL=URL.replace("1" * 32, "2" * 32)), candidate()])
        resolver = wrapped(primary)
        resolver.feeds.candidates = Mock(side_effect=AssertionError("Search already found the article"))
        self.assertEqual(resolver.resolve(URL, "headline")["appleNewsUrl"], "https://apple.news/" + APPLE_ID)
        resolver.feeds.candidates.assert_not_called()

    def test_real_search_miss_then_feed_hit(self):
        primary = relay.Resolver(Mock())
        primary.search = Mock(return_value=[])
        primary.records = Mock(return_value=[])
        resolver = wrapped(primary)
        resolver.feeds.candidates = Mock(return_value=[candidate()])
        self.assertEqual(resolver.resolve(URL, "headline")["status"], "found")
        self.assertEqual(primary.search.call_count, len(relay.search_queries("headline", URL)))
        resolver.feeds.candidates.assert_called_once()

    def test_real_search_error_still_raises_without_feed(self):
        primary = relay.Resolver(Mock())
        primary.search = Mock(side_effect=RuntimeError("upstream search error"))
        resolver = wrapped(primary)
        resolver.feeds.candidates = Mock()
        with self.assertRaisesRegex(RuntimeError, "Some Apple searches failed"):
            resolver.resolve(URL, "headline")
        resolver.feeds.candidates.assert_not_called()


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.client = feeds.SectionFeedClient(relay.ARTICLE_ID)
        configs = {
            SECTION: {"everythingFeedID": SECTION + "$en-AU", "paidEverythingFeedID": SECTION + "#P$en-AU"},
            DEFAULT: {"everythingFeedID": DEFAULT + "$en-AU", "paidEverythingFeedID": DEFAULT + "#P$en-AU"},
        }
        self.root = {"sectionTagIDs": [DEFAULT, SECTION], "defaultSectionTagID": DEFAULT,
                     "sectionFeedConfiguration_143460": json.dumps({"sectionFeedConfigurations": configs})}
        self.tags = {CHANNEL: self.root, SECTION: {"name": "SA News"}, DEFAULT: {"name": "All News"}}

    def test_sa_path_prefers_actual_sa_section_then_general_feed(self):
        self.client._tags = lambda ids, deadline: {key: self.tags[key] for key in ids}
        ids = self.client._feed_ids(CHANNEL, urlsplit_path(URL), time.monotonic() + 10)
        self.assertEqual(ids, [SECTION + "$en-AU", SECTION + "#P$en-AU", DEFAULT + "$en-AU", DEFAULT + "#P$en-AU"])

    def test_unknown_site_does_no_network_work(self):
        self.client._fetch = Mock(side_effect=AssertionError("Unexpected request"))
        self.assertEqual(list(self.client.candidates("https://example.org/article", time.monotonic() + 1)), [])
        self.client._fetch.assert_not_called()

    def test_syndicated_sa_story_checks_regional_masthead(self):
        self.client._feed_ids = Mock(return_value=[])
        list(self.client.candidates(URL.replace("adelaidenow", "themercury"), time.monotonic() + 10))
        self.assertEqual([call.args[0] for call in self.client._feed_ids.call_args_list],
                         [CHANNEL, feeds.CHANNELS["themercury.com.au"]])

    def test_cache_expiration_and_errors(self):
        load = Mock(return_value=[candidate()])
        with patch.object(feeds.time, "monotonic", return_value=1):
            first = self.client._cached("feed", 60, load)
            self.assertIs(self.client._cached("feed", 60, load), first)
        self.assertEqual(load.call_count, 1)
        with patch.object(feeds.time, "monotonic", return_value=62):
            self.client._cached("feed", 60, load)
        self.assertEqual(load.call_count, 2)
        failed = Mock(side_effect=RuntimeError())
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                self.client._cached("error", 60, failed)
        self.assertEqual(failed.call_count, 2)


class HTTPCompatibilityTests(unittest.TestCase):
    def test_existing_authenticated_protocol_with_fallback(self):
        from http.server import ThreadingHTTPServer
        from urllib.error import HTTPError
        from urllib.request import ProxyHandler, Request, build_opener
        urlopen = build_opener(ProxyHandler({})).open
        ready = threading.Event()
        servers = []
        primary = Mock()
        primary.resolve.return_value = {"status": "not_found"}
        resolver = wrapped(primary)
        resolver.feeds.candidates = Mock(return_value=[candidate()])

        def make_server(address, handler):
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            servers.append(server)
            ready.set()
            return server

        with patch.object(relay, "ThreadingHTTPServer", side_effect=make_server):
            thread = threading.Thread(target=relay.serve, args=(resolver, "test-token", 0), daemon=True)
            thread.start()
            self.assertTrue(ready.wait(2))
            base = "http://127.0.0.1:" + str(servers[0].server_port)
            def post(path, payload, token="test-token"):
                request = Request(base + path, json.dumps(payload).encode(), headers={
                    "Content-Type": "application/json", "Authorization": "Bearer " + token,
                })
                with urlopen(request, timeout=2) as response:
                    return response.status, json.load(response)
            try:
                status, health = post("/health", {})
                self.assertEqual((status, health["api"], health["version"]), (200, 1, relay.RELAY_VERSION))
                self.assertFalse(health["appleAccountRequired"])
                status, result = post("/resolve", {"url": URL, "title": "headline"})
                self.assertEqual((status, result["status"]), (200, "found"))
                self.assertEqual(result["appleNewsUrl"], "https://apple.news/" + APPLE_ID)
                with self.assertRaises(HTTPError) as error:
                    post("/resolve", {"url": URL}, token="wrong-token")
                self.assertEqual(error.exception.code, 401)
                with self.assertRaises(HTTPError) as error:
                    post("/resolve", {"url": 12})
                self.assertEqual(error.exception.code, 400)
            finally:
                servers[0].shutdown()
                servers[0].server_close()
                thread.join(2)


def urlsplit_path(url):
    from urllib.parse import urlsplit
    return urlsplit(url).path


if __name__ == "__main__":
    unittest.main()
