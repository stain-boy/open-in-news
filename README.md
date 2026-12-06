# Open in News+ 2.0.1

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

## Rebuild the generic extension

The extension is ready to load from the `extension/` directory. It has no
dependency installation or bundling step. From the repository root, use
`git archive` to make a fresh package.

```sh
mkdir -p dist
repo_root="$(pwd)"
git archive --format=zip --output="$repo_root/dist/OpenInNews-2.0.1-generic.zip" HEAD:extension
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

## Test status

Version 2.0.0 uses Apple's universal links on iPhone and iPad. The supplied
release notes report three successful redirect-page tests of that route.
Ordinary paywall pages still need device testing. The supplied relay notes
report that installer checks, the localhost change and the signer build
were tested. The scripted systemd and linger steps and the NAS/Docker path
still need end-to-end testing.
