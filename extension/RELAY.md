# Apple News Redirect 1.7.2 search relay

The extension sends the publisher URL and headline to your relay when the usual
lookup misses. The Mac backend searches News as you would, collects candidate
share links, and returns only a result verified against Apple's article
metadata. Exact publisher URLs take priority. A shared story ID can also match
a syndicated copy across known News Corp Australia sites.

## Test the Mac search first

Use a Mac with News available in your region and Python 3.9 or later. Open News
once and finish any setup screens. Use a logged-in, unlocked macOS desktop.
The helper uses the News sidebar and briefly brings News to the front. It
attempts to restore the previous application and clipboard after searching.

Open Terminal in the extracted extension folder and run:

```sh
cd helper
./build-mac.sh
```

The build uses Apple's Swift compiler. If Terminal reports that the Command
Line Tools are missing, run `xcode-select --install` and build once they finish.
Allow the launching Terminal or the compiled `news_search` tool in **System
Settings → Privacy & Security → Accessibility** if the helper requests it.

Run this direct test with a known match before configuring the browser:

```sh
python3 news_relay.py --diagnose --test \
  'https://www.adelaidenow.com.au/news/south-australia/one-nation-boycotts-south-australias-first-nations-voice-address-to-joint-sitting-of-parliament/news-story/2cc697497eda13f19381704198ddc5b6' \
  'One Nation boycotts historic Voice address'
```

The expected link is `https://apple.news/ASz5IYROCQMi6KvX545IqAw`. The test uses
live News search and Apple metadata. The expected ID is shown here for comparison.
If the helper reports it cannot find the search field, choose **View → Show
Sidebar**, then click **Search** at the top of the sidebar and retry. The
diagnostic prints whether it reached the field, found candidates and copied a
link. For ongoing diagnostics, start the relay with `python3 news_relay.py
--diagnose` and read the stages in the same Terminal tab.
If it stays on Search, check the diagnostic for a copied result link and the
verification outcome. News supports **Control-click a search result → Copy
Link**, so the helper first tries to get the link while staying on Search.
If it returns `not_found`, try a shorter phrase you can find manually in News.
The search and Copy Link interaction still need testing against a real Mac. A
signed-out News app may offer a different set of search results. The relay
itself takes no Apple Account credentials.

## Run the relay and connect the extension

1. Run `python3 news_relay.py` from the helper directory in Terminal and leave it running.
2. Copy the token from the file path printed by the relay. For the default path use
   `cat ~/.config/apple-news-redirect/token` in another Terminal tab.
3. Load the extracted directory as an unpacked extension in Orion, Chrome or Brave on
   Mac. In Chrome and Brave, use **Extensions → Developer mode → Load unpacked**.
4. In the extension popup choose **Search relay**. Enter `http://127.0.0.1:8765`
   and the token, then choose **Save and test connection**. This checks the
   connection. The direct test above checks the News search itself.
5. Open an article on a site enabled in the extension. Existing automatic-open
   settings apply. With auto-open off, click **Open in News** in the popup to
   run the relay on demand.

For Orion on iPhone, unzip this package in Files and move the extracted folder
under **On My iPhone → Orion → Extensions**. Enable Chrome extension support
in Orion, then use **Extensions → + → Install from File** and pick the folder
containing `manifest.json`.

Make the Mac's relay reachable over private HTTPS
and enter that address in **Search relay**. For example, with Tailscale on both
devices, run `tailscale serve --bg 8765` on the Mac and use the HTTPS address it
prints. The iPhone build and the relay host permission still need a device test. If the browser
blocks automatic app opening, tap the **Open in News** link shown on the page.

## Linux, seedbox or Synology

The Python relay and extension protocol are portable. The bundled search backend
runs on macOS because it drives the News app. Apple returned HTTP 401 to
unsigned requests to its live News search endpoint from Linux. A working Linux
search backend still needs to be found.

To use a replacement backend, start `python3 news_relay.py --backend /path/to/search`.
The executable reads one JSON object on standard input and writes one JSON object
on standard output. The relay does the publisher URL verification for every backend.

```json
{"url":"https://publisher.example/article","title":"Article headline"}
```

```json
{"links":["https://apple.news/A…"]}
```

Return an empty links array for a completed search with no candidates. Exit
non-zero with a short error on standard error if the search could not run.
The backend has a 18-second budget. The relay takes up to 12 candidates and
checks them in one public Apple metadata lookup. The extension connects to
`POST /resolve` with the same input object and the relay's bearer token.
A match returns `{"status":"found","appleNewsUrl":"…","publisherUrl":"…"}`.
A completed miss returns `{"status":"not_found"}`.
