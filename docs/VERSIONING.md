# Versions and server updates

Use `main` for development and immutable release tags for deployments. There is no required development branch or PR workflow. Git commits keep the detailed history; release tags identify installable versions. A rollback changes a server's installed version without rewinding or force-pushing `main`.

Relay versions live in `apple-news-relay-kit/apple-news-search-relay/VERSION`; extension versions live in `extension/manifest.json`. Tags use `relay-vX.Y.Z` and `extension-vX.Y.Z`. The current relay is 0.1.3; the extension remains 2.0.1. A relay change alone does not require an extension version bump.

## Everyday server commands

Run these on the server, including through an iPhone SSH app:

```sh
~/apple-news-relay/update.sh
~/apple-news-relay/update.sh 0.1.3
~/apple-news-relay/update.sh --rollback
```

With no argument, the script fetches the newest stable relay tag. A version argument selects that published version, including a designated older release. `--rollback` selects the previous saved installation and needs no GitHub download. The signer's own startup can still need Apple connectivity.

The first update saves the original installation before switching. Subsequent updates keep a `current` and `previous` pointer and retain the release directories. A failed restart or health/version check restores the previous code. Running `--rollback` swaps current and previous, so another rollback can return to the newer version. No runtime data migration is performed by this updater.

Selecting an old version does not pin future updates: the next no-argument update selects the newest published version again. If an SSH session is interrupted during a switch, run the command again; it restores the saved installation first, then asks you to rerun for the desired update.

## One-time setup on an existing server

This supports the original kit's `applenewsrelay.service` systemd user installation at `~/apple-news-relay`. It does not touch the running service during this bootstrap. Once `relay-v0.1.3` is published, paste:

```sh
(
  set -eu
  update_stage=$(mktemp -d)
  trap 'rm -rf "$update_stage"' EXIT
  for name in update.sh update.py; do
    curl --fail --silent --show-error --location \
      "https://raw.githubusercontent.com/stain-boy/open-in-news/relay-v0.1.3/apple-news-relay-kit/$name" \
      -o "$update_stage/$name"
    test -s "$update_stage/$name"
  done
  bash -n "$update_stage/update.sh"
  python3 -m py_compile "$update_stage/update.py"
  install -m 700 "$update_stage/update.sh" "$HOME/apple-news-relay/update.sh"
  install -m 700 "$update_stage/update.py" "$HOME/apple-news-relay/update.py"
)
```

Then run `~/apple-news-relay/update.sh`. Initial installations made with the new `install.sh` already include both files. The updater needs only Python 3.10+, Git and the existing systemd user service; it reuses the installed signer. It caches the Git repository privately under `.update`, so no separate source checkout or GitHub CLI is needed on the seedbox.

For a custom installation path, change the bootstrap destination and run `DEST=/your/path /your/path/update.sh`. The installed `run.sh` supplies the port; use `--port 8765` only when needed. A service whose `ExecStart` does not match that installation's `run.sh` is refused before any restart.

The default repository is the existing public `stain-boy/open-in-news` repository. A private fork can use `RELAY_REPO_URL=git@github.com:OWNER/REPO.git` with an already configured read-only deploy key. Do not put a GitHub password, token or private key into this repository. The updater refuses to silently change an established origin.

Normal installs read their existing `data/relay-token`; optional tokenless hosting continues to work. If a systemd override supplies a custom `RELAY_TOKEN`, make that same variable available to the updater without placing it in shared command history or logs. A wrong token is reported before stopping a healthy service. The health request stays on localhost and never follows HTTP redirects or environment proxy settings.

## What stays local

The updater changes the application code pointer and its own deployment metadata. It preserves `data/`, the relay token, Perun and its downloaded assets, `run.sh`, systemd overrides, and HTTPS proxy settings. It enforces a localhost-only listener on new releases and rollback copies. Original application files are retained privately under `.update/original-*` on first adoption. Do not put runtime data inside the application source folder; the updater refuses that layout.

A snapshot of an older untagged installation can be restored with `--rollback`. Old standalone ZIP versions are not invented as Git tags. A named rollback needs a real published tag. The first integrated tagged relay release is 0.1.3.

The check after restart verifies `status=ready`, API 1 and the expected version. It cannot prove that every Apple article resolves. Test a known article after updating. The updater supports the systemd user installation; Docker and manual/nohup installations keep their existing deployment method.

## Extension rollback

Download the earlier `extension-vX.Y.Z` release ZIP from GitHub Releases and install that complete package using the browser's normal extension workflow. Keep your relay URL/settings available before replacing an extension. Seedbox updates do not install browser extensions on your iPhone or computer.

To build a tagged extension from a source checkout:

```sh
python3 scripts/build_release.py extension --ref extension-v2.0.1
```

The ZIP is built from committed files and contains `manifest.json` at its root. The existing Chrome Web Store build remains available as `python3 chrome-store/build.py`; store acceptance and distribution are separate from tagging a source release.

## Publishing the next version

1. Update code and relevant READMEs on `main`.
2. Bump the relay `VERSION` or extension manifest version for that component's code changes.
3. Run both test suites and syntax checks, then commit and push `main`.
4. The `Check and release` workflow runs the checks again. Only after they pass does it create the component's release tag and downloadable ZIP.

Existing release tags are never moved by the workflow. If component code changes without a version bump, publication fails and asks for a new version. The server updater also refuses a moved tag and excludes withdrawn tags from normal version selection. README-only relay edits do not require moving an existing release tag.

CI uses GitHub's repository token with contents-write permission only in the publish job. If Actions is disabled or organisation policy blocks that permission, the checks can still be run locally; release publication must be enabled before the default server updater can discover a new tag. No workflow deploys to your seedbox, and there is no scheduled auto-update timer.

See [CODEX_HANDOVER.md](CODEX_HANDOVER.md) for the integration notes and validation commands.
