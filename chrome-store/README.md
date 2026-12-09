# Chrome Web Store submission

## Orion 2.0.6 test build

[Download the test ZIP](OpenInNews-2.0.6-chrome-store.zip). Extract it and use
**Install from File** in Orion to select the folder containing
`manifest.json`. Disable the other copy of Open in News+ while testing.

Open a link in Orion from Facebook or Reddit, then open the extension popup.
If it reports that the background did not respond, select **Open in News**.
On iPhone or iPad, dismiss the popup and tap **Open in News** on the article
page. If the page button cannot be shown, the popup displays the Apple News
link. Automatic opening still depends on the background process.

For the Daily Mail edition test, choose **Apple News edition → Australia**
in the popup and enable **Use on this site** and **Search relay**. The
extension gives the relay up to eight seconds to find a matching Daily Mail
Australia record before using the existing lookup.

On enabled sites with automatic opening on, the extension can resume once
if a page reloads into the same article within 15 seconds. If the tab was
hidden before the jump, it waits briefly for the tab to return.
After the extension sends an Apple News link, the article enters the
15-minute auto-open cooldown. You can still use the page button.

## Store materials

[Listing and dashboard copy](listing.md) includes the description, permission
justifications and reviewer instructions.

[Privacy policy](privacy-policy.md) renders on GitHub. Use its public URL in
the dashboard. An [HTML copy](privacy-policy.html) is also available.

[Download the 2.0.1 upload ZIP](OpenInNews-2.0.1-chrome-store.zip) from GitHub.

## Build the upload

Run `python3 chrome-store/build.py` from a Git checkout. The script packages
the committed `extension/` tree at HEAD, adds the store description and short
name to the manifest, and leaves out the Mac helper and its guide. The ZIP is written to
`dist/`, with `manifest.json` at its root. The store build uses the same
runtime as the generic extension.

## Prepare the listing

- Use the [128 × 128 icon](../extension/icons/128.png).
- Add the two 1280 × 800 screenshots referenced in the listing. Their PNG
  files are needed separately from the extension ZIP.
- Add the public privacy policy URL and review the dashboard's data
  disclosures and certifications before submitting.
- Upload the ZIP under **Package → Upload New Package** on the existing store item.
  Keep the current visibility when submitting the update.
