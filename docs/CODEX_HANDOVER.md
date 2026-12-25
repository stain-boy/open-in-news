# Codex handover — 25 December 2026

This chat and the other Codex session share committed GitHub code, not an uncommitted workspace or the full conversation. Fetch `main` and check local changes before integrating; do not overwrite another session's uncommitted edits.

## Changes carried over

The repository's existing public-index resolver, exact URL/story-ID matching, tokenless-hosting option and pinned Perun dependency were retained. The standalone 0.1.1 keyword fallback and 0.1.2 section-feed fallback were integrated into this newer repository as relay 0.1.3. The older standalone ZIP must not replace the whole current repository relay because it lacks those repository changes.

The section-feed fallback uses live public CloudKit OrderFeed metadata and needs no Apple account. It runs after a completed primary miss, never replaces a primary hit, and preserves the primary miss on feed errors. Live tests resolved both supplied grain-harvest publisher URLs through the Advertiser SA News metadata feed without using headline similarity. Search-index lag was not demonstrated.

The extension in this repository remains 2.0.1, unchanged. The user mentioned a separate 2.0.5 build during the earlier discussion; that source was not provided here. Do not label the repository extension as 2.0.5 or replace a newer local build with this one.

A standalone systemd updater now fetches stable relay tags, stages/tests code, verifies the service path and local bind, retains runtime settings, checks readiness/version, and restores the previous saved code on failure. It can select a named release or restore the previous installation without fetching GitHub. See VERSIONING.md for exact user commands and bootstrap instructions.

Development stays on `main`, as requested. Release tags and ZIPs are independent for relay and extension. GitHub Actions tests before publishing tags; nothing automatically changes the running seedbox. The user requested a GPT-6.3 Astra quality review before the final push, which was completed before the push. Its reported recovery, proxy, authentication, release-publication and packaging issues were fixed and covered by tests.

## Validation commands

```sh
(cd apple-news-relay-kit/apple-news-search-relay && python3 -m unittest discover -s tests -v)
python3 -m unittest discover -s tests -v
bash -n apple-news-relay-kit/install.sh
bash -n apple-news-relay-kit/update.sh
for source in extension/*.js; do node --check "$source"; done
python3 scripts/build_release.py relay
python3 scripts/build_release.py extension
```

The unit tests do not contact Apple. Updater tests use temporary local Git repositories and mocked service/health transitions. The live section-feed verification was separate. The Docker image and actual seedbox migration were not exercised in this chat. Current deployment is controlled by the user; do not assume a repository push has installed anything remotely.
