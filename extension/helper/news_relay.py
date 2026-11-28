#!/usr/bin/env python3
"""Apple News resolution API with a replaceable headline-search backend."""

import argparse
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

LOOKUP = 'https://api.apple-cloudkit.com/database/1/com.apple.news.public/production/public/records/lookup'
APPLE_LINK = re.compile(r'https://apple\.news/(A[A-Za-z0-9_-]{21}[AQgw])')
STORY_ID = re.compile(r'/news-story/([a-f0-9]{32})$', re.I)
NEWS_CORP = {
    'adelaidenow.com.au', 'cairnspost.com.au', 'codesports.com.au', 'couriermail.com.au',
    'dailytelegraph.com.au', 'geelongadvertiser.com.au', 'goldcoastbulletin.com.au',
    'heraldsun.com.au', 'news.com.au', 'ntnews.com.au', 'theaustralian.com.au',
    'thechronicle.com.au', 'themercury.com.au', 'townsvillebulletin.com.au',
    'weeklytimesnow.com.au',
}


class SearchError(Exception):
    pass


def page_key(url):
    if not isinstance(url, str) or len(url) > 4096:
        raise ValueError('Supply a valid publisher URL.')
    for _ in range(2):
        parsed = urlsplit(url)
        if parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError('Supply a valid publisher URL.')
        if not parsed.path.startswith('/subscribe/'):
            break
        url = parse_qs(parsed.query).get('dest', [url])[0]
    else:
        raise ValueError('Supply the original publisher URL.')
    path = parsed.path.rstrip('/')
    # Decode unreserved ASCII only so escaped slashes keep their meaning.
    def unescape(match):
        char = chr(int(match[0][1:], 16))
        return char if re.fullmatch(r'[A-Za-z0-9._~-]', char) else match[0].upper()
    return parsed.hostname.removeprefix('www.'), re.sub(r'%[0-9a-fA-F]{2}', unescape, path)


def same_article(first, second):
    if first == second:
        return True
    if first[0] in NEWS_CORP and second[0] in NEWS_CORP:
        a, b = STORY_ID.search(first[1]), STORY_ID.search(second[1])
        return bool(a and b and a[1].lower() == b[1].lower())
    return False


def verify_links(publisher_url, links):
    original = page_key(publisher_url)
    matches = [APPLE_LINK.fullmatch(link) for link in links[:12] if isinstance(link, str)]
    ids = list(dict.fromkeys(match[1] for match in matches if match))
    if not ids:
        return None
    body = {'records': [{'recordName': name} for name in ids], 'desiredKeys': ['contentURL']}
    request = Request(LOOKUP, json.dumps(body).encode(),
                      headers={'Content-Type': 'text/plain;charset=UTF-8'})
    with urlopen(request, timeout=8) as response:
        records = json.load(response)['records']
    urls = {row['recordName']: row.get('fields', {}).get('contentURL', {}).get('value')
            for row in records if row.get('recordType') == 'Article' and not row.get('deleted')}
    hits = []
    for name in ids:
        candidate = urls.get(name)
        if not candidate:
            continue
        try:
            key = page_key(candidate)
        except ValueError:
            continue
        if same_article(original, key):
            hits.append((key == original, name, candidate))
    if not hits:
        return None
    _, name, candidate = max(hits, key=lambda hit: hit[0])
    return {'status': 'found', 'appleNewsUrl': f'https://apple.news/{name}', 'publisherUrl': candidate}


