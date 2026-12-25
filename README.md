# Open in News+

Open in News+ looks for Apple News versions of publisher articles and opens
matching links in the News app. An optional relay can help find articles when
the extension's usual lookups have yet to find a match. Reading News+ articles
requires your own subscription.

- [Extension source and manifest](extension/manifest.json)
- [Chrome Web Store upload ZIP for 2.0.1](chrome-store/OpenInNews-2.0.1-chrome-store.zip)
- [Version history](extension/CHANGES.txt)
- [Chrome Web Store build and listing](chrome-store/README.md)
- [Linux, seedbox and NAS relay install guide](apple-news-relay-kit/README.md)
- [Mac helper build and setup guide](extension/RELAY.md)
- [Extension licence and attribution](extension/LICENSE.md)

## Versions, updates and rollbacks

Development stays on `main`. Known working releases receive separate immutable tags: `relay-v0.1.3` and `extension-v2.0.1`. The relay and extension can be updated independently; this relay update does not require reinstalling the extension.

The server updater uses release tags, not a live `git pull` over running files. After its one-time installation, run on the seedbox:

```sh
~/apple-news-relay/update.sh              # newest stable relay release
~/apple-news-relay/update.sh 0.1.3        # a specific published version
~/apple-news-relay/update.sh --rollback  # the previous saved installation
```

It stages and tests code before restarting, checks the correct systemd user service, keeps the listener on localhost, and restores the previous installation if the readiness/version check fails. Data, credentials, Perun, launch settings and the HTTPS proxy stay outside releases. Nothing schedules unattended updates.

See [the complete setup and rollback instructions](docs/VERSIONING.md), including installing the updater on an existing server, extension rollback, custom paths/tokens and the release process. The [relay guide](apple-news-relay-kit/README.md) covers the initial server installation. [The Codex handover](docs/CODEX_HANDOVER.md) records the changes and validation for the other session.

## Rebuild the generic extension

The extension is ready to load from the `extension/` directory. It has no
dependency installation or bundling step. From the repository root, build from committed source:

```sh
python3 scripts/build_release.py extension
# Output: dist/extension-2.0.1.zip
```

The archive is built from the committed extension tree, with `manifest.json`
at the root. It includes the Mac helper source. Keep
`RELAY_DEFAULT = null` in `extension/relay.js` for generic builds.

Remove the old extension before reinstalling on each device.

- **Mac.** In Orion, load the unpacked extension folder. In Chrome or Brave,
  open Extensions, turn on Developer mode, and choose **Load unpacked**.
- **iPhone.** Unzip in Files and move the folder containing `manifest.json` to
  **On My iPhone → Orion → Extensions**. Enable Chrome extension support in
  Orion, then choose **Extensions → + → Install from File**.

## Use the optional search relay

The publisher's hosted relay is pre-filled under **Search relay** and starts
off on fresh installs. To enable it, leave the token field blank and choose
**Save and test connection**. An enabled relay receives the article address
and headline when the extension asks it to search. Choose **Disable relay**
to turn it off again. Existing relay settings are kept when updating in place.

To use your own relay, replace the suggested address and enter its token if
required. Remote relays use HTTPS.

## Rebuild your own relay

For Linux x86-64 or a seedbox, copy the whole `apple-news-relay-kit/` folder
to the machine. It needs Python 3.10+, Git, curl, a C compiler and outbound
HTTPS access. From the copied folder, run `./install.sh`. The installer
builds the pinned Perun signer and starts the relay on localhost. Follow the
[relay guide](apple-news-relay-kit/README.md) for HTTPS proxy configuration,
health checks, NAS/Docker instructions and removal.

For a relay hosted on your Mac, use the
[Mac helper guide](extension/RELAY.md) to compile the Swift helper and start
the Python relay.

Keep private relay addresses, tokens, runtime data and any personalised
extension builds outside Git. A token-protected Linux relay prints its token
in startup logs, so redact it before sharing logs. Review extension logs
for article URLs before sharing them.
