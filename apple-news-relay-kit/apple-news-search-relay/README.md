# Apple News Search Relay

This experimental Linux service accepts a publisher URL and optional headline and returns the matching Apple News link. It checks Apple's public link index and can search Apple News in the Australian storefront. It requires no Apple account sign-in and no running Mac.

It implements the relay protocol already used by Apple News Redirect v1.7.2. Apple News itself opens on your iPhone or Mac through the extension.

## Synology installation

1. Extract this folder to your NAS, for example `/volume1/docker/apple-news-search-relay`.
2. In Container Manager, create a Project using that folder and the included `compose.yaml`. Build and start the project. The initial build downloads a Rust build environment and compiles the signer, so allow several minutes.
3. Open the container's log. On its first launch it downloads about 36 MB of Apple support files. Wait for `Relay ready`. Copy the value printed after `Extension relay token`.
4. Configure a Synology HTTPS reverse proxy from a hostname reachable by your phone to `http://127.0.0.1:8765`. Use a certificate your phone trusts. The extension requires HTTPS for a remote relay.
5. In Apple News Redirect v1.7.2, open **Search relay**, enter that HTTPS base URL and the relay token, and connect.

The relay token protects your NAS endpoint. It is generated locally and is separate from Apple account authentication. It persists in `data/relay-token`. The Apple signing assets and device state also persist under `data`. No Apple password is requested.

The included container targets AMD64 Linux, including the Synology DS925+. Synology deployment and the Docker image build still require verification on the actual NAS. The Python relay and native Linux signer were exercised locally.

## Linux or seedbox

With Docker Compose installed, run this from the extracted folder:

```sh
docker compose up -d --build
docker compose logs -f
```

For hosts without Docker, build the pinned Perun source using Rust, install Python 3.10 or newer, put `perun` on PATH, then run `python3 relay.py`. `PERUN_BIN` can point to the executable. `DATA_DIR`, `PORT` and `RELAY_TOKEN` can override the local data path, listening port and generated token. The default port is 8765.

## API

Both endpoints accept POST and require `Authorization: Bearer YOUR_RELAY_TOKEN`
by default. Set the relay's environment variable `RELAY_ALLOW_TOKENLESS=1` to
accept requests without a token. This setting leaves any saved token intact.

`/health` returns `{"status":"ready","api":1}` with additional backend information.

`/resolve` accepts `{"url":"https://publisher.example/article","title":"Article headline"}`.

A match returns `{"status":"found","appleNewsUrl":"https://apple.news/A...","publisherUrl":"...","title":"...","match":"public_index"}`. Public index matches have an empty `title`. Search matches use `url` or `story_id` as their `match` value. An unsuccessful completed search returns `{"status":"not_found"}`. If the fallback search fails upstream, the relay returns HTTP 503.

The service first checks the public link index for an exact publisher URL match. URLs with meaningful query parameters, such as edition selectors, go straight to search. A public index miss or error also goes to search. The service then checks headlines and shorter keyword windows and verifies candidates against their publisher URLs or News Corp story IDs.

## Validation and limits

On 28 November 2026, a Linux test completed Apple's SAP setup and generated a signature without Apple account credentials. Apple News search returned HTTP 200 and article IDs. Searching then looking up publisher metadata recovered the three previously failing Advertiser stories discussed during development, with exact publisher story ID matches.

This establishes a working anonymous search path. It does not establish complete catalogue coverage, long-term signing reliability or compatibility with every publisher. Public endpoints and private protocol behaviour can change. An article can exist in News and still be absent from the results of the bounded queries this service tries.

## Dependencies and attribution

Request signing uses Perun by lazyeel, pinned to commit `c622ca951169fe2f801c6c3e034dd3ade366a786`. The container builds its source and includes its Apache 2.0 licence and NOTICE. Its runtime retrieves and verifies the required Apple support files directly from Apple's servers. This ZIP contains the relay source and container configuration.

- https://github.com/lazyeel/perun
- https://github.com/lbr77/sap-unicorn

The relay searches metadata and returns links. Reading subscription content takes place in the user's Apple News app.