def resolve(backend, item, diagnose=False):
    if not isinstance(item, dict):
        raise ValueError('Supply a publisher URL and headline.')
    url, title = item.get('url'), item.get('title')
    page_key(url)
    if not isinstance(title, str) or not 5 <= len(title.strip()) <= 300:
        raise ValueError('Supply a headline of 5 to 300 characters.')
    try:
        env = os.environ.copy()
        if diagnose:
            env['NEWS_RELAY_DIAGNOSTICS'] = '1'
        process = subprocess.run([backend], input=json.dumps({'url': url, 'title': title.strip()}),
                                 text=True, capture_output=True, timeout=18, env=env)
        if diagnose and process.stderr:
            print(process.stderr.rstrip(), file=sys.stderr)
        if process.returncode:
            lines = process.stderr.strip().splitlines()
            raise SearchError(lines[-1][:240] if lines else 'News search backend failed.')
        result = json.loads(process.stdout)
    except subprocess.TimeoutExpired as exc:
        if diagnose and exc.stderr:
            details = exc.stderr.decode(errors='replace') if isinstance(exc.stderr, bytes) else exc.stderr
            print(details.rstrip(), file=sys.stderr)
        raise SearchError('News search backend timed out.') from exc
    except (OSError, ValueError) as exc:
        raise SearchError('News search backend failed.') from exc
    if not isinstance(result, dict) or not isinstance(result.get('links'), list):
        raise SearchError('News search backend returned an invalid response.')
    try:
        match = verify_links(url, result['links'])
    except (OSError, ValueError, KeyError) as exc:
        raise SearchError('Apple News link verification is unavailable.') from exc
    if diagnose:
        outcome = 'Apple confirmed the publisher URL or story ID.' if match else 'No candidate matched the publisher URL or story ID.'
        print(f'Link verification: {len(result["links"])} candidate(s). {outcome}', file=sys.stderr)
    return match or {'status': 'not_found'}


def serve(args, backend):
    token_file = Path(args.token_file).expanduser()
    token_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, 'w') as file:
            file.write(secrets.token_urlsafe(32) + '\n')
    token = token_file.read_text().strip().encode()
    if len(token) < 24:
        raise ValueError('Use a relay token of at least 24 characters.')
    busy = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, data):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

        def do_POST(self):
            if self.path not in {'/resolve', '/health'}:
                return self.reply(404, {'status': 'error', 'message': 'Unknown endpoint.'})
            auth = self.headers.get('Authorization', '').encode()
            if not hmac.compare_digest(auth, b'Bearer ' + token):
                return self.reply(401, {'status': 'error', 'message': 'Relay token rejected.'})
            if self.path == '/health':
                return self.reply(200, {'status': 'ready', 'api': 1})
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 1 <= size <= 8192:
                    raise ValueError('Invalid request size.')
                self.connection.settimeout(5)
                item = json.loads(self.rfile.read(size))
            except (OSError, ValueError, RecursionError) as exc:
                return self.reply(400, {'status': 'error', 'message': str(exc)[:120]})
            if not busy.acquire(blocking=False):
                return self.reply(503, {'status': 'error', 'message': 'News is already searching.'})
            try:
                try:
                    result = resolve(backend, item, args.diagnose)
                except ValueError as exc:
                    return self.reply(400, {'status': 'error', 'message': str(exc)})
                except SearchError as exc:
                    return self.reply(502, {'status': 'error', 'message': str(exc)})
                return self.reply(200, result)
            finally:
                busy.release()

    with ThreadingHTTPServer((args.bind, args.port), Handler) as server:
        print(f'Relay listening on http://{args.bind}:{args.port}\nToken file: {token_file}', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend', default=str(Path(__file__).resolve().with_name('news_search')))
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--port', default=8765, type=int)
    parser.add_argument('--token-file', default='~/.config/apple-news-redirect/token')
    parser.add_argument('--diagnose', action='store_true', help='Print News search stages in Terminal.')
    parser.add_argument('--test', nargs=2, metavar=('PUBLISHER_URL', 'HEADLINE'))
    args = parser.parse_args()
    backend = str(Path(args.backend).expanduser().resolve())
    try:
        if not os.path.isfile(backend) or not os.access(backend, os.X_OK):
            raise ValueError('Search backend is missing. Build the Mac helper or pass --backend.')
        if args.test:
            print(json.dumps(resolve(backend, dict(zip(('url', 'title'), args.test)), args.diagnose), indent=2))
        else:
            serve(args, backend)
    except (OSError, SearchError, ValueError) as exc:
        parser.exit(1, f'{exc}\n')
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
