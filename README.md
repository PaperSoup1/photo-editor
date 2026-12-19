# Photo Editor

**Version 1.1.0** · [What's new](CHANGELOG.md)

Look through a folder of photos, keep the good ones, and fix the small stuff: crop, straighten, color, red eye. It's one
HTML file with nothing to install. Your photos never leave your computer.

## Open it

**[Open Photo Editor](https://papersoup1.github.io/photo-editor/)** and pick a folder of JPGs (folders inside it count too). To use it without internet, download
`index.html` and double-click it.

To keep it in your Dock like an app, press **Add it to your Dock** on the first screen in Chrome, or open **Learn how** there.

| Browser | What happens to your edits |
|---|---|
| Chrome, Edge, Arc, Brave | saved straight into the folder |
| Safari, Firefox | you press **Download** at the end and get a .zip of the finished photos |

On a Mac, the helper adds three tools the browser can't do by itself:

- **Automatic red eye:** finds the eyes for you, in one photo or many at once. (Clicking on a red eye works without it.)
- **Pick a subject:** change the light and color of just one person.
- **Rescue dark photo:** relights people who came out nearly black because the flash didn't fire. Works best with the
  camera's RAW file next to the photo, on a camera card, or in a folder of the same name on another drive.

For those, download the whole project and double-click **Open Photo Editor.command**. It needs Python with Pillow and
NumPy (`python3 -m pip install pillow numpy`) and Apple's developer tools (`xcode-select --install`).

## Using it

- **Rate:** open a photo, then swipe or use the arrow keys. <kbd>↑</kbd> keep, <kbd>↓</kbd> don't keep, <kbd>M</kbd> maybe.
- **Move out the don't-keeps:** one button puts them in a folder called `Not Keeping`. Change your mind, press it again,
  and they come back.
- **Everything can be undone,** even weeks later. Each edit is made from the untouched original, so quality never wears down.

If the folder you open has a `Final Picks` folder in it, the editor shows that one, and lets you add to it from `Edited`
and `Bad` beside it.

## What it does to your files

- The first time you edit a photo, the untouched file is copied to `Editor Originals`.
- Photos are never deleted. They're only ever moved to `Not Keeping`, when you ask.
- Camera info (date, lens, and the location if there is one) stays in the photo. Remove it before posting if you don't
  want to share it.
- Open a folder in one place at a time, not in two tabs or in the page and the helper at once.

## Working on it

`index.html` is the whole editor. `server.py` is the Mac helper, with `rescue.py` and the three `.swift` files.

```bash
python3 tests/run.py
```

makes its own photos and checks the real page in Chrome and in Safari's engine, then checks the files it wrote.
`publish.sh` runs those tests and uploads the new version only if all of them pass.
