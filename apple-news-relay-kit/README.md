# Apple News search relay: install kit

This kit sets up the small server that the "Apple News Redirect" browser extension asks
when it can't find a story any other way. You give it a publisher's article address; it
searches Apple News and returns the matching Apple News link. The article itself is then
read in your own News app under your own News+ subscription.

## What is in the kit

| File | What it is |
|---|---|
| `install.sh` | Installs and starts the relay for one user on Linux. No root needed. |
| `uninstall.sh` | Stops it and removes its service. Deletes no folders. |
| `apple-news-search-relay/` | The relay, with its own README and Docker files. |
| `proxy/` | Reverse-proxy examples: plain nginx, Ultra.cc nginx, Caddy. |

## Read this first

- **Relay use is optional.** Open in News+ suggests a hosted relay that accepts
  requests without a token. It starts off until you enable it in Search relay
  settings. The search interface is undocumented and may change without notice.
- **Self-hosted relays require a token by default.** Share the token privately
  with people you want to grant access. If you enable tokenless mode, anyone who
  can reach your relay URL can use it.
- **Everyone needs their own News+.** The relay finds links. It doesn't unlock anything.
- **Check your host's rules.** Some seedbox providers restrict running your own services.
- **It only needs outbound HTTPS.** No Apple account, no sign-in, no Mac.

## What you need

- Linux on x86_64 (a 64-bit Intel or AMD machine). ARM boxes are untested.
- Python 3.10 or newer, `git`, `curl` and a C compiler (`cc`, from gcc or build-essential).
- About 1.5 GB of disk while building, about 700 MB afterwards (most of it Rust).
- A way to serve HTTPS from that machine to your phone. The extension refuses plain HTTP
  for anything that isn't on the same computer.

## Option A: Linux box or seedbox, no root

1. Copy this whole folder to the machine. From your own computer:

   ```sh
   scp -r apple-news-relay-kit you@your-server:~/
   ```

2. Log in and run the installer:

   ```sh
   cd ~/apple-news-relay-kit
   ./install.sh
   ```

   It checks the machine, copies the relay to `~/apple-news-relay`, limits it to
   listening on the machine itself, installs Rust for your user if it is missing (it
   asks first), builds the signer, creates a service, starts it and waits until the
   relay answers. The first build takes a few minutes. The first start downloads about
   36 MB from Apple.

3. When it prints "Done", the relay is running on `http://127.0.0.1:8765`, reachable
   only from that machine. Go on to "Put HTTPS in front".

Settings, if you need them:

```sh
DEST=/some/other/folder ./install.sh     # install somewhere else
PORT=8790 ./install.sh                   # if 8765 is taken
JOBS=1 ./install.sh                      # gentler build on a shared machine
ASSUME_YES=1 ./install.sh                # don't ask before installing Rust
```

Running `install.sh` again is safe. It skips whatever is already done.

### What the installer changes

- Creates `~/apple-news-relay` (relay, signer source and build, `data/`, `run.sh`).
- Creates `~/.config/systemd/user/applenewsrelay.service` and enables it.
- Turns on "linger" for your user, so the service survives logout.
- Installs Rust into `~/.cargo` and `~/.rustup`, only if it wasn't there.

Nothing else is touched. It never uses sudo.

### If the machine has no systemd user services

The installer says so and starts the relay in the background. To have it come back
after a reboot, add this line with `crontab -e`:

```
@reboot $HOME/apple-news-relay/run.sh >> $HOME/apple-news-relay/relay.log 2>&1
```

## Option B: a NAS with Docker (Synology and similar)

This path comes from the relay's own README and has not been run by us. The Docker
build does the same steps as `install.sh`, inside a container.

1. Copy the `apple-news-search-relay` folder to the NAS, for example
   `/volume1/docker/apple-news-search-relay`.
2. In `compose.yaml`, change the port line so only the NAS itself can reach the relay:

   ```yaml
   ports:
     - "127.0.0.1:8765:8765"
   ```

3. On Synology: Container Manager, Project, Create, pick that folder and its
   `compose.yaml`, then build and start. On anything else with Docker:

   ```sh
   docker compose up -d --build
   docker compose logs -f
   ```

