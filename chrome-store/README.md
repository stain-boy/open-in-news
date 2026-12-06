# Chrome Web Store submission

[Listing and dashboard copy](listing.md) includes the description, permission
justifications and reviewer instructions.

[Privacy policy HTML](privacy-policy.html) is the updated source copy. Before
submitting 2.0.1, update the public policy to match and verify that the dashboard
points to it.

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
