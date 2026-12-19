# Changelog

## 1.1.0 (2026-12-19)

- The first screen of the website has a button that installs it as an app in Chrome, and the steps for doing it by hand.
- It has an icon.

## 1.0.2 (2026-12-19)

- Opens from a link: https://papersoup1.github.io/photo-editor/

## 1.0.1 (2026-12-19)

- Double-clicking the launcher twice in a row can't open the same folder twice anymore.
- Closing a browser tab no longer prints an error in the Terminal window.

## 1.0.0 (2026-12-19)

First numbered version.

- Works as a single page: open `index.html` and pick a folder. In Chrome, Edge, Arc and Brave, edits save straight into
  it. In other browsers, the finished photos come as a download.
- The Mac helper adds automatic red eye fixing, adjusting one person at a time, and rescuing photos that came out too
  dark. It opens any folder of JPGs, and two folders can be open at once.
- One damaged photo no longer stops a folder from opening.
- An edit made right before closing is picked up again next time.
- A cropped photo never carries the tiny preview cameras hide inside, which would still show the uncropped one.