4. Wait for `Relay ready` in the log. The token is printed after
   `Extension relay token`, and is also kept in `data/relay-token`.
5. Go on to "Put HTTPS in front". On Synology that is Control Panel, Login Portal,
   Advanced, Reverse Proxy: source HTTPS on a hostname your phone can reach,
   destination `http://127.0.0.1:8765`.

The container is built for x86_64. Many cheaper NAS models are ARM and are untested.

## Put HTTPS in front

Pick whichever matches the machine. In each case the relay ends up at an address like
`https://your-host/applenewsrelay`.

- **Ultra.cc and similar seedboxes.** Copy `proxy/nginx-ultracc.conf` to
  `~/.apps/nginx/proxy.d/applenewsrelay.conf`, then test and reload with the two
  commands at the top of that file. Always test before reloading: a broken config
  takes your other apps down with it.
- **Your own nginx.** Put `proxy/nginx-location.conf` inside the HTTPS server block,
  then `nginx -t` and reload.
- **Caddy.** See `proxy/Caddyfile.example`.
- **No public address wanted.** Tailscale on the server and on your devices, then
  `tailscale serve --bg 8765`, and use the HTTPS address it prints. Nothing is exposed
  to the internet this way. Untested by us.

If you changed `PORT`, change `8765` in the proxy file to match.

## Test it

On the server, with the relay running:

```sh
TOKEN=$(cat ~/apple-news-relay/data/relay-token)

curl -s -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8765/health
```

Expect something starting `{"status": "ready", "api": 1`. Then a real search:

```sh
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"url":"https://www.adelaidenow.com.au/news/south-australia/one-nation-boycotts-south-australias-first-nations-voice-address-to-joint-sitting-of-parliament/news-story/2cc697497eda13f19381704198ddc5b6","title":"One Nation boycotts historic Voice address"}' \
  http://127.0.0.1:8765/resolve
```

Expect `"status": "found"` and `https://apple.news/ASz5IYROCQMi6KvX545IqAw` (correct on
28 November 2026). Old stories do eventually drop out of Apple's search, so if this one
returns `not_found` some months from now, try a current paywalled story instead.

Then repeat the health check from another computer through the HTTPS address:

```sh
curl -s -X POST -H "Authorization: Bearer YOUR_TOKEN" https://your-host/applenewsrelay/health
```

## Run without a token

The kit requires a token by default. To allow tokenless requests on a Linux
relay, set `RELAY_ALLOW_TOKENLESS=1` in the relay process environment. If you
already have a relay installed, update its installed `relay.py` first and
preserve its localhost bind. The installer leaves existing copies in place.

For the systemd user service, run `systemctl --user edit applenewsrelay.service`
and add:

```ini
[Service]
Environment=RELAY_ALLOW_TOKENLESS=1
```

Restart with `systemctl --user restart applenewsrelay.service`. For a manual
start, set the variable before running the start script. For Docker, set it
in the container's environment and rebuild with the updated relay source.

In this mode, leave out the `Authorization` header when testing. Anyone who can
reach the endpoint can use it, so scope access or rate-limit it at your proxy
as appropriate. Remove the environment setting and restart to require tokens
again. The existing token file is retained.

## Connect the extension

**The ordinary way.** Install the generic build of the extension. Open its popup, choose
**Search relay**, enter the HTTPS address, and choose **Save and test connection**.
Enter a token for a relay that requires one. Leave it blank in tokenless mode.

**A build with an address pre-filled.** Set `RELAY_SUGGESTED_ADDRESS` in
`extension/relay.js` to the HTTPS URL. This fills in the address in **Search
relay**. Users enable the relay by choosing **Save and test connection**.

**A build with the relay baked in**, so friends install it and it just works. Unzip the
generic build and change two files:

1. In `relay.js`, replace `const RELAY_DEFAULT = null;` with:

   ```js
   const RELAY_DEFAULT = { base: 'https://your-host/applenewsrelay', token: 'YOUR_TOKEN' };
   ```

2. In `manifest.json`, add your host to `host_permissions`:

   ```json
   "host_permissions": [
     "https://news-assets.apple.com/*",
     "https://api.apple-cloudkit.com/*",
     "https://your-host/*"
   ],
   ```

