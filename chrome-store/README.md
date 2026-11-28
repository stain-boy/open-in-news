# Chrome Web Store submission

[Listing and dashboard copy](listing.md) includes the description, permission
justifications, reviewer instructions and Unlisted distribution setting.

[Privacy policy HTML](privacy-policy.html) is the source copy. The listing
links to the publicly accessible policy on Claude.

[Download the 2.0.0 upload ZIP](OpenInNews-2.0.0-chrome-store.zip) from GitHub.

## Build the upload

Run `python3 chrome-store/build.py` from a Git checkout. The script packages
the committed `extension/` tree at HEAD, applies the store branding to the
manifest, and leaves out the Mac helper and its guide. The ZIP is written to
`dist/`, with `manifest.json` at its root. The store build uses the same
runtime as the generic extension.

## Prepare the listing

- Use the [128 × 128 icon](../extension/icons/128.png).
- Add the two 1280 × 800 screenshots referenced in the listing. Their PNG
  files are needed separately from the extension ZIP.
- Add the public privacy policy URL and review the dashboard's data
  disclosures and certifications before submitting.
- Set **Visibility** to **Unlisted** in the Distribution tab.
