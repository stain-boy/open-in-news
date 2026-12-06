# Open in News+ privacy policy

Applies to the Open in News+ browser extension. Last updated 6 December 2026.

Open in News+ looks up links to articles in Apple News. The extension uses no analytics or advertising and has no account. The extension publisher operates an optional search relay. On fresh installs the relay is off, and you can enable or disable it in Search relay settings.

## What is sent, and where


| Sent to | What | When |
| --- | --- | --- |
| Apple (news-assets.apple.com) | A bucket number worked out from a one-way hash of the article address, to fetch the matching part of Apple's public list of news links. The address itself is not sent | When you open an article on a site you have turned on |
| Apple (api.apple-cloudkit.com) | Requests for Apple News channel and article records. These name Apple's own codes, not you or the page | On sites you have turned on, at most every few minutes |
| The publisher's suggested relay or a relay you choose | The article address and headline. If you enter a relay token, the extension sends it to that relay for authentication. | After you enable a relay and the extension asks it to find a match. Other lookups may still be running. |

No cookies are sent with any of these requests. The extension does not read page content beyond the article's address and headline.

## What is kept on your device

The extension stores your settings, recently found article links, and a short log of recent lookups in the browser. You can view and clear the log from the popup. A relay address is used to contact the chosen relay, and any configured token is sent only to that relay.

## How lookup data is used

The extension uses article details for the link lookup described above. The publisher does not sell that data or use it for advertising or credit decisions.

## Third parties

Requests to Apple are handled under [Apple's privacy policy](https://www.apple.com/legal/privacy/). If you choose a relay other than the publisher's suggested relay, its operator handles the requests it receives.

## Changes and contact

If this changes, this page will be updated and the date above changed. Questions: use the support link on the extension's Chrome Web Store page.