Zip it again so `manifest.json` is at the top level of the zip. That zip now contains
your token in plain text, so treat it like the token.

**Updating the extension in Orion:** delete the old extension first, then install the
new one. Copying new files over the old ones leaves Orion running a mix of versions.

## Updating and rolling back

Fresh installations include `~/apple-news-relay/update.sh` and `update.py`. Existing installations need the one-time updater setup in [VERSIONING.md](../docs/VERSIONING.md#one-time-setup-on-an-existing-server).

```sh
~/apple-news-relay/update.sh
~/apple-news-relay/update.sh 0.1.3
~/apple-news-relay/update.sh --rollback
```

The first command installs the newest stable `relay-vX.Y.Z` tag. The second selects a published version, including an older version when needed. The third restores the previous saved installation without downloading from GitHub. The relay's signer can still require outbound Apple access when it starts.

The updater supports this kit's **systemd user service**. It validates that `applenewsrelay.service` starts this installation's `run.sh`, stages and tests code while the current relay stays running, then switches a versioned release into place and checks `/health` with its expected version. It restores the previous code on failure. Local data, tokens, Perun assets, `run.sh`, service overrides and proxy configuration are retained. The first update also saves your pre-updater installation, even when it has no release tag.

The listener is kept on `127.0.0.1`, including during rollback. Health checks connect directly to localhost without using proxy settings or following redirects. Startup may take up to three minutes. The check confirms readiness and version, not complete Apple News search coverage: test one known article after updating.

For custom paths, use `DEST=/your/installed/path /path/to/update.sh`. The port is read from the installed `run.sh`; `--port` can override it. If your service overrides `RELAY_TOKEN`, supply the same value in the updater environment. Do not paste it into Git or shared logs. Detailed commands and extension versioning are in [VERSIONING.md](../docs/VERSIONING.md).

Manual/nohup and Docker installations keep their existing deployment method; this systemd updater refuses an unsupported installation before stopping anything.

## Day to day

With the systemd service (Option A):

```sh
systemctl --user status applenewsrelay       # is it running
journalctl --user -u applenewsrelay -n 50    # recent log
systemctl --user restart applenewsrelay      # restart
```

**Change the token** (for example after sharing it too widely):

```sh
systemctl --user stop applenewsrelay
rm ~/apple-news-relay/data/relay-token
systemctl --user start applenewsrelay
cat ~/apple-news-relay/data/relay-token
```

A new one is created on start. Every copy of the extension then needs the new token.

**Remove it:** run `./uninstall.sh`, then delete the folders it lists.

**Move it to another machine:** install fresh there. Copying `data/` across isn't needed.

## Problems we hit, and what fixed them

| What you see | Cause and fix |
|---|---|
| The extension or `curl` gets an HTML page saying "Error 401" | The host's own login is answering before the relay does. Use `proxy/nginx-ultracc.conf`: the `auth_request off`, `auth_basic off` and `proxy_intercept_errors off` lines are the fix. |
| `{"message": "Incorrect relay token."}` | The relay is reachable and the token is wrong. Check for a stray space or newline when copying it. |
| `/resolve` returns a different article code than you expected | Normal. News Corp runs one story on several mastheads, and the relay matches on the shared story ID, so you may get another masthead's copy of the same article. |
| "The SAP signer failed" in the log | The machine can't reach Apple's servers, or `data/` isn't writable. Check outbound HTTPS and the folder's permissions. |
| The installer stops at "didn't report ready" | Usually the same as above. Read the log it points to. |
| Port 8765 already in use | Install with `PORT=<another port>` and use that port in the proxy file. |
| HTTP 503 from `/resolve` | Apple's side refused or timed out. Try again later. If it stays that way, the method may have stopped working. |
| The relay is gone after a reboot or logout | Linger isn't enabled or isn't allowed. Run `loginctl enable-linger $USER`, or use the cron line above. |

## Credits

The relay's request signing uses Perun by lazyeel (Apache 2.0 licence), built from
source at commit `c622ca951169fe2f801c6c3e034dd3ade366a786`:
https://github.com/lazyeel/perun
