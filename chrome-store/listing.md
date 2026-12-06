# Chrome Web Store submission for Open in News+ 2.0.1

Draft copy for the Chrome Web Store dashboard. Review the data disclosures and certifications against the package before submitting.

## Package tab

Upload `OpenInNews-2.0.1-chrome-store.zip` to the existing item.

## Store listing tab

**Description**

```
Open in News+ sends you from a news website to the same story in the Apple News app.

When you open an article on a news site you have turned on, the extension checks whether that story is in Apple News. If it is, it opens it in the News app, either straight away or when you tap the button it adds to the page. You choose which sites it runs on and whether it opens automatically.

How it finds stories:
1. Apple's public list of web links to Apple News articles.
2. Apple News channel listings, including other mastheads that run the same syndicated story.
3. Optionally uses an Apple News search relay for stories the first two methods miss. Access to the relay requires manual enabling of this. A default relay is offered, but your own relay can be self-hosted.

Note Open in News+ does not unlock, copy or show any article in the browser. You read the story in the News app, under your own News+ subscription.

Works in Chrome, Brave and other Chromium browsers on a Mac with Apple News, and in Orion on iPhone and iPad.

Based in part on OpenInNews by Naren Hazareesingh (https://github.com/narenh/OpenInNews), used under the PolyForm Noncommercial License 1.0.0. Not affiliated with or endorsed by Apple. Apple News and Apple News+ are trademarks of Apple Inc.
```

**Category:** News & Weather (or Productivity if News isn't offered)

**Language:** English

**Store icon (128 x 128):** [icons/128.png](../extension/icons/128.png)

**Screenshots (1280 x 800):** `store-screenshot-a.png`, `store-screenshot-b.png`

**Official URL / homepage:** leave blank unless you have one

**Support URL:** leave blank (the store's built-in support tab is enough)

## Privacy tab

**Single purpose**

```
Opens the news article the user is viewing in the Apple News app, when Apple News carries that article.
```

**Permission justifications**

storage:
```
Saves the user's settings (which news sites the extension runs on, automatic or manual opening, an optional relay address and token), recently found article links so they open instantly next time, and a short lookup log the user can view and clear.
```

tabs:
```
Reads the address of the current tab when the user opens the popup, so it can show that site's settings and look up the article; and moves the tab to the Apple News link when the user chooses to open the article.
```

contextMenus:
```
Adds a "Settings" item to the toolbar button's right-click menu, which is where the settings live in browsers that open the article directly on a button click.
```

Host permission (api.apple-cloudkit.com, news-assets.apple.com):
```
These are Apple's public Apple News services. The extension fetches Apple's public list of article links and Apple News channel records from them to find the Apple News version of the article. Apple receives requests for index buckets and channel records. The extension compares the results with article addresses locally.
```

Host permission / content script on all sites (and optional host permission):
```
The user chooses which news sites the extension runs on, and can add any news site that publishes to Apple News, so the content script must be able to run on any site. On sites that are turned off it does nothing beyond checking that setting. On sites that are turned on it reads only the page's address and headline, and adds a progress bar and an "Open in News" button. The extension requests optional access to the chosen relay host when the user saves and tests the connection.
```

**Remote code:** No, I am not using remote code. (All JavaScript is in the package. The extension only fetches data.)

**Data usage**

Review the dashboard categories before submitting. The extension reads article addresses and headlines, keeps lookup history locally, and stores the user's relay settings locally. An enabled relay receives the article address and headline when asked to search, and a token if the user configured one. The publisher's suggested relay accepts requests without a token. Check how the dashboard definitions for website content, web history and authentication information apply.

Review each certification before accepting:
- I do not sell or transfer user data to third parties, outside of the approved use cases.
- I do not use or transfer user data for purposes that are unrelated to my item's single purpose.
- I do not use or transfer user data to determine creditworthiness or for lending purposes.

**Privacy policy URL** — Update the [current public policy](https://claude.ai/artifact/3HCiCvfgKR5FXnoMVaC7Yv) using the [2.0.1 policy source](privacy-policy.html) before submitting, or supply a public URL for the updated policy.

## Distribution tab

**Payments:** Free of charge

**Visibility:** Keep the existing item's visibility for this update.

**Regions:** All regions (or just Australia and New Zealand)

## Test instructions (if the form asks)

```
Install, open any subscriber article on theaustralian.com.au or ntnews.com.au, and watch the line under the progress bar at the top of the page. On a Mac with the Apple News app, the browser asks to open Apple News, then News opens to the same story. On a computer without Apple News, the line still reads "Opening in News" but nothing opens, and the "Open in News" button at the bottom of the page links to the story on apple.news. No account or relay is needed to test.
```
