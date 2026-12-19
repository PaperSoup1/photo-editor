#!/usr/bin/env python3
"""Tests for Photo Editor. Makes its own photos in a temporary folder; never touches yours.

    python3 tests/run.py            everything this computer can run
    python3 tests/run.py chrome     only Chrome (also: safari, files)

Chrome and Safari's engine run the real index.html in the background, and the files it wrote are then checked here.
"""
import hashlib, io, json, os, shutil, struct, subprocess, sys, tempfile, threading, time, zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.dont_write_bytecode = True
import server  # noqa: E402

CHROME = [p for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")) if p and Path(p).exists()]
FAILED = []


def check(where, name, good, info=None):
    print(f"  {'ok  ' if good else 'FAIL'}  {where}: {name}" + ("" if good else f"   {info}"), flush=True)
    if not good:
        FAILED.append(f"{where}: {name}")


# ---------------------------------------------------------------- made-up photos
def picture(shade=0):
    im = Image.new("RGB", (1200, 800))
    d = ImageDraw.Draw(im)
    for box, c in (((0, 0, 600, 400), (220, 120, 40)), ((600, 0, 1200, 400), (40, 150, 90)), ((0, 400, 600, 800), (50, 80, 190)), ((600, 400, 1200, 800), (110, 110 + shade, 110))):
        d.rectangle(box, fill=c)
    return im


def jpg(im, **kw):
    f = io.BytesIO()
    im.save(f, "JPEG", quality=95, subsampling=0, **kw)
    return f.getvalue()


def exif(turn, w, h, thumb):
    """Camera info written by hand, with the tiny preview cameras hide inside (Pillow won't write one)."""
    date, make = b"2026:01:02 03:04:05\0", b"TestCam\0"
    ifd0 = 8
    sub = ifd0 + 2 + 3 * 12 + 4
    ifd1 = sub + 2 + 3 * 12 + 4
    data = ifd1 + 2 + 2 * 12 + 4
    e = lambda tag, kind, n, v: struct.pack("<HHI", tag, kind, n) + (struct.pack("<HH", v, 0) if kind == 3 else struct.pack("<I", v))
    t = b"II*\0" + struct.pack("<I", ifd0)
    t += struct.pack("<H", 3) + e(0x010F, 2, len(make), data) + e(0x0112, 3, 1, turn) + e(0x8769, 4, 1, sub) + struct.pack("<I", ifd1)
    t += struct.pack("<H", 3) + e(0x9003, 2, len(date), data + len(make)) + e(0xA002, 4, 1, w) + e(0xA003, 4, 1, h) + struct.pack("<I", 0)
    t += struct.pack("<H", 2) + e(0x0201, 4, 1, data + len(make) + len(date)) + e(0x0202, 4, 1, len(thumb)) + struct.pack("<I", 0)
    return b"Exif\0\0" + t + make + date + thumb


THUMB = jpg(picture().resize((160, 107)))


def photo(turn=1, shade=0):
    im = picture(shade)
    if turn == 6:
        im = picture(shade).resize((800, 1200)).transpose(Image.ROTATE_90)
    return jpg(im, exif=exif(turn, *im.size, THUMB))


def event(root):
    files = {"Final Picks/A/one.JPG": photo(), "Final Picks/two.jpg": photo(6), "Final Picks/three.JPG": photo(shade=30), "Final Picks/._two.jpg": b"junk",
             "Edited/A/five.JPG": photo(shade=60), "Bad/four.JPG": photo(shade=90), "Bad/notes.txt": b"hello"}
    for path, data in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    return root


# ---------------------------------------------------------------- the page, in a browser
class Page(server.Handler):
    tmp = folder = made = None
    helper = False
    done = None

    def get(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            html = (HERE.parent / "index.html").read_text().replace("</body>", "<script>" + (HERE / "page.js").read_text() + "</script></body>")
            return self.reply(200, html.encode(), "text/html; charset=utf-8")
        if not self.helper and u.path in ("/manifest.webmanifest", *(f"/icons/{f.name}" for f in (HERE.parent / "icons").glob("*.png"))):
            return self.reply(200, (HERE.parent / u.path[1:]).read_bytes(), "image/png" if u.path.endswith("png") else "application/manifest+json")
        if u.path == "/test/disk":
            f = self.lib.root / q["path"]
            return self.reply(200, f.read_bytes(), "image/jpeg") if f.exists() else self.reply(404)
        if u.path.startswith("/test/file"):
            base = {"plain": self.folder, "helper": self.made}[q["of"]]
            if u.path == "/test/file":
                return self.reply(200, (base / q["path"]).read_bytes(), "image/jpeg")
            return self.reply(200, [dict(path=p.relative_to(base).as_posix(), ms=p.stat().st_mtime_ns // 1_000_000) for p in sorted(base.rglob("*")) if p.is_file()] if base and base.exists() else [])
        return super().get() if self.helper else self.reply(404, dict(error="no helper here"))

    def post(self):
        u = urlparse(self.path)
        if not u.path.startswith("/test/"):
            return super().post() if self.helper else self.reply(404, dict(error="no helper here"))
        data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if u.path == "/test/save":
            out = self.tmp / parse_qs(u.query)["name"][0]
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        else:
            type(self).result = json.loads(data)
            self.done.set()
        self.reply(200, dict(ok=True))


def browse(engine, mode, tmp, made=None):
    """Run tests/page.js in one browser and one way of opening photos. Returns the folder with what came out."""
    out = tmp / f"{engine}-{mode}"
    folder = event(out / "Event")
    handler = type("P", (Page,), dict(tmp=out, folder=folder, made=made, helper=mode == "helper", done=threading.Event(), result=None, can=[]))
    if mode != "memory":
        (folder / "Final Picks/broken.jpg").write_bytes(b"\xff\xd8 this is not a photo")
    if mode == "helper":
        handler.lib = server.Library(folder)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    handler.port = srv.server_port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://localhost:{srv.server_port}/?mode={mode}"
    cmd = [str(tmp / "webkit"), url] if engine == "safari" else [CHROME[0], "--headless=new", f"--user-data-dir={out / 'profile'}", "--no-first-run", "--no-default-browser-check", "--disable-background-networking", "--window-size=1440,900", url]
    p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finished = handler.done.wait(150)
    p.terminate()
    p.wait()
    srv.shutdown()
    where = f"{engine}, {mode}"
    if not finished:
        check(where, "finished in time", False)
    for r in handler.result or []:
        check(where, r["name"], r["ok"], r.get("info"))
    return out


def saved_photo(where, f):
    """What a cropped, once sideways photo must look like on disk."""
    im = Image.open(f)
    im.load()
    ex = im.getexif()
    check(where, "camera info survives, with the new size", ex.get(271, "").strip("\0") == "TestCam" and ex.get_ifd(0x8769).get(0x9003, "").startswith("2026:01:02") and (ex.get_ifd(0x8769).get(0xA002), ex.get_ifd(0x8769).get(0xA003)) == im.size and ex.get(274) == 1, (dict(ex), im.size))
    check(where, "the hidden preview of the uncropped photo is gone", THUMB[-400:-340] not in f.read_bytes() and THUMB[-400:-340] in photo(6))


def after(where, out, mode):
    if mode == "helper":
        ev = out / "Event"
        saved_photo(where, ev / "Final Picks/two.jpg")
        check(where, "no half-written files left behind", not [p for p in ev.rglob("*") if ".saving" in p.name or p.suffix == ".tmp"])
    elif mode == "folder" and (out / "folder.json").exists():
        ev = out / "folder"
        for f in json.loads((out / "folder.json").read_text()):
            os.utime(ev / f["path"], ns=(f["ms"] * 1_000_000,) * 2)
        saved_photo(where, ev / "Final Picks/A/one.JPG")
        before = {p: hashlib.sha1(p.read_bytes()).hexdigest() for p in ev.rglob("*.*") if p.suffix.lower() in (".jpg", ".jpeg")}
        (ev / "Final Picks/broken.jpg").unlink(missing_ok=True)
        rows = {r["id"]: r for r in server.Library(ev).listing("Final Picks")}
        check(where, "the helper opens this folder with every edit in place", rows["A/one.JPG"]["edit"]["c"]["w"] == 592 and all(r["rev"] == r["done"] for r in rows.values()), rows)
        check(where, "and changes nothing by opening it", all(p.exists() and hashlib.sha1(p.read_bytes()).hexdigest() == h for p, h in before.items() if p.name != "broken.jpg") and len([p for p in ev.rglob("*.older-*")]) == 1)
    elif mode == "memory" and (out / "photos.zip").exists():
        with zipfile.ZipFile(out / "photos.zip") as z:
            check(where, "the download opens and holds only the keepers", z.testzip() is None and sorted(z.namelist()) == ["A/five.JPG", "A/one.JPG", "three.JPG"], z.namelist())
            check(where, "with the edits in it", Image.open(io.BytesIO(z.read("A/one.JPG"))).size == (592, 392))


# ---------------------------------------------------------------- the helper's file rules, without a browser
def files(tmp):
    ev = event(tmp / "files" / "Event")
    lib, st, pid = server.Library(ev), "Final Picks", "A/one.JPG"
    f, b = ev / st / pid, ev / "Editor Originals" / st / pid
    first = f.read_bytes()
    edit = dict(c=dict(x=0, y=0, w=600, h=400))
    lib.set_edit(st, pid, edit, 5)
    check("files", "an older save can't replace a newer edit", lib.write(st, pid, 4, jpg(picture())) is None and f.read_bytes() == first)
    try:
        lib.write(st, pid, 5, b"\xff\xd8 half a photo")
        check("files", "a damaged save is refused", False)
    except Exception:
        check("files", "a damaged save is refused", f.read_bytes() == first)
    lib.write(st, pid, 5, jpg(picture().resize((600, 400))))
    check("files", "a good save is written, the original kept", f.read_bytes() != first and b.read_bytes() == first)
    lib = server.Library(ev)
    check("files", "state survives a restart", next(r for r in lib.listing(st) if r["id"] == pid)["edit"] == edit)
    other = "two.jpg"
    lib.set_edit(st, other, dict(edit, n=0), 1)
    lib.write(st, other, 1, b"")
    lib.set_edit(st, other, dict(edit, n=1), 2)      # closed before this one was saved into the photo
    row = next(r for r in server.Library(ev).listing(st) if r["id"] == other)
    check("files", "an edit that wasn't saved yet is still there after a restart", row["edit"] == dict(edit, n=1) and row["rev"] != row["done"], row)
    f.write_bytes(photo(shade=70))
    new = f.read_bytes()
    row = next(r for r in lib.listing(st) if r["id"] == pid)
    check("files", "a photo changed by another app becomes the new original", row["edit"] is None and f.read_bytes() == new and b.with_name("one.older-1.JPG").read_bytes() == first)
    for bad in ("../../outside.jpg", "/etc/hosts", "A/../../Bad/four.JPG"):
        try:
            lib.current(st, bad)
            check("files", f"refuses the path {bad}", False)
        except KeyError:
            check("files", f"refuses the path {bad}", True)
    plain = tmp / "files" / "plain"
    (plain / "sub").mkdir(parents=True)
    (plain / "x.jpg").write_bytes(photo())
    (plain / "sub/y.JPG").write_bytes(photo())
    lib = server.Library(plain)
    lib.set_rating("All photos", ["x.jpg"], "no")
    lib.sort("All photos")
    check("files", "a plain folder works too", lib.sets == ["All photos"] and lib.ids("All photos") == ["sub/y.JPG", "x.jpg"] and (plain / "Not Keeping/All photos/x.jpg").exists())


def opening(tmp):
    """Starting the helper for one folder, the same folder again, and another one."""
    a, b = event(tmp / "open" / "A"), event(tmp / "open" / "B")
    base, procs = 18795, []

    def start(folder):
        p = subprocess.Popen([sys.executable, "-u", str(HERE.parent / "server.py"), str(folder), "--port", str(base), "--no-open"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        procs.append(p)
        said = ""
        for line in p.stdout:
            said += line
            if "running:" in line:
                break
        return p, said

    try:
        _, one = start(a)
        again, two = start(a)
        _, three = start(b)
        check("opening", "a folder opens", f"localhost:{base}/" in one, one)
        check("opening", "opening it again shows the one that's running", "already open" in two and again.wait(10) == 0, two)
        check("opening", "another folder opens beside it", f"localhost:{base + 1}/" in three and server.running(f"http://localhost:{base + 1}/").get("root") == str(b), three)
        c = event(tmp / "open" / "C")
        both = [subprocess.Popen([sys.executable, "-u", str(HERE.parent / "server.py"), str(c), "--port", str(base + 20), "--no-open"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in range(2)]
        procs.extend(both)
        until = time.time() + 30
        while time.time() < until and all(p.poll() is None for p in both):
            time.sleep(.05)
        left = [p for p in both if p.poll() is None]
        check("opening", "two starts at the same moment leave one running", len(left) == 1 and server.running(f"http://localhost:{base + 20}/").get("root") == str(c) and not server.running(f"http://localhost:{base + 21}/"), [p.poll() for p in both])
        none = subprocess.run([sys.executable, str(HERE.parent / "server.py"), str(HERE), "--no-open"], capture_output=True, text=True, timeout=30)
        check("opening", "a folder without photos says so", none.returncode == 1 and "no JPG photos" in none.stderr, none.stderr)
    finally:
        for p in procs:
            p.kill()


def main():
    want = set(sys.argv[1:]) or {"files", "chrome", "safari"}
    began = time.time()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t).resolve()
        engines = []
        if "files" in want:
            files(tmp)
            opening(tmp)
        if "chrome" in want:
            engines += ["chrome"] if CHROME else print("  --    Chrome isn't installed, skipped") or []
        if "safari" in want:
            if sys.platform == "darwin" and shutil.which("swiftc"):
                subprocess.run(["swiftc", "-o", str(tmp / "webkit"), str(HERE / "webkit.swift")], check=True, capture_output=True)
                engines.append("safari")
            else:
                print("  --    Safari's engine needs a Mac with Apple's developer tools, skipped")
        for engine in engines:
            made = None
            for mode in ("helper", "folder", "memory"):
                out = browse(engine, mode, tmp, made)
                after(f"{engine}, {mode}", out, mode)
                made = out / "Event" if mode == "helper" else made
    print(f"\n{len(FAILED)} failed" if FAILED else "\nEverything passed", f"({time.time() - began:.0f} s)")
    sys.exit(bool(FAILED))


if __name__ == "__main__":
    main()
