#!/usr/bin/env python3
"""Micro photo editor: local helper that serves index.html and writes the photo files.

    python3 server.py ["/path/to/folder of photos"] [--port 8795] [--no-open]

Opens every JPG in the folder, subfolders included. If it has a "Final Picks" folder, that is opened instead, with
"Edited" and "Bad" beside it to pick more from. Rules this file keeps:
  * The first time a photo is edited, its untouched file is copied to "Editor Originals".
    Every later save is rendered from that copy, so quality never stacks up losses.
  * A photo is only replaced by a finished, checked JPEG (temp file, then swap).
  * Nothing is ever deleted. "Don't keep" photos move to "Not Keeping" when asked.
  * Only this Mac can connect (127.0.0.1), and other websites can't send it commands.
"""
import argparse, errno, hashlib, io, json, os, re, shutil, subprocess, sys, threading, urllib.request, webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
VERSION = "1.1.0"
MAIN, ALL, KEEPSAFE, OUT = "Final Picks", "All photos", "Editor Originals", "Not Keeping"
CACHE = Path.home() / "Library/Caches/micro-photo-editor"
RATINGS = {"keep", "maybe", "no", None}
LOCK = threading.RLock()
POOL = ThreadPoolExecutor(4)
EYES, EYES_GATE = {}, threading.Semaphore(3)
RESCUE_GATE = threading.Lock()      # one at a time: it needs a few GB of memory


def sig(path):
    s = path.stat()
    return f"{s.st_size}-{s.st_mtime_ns}"


def clone(src, dst):
    """Copy without ever overwriting; instant and free of disk space on APFS."""
    if dst.exists():
        raise FileExistsError(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if subprocess.run(["cp", "-cp", str(src), str(dst)], capture_output=True).returncode:
        shutil.copy2(src, dst)
    if dst.stat().st_size != src.stat().st_size:
        dst.unlink()
        raise OSError(f"copy of {src.name} came out the wrong size")


def same(a, b):
    """Two file signatures match: same size, and same time to the millisecond (all that a browser can see)."""
    if not a or not b:
        return False
    (s, t), (u, v) = a.split("-"), b.split("-")
    return s == u and abs(int(t) - int(v)) < 2_500_000


class Library:
    def __init__(self, root):
        self.root = root
        self.orig = root / KEEPSAFE
        self.out = root / OUT
        self.file = self.orig / "editor-state.json"
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.dims = {}
        self.sets = [s for s in (MAIN, "Edited", "Bad") if (root / s).is_dir()] if (root / MAIN).is_dir() else [ALL] if self.ids(ALL) else []

    def base(self, st):
        return self.root if st == ALL else self.root / st

    def save(self):
        self.orig.mkdir(exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1))
        os.replace(tmp, self.file)

    def rec(self, st, pid):
        return self.state.setdefault(st, {}).setdefault(pid, {})

    def peek(self, st, pid):
        return self.state.get(st, {}).get(pid, {})

    def ids(self, st):
        found = set()
        for base in (self.base(st), self.out / st):
            for folder, inside, names in os.walk(base):
                top = st == ALL and Path(folder) == self.root
                inside[:] = [d for d in inside if not d.startswith(".") and not (top and d in (KEEPSAFE, OUT))]
                for n in names:
                    if n.lower().endswith((".jpg", ".jpeg")) and not n.startswith("."):
                        found.add((Path(folder) / n).relative_to(base).as_posix())
        return sorted(found)

    def current(self, st, pid):
        """Path of the live file. Only names that really exist in the set are accepted."""
        if st not in self.sets or pid not in self.ids(st):
            raise KeyError(pid)
        a = self.base(st) / pid
        return a if a.exists() else self.out / st / pid

    def backup(self, st, pid):
        return self.orig / st / pid

    def rescued(self, st, pid):
        b = self.backup(st, pid)
        return b.with_name(f"{b.stem}.rescued{b.suffix}")

    def source(self, st, pid):
        if self.peek(st, pid).get("rescued") and self.rescued(st, pid).exists():
            return self.rescued(st, pid)
        b = self.backup(st, pid)
        return b if b.exists() else self.current(st, pid)

    def size(self, path):
        key = (str(path), sig(path))
        if key not in self.dims:
            with Image.open(path) as im:
                w, h = im.size
                if im.getexif().get(274, 1) in (5, 6, 7, 8):
                    w, h = h, w
            self.dims[key] = (w, h)
        return self.dims[key]

    def adopt_outside_changes(self, st, pid, cur):
        """If another app changed the file since our last save, that version becomes the new original."""
        r, b = self.peek(st, pid), self.backup(st, pid)
        if not b.exists() and r.get("edit"):
            if same(r.get("sig"), sig(cur)):
                if not r.get("drawn", r.get("rev") == r.get("done")):
                    return                        # the photo is still untouched; its newest edit just wasn't saved into it yet
                for k in ("edit", "rev", "done", "sig", "rescued"):      # the saved original is gone, so the edited photo is all there is: start from it
                    r.pop(k, None)
            else:                                 # never drawn into this copy: draw the remembered edit
                r["done"] = 0
                r.pop("sig", None)
            self.save()
        elif b.exists() and r.get("sig") and not same(r["sig"], sig(cur)):
            n = 1
            while (old := b.with_name(f"{b.stem}.older-{n}{b.suffix}")).exists():
                n += 1
            os.rename(b, old)
            for k in ("edit", "rev", "done", "sig", "rescued"):
                r.pop(k, None)
            self.rescued(st, pid).unlink(missing_ok=True)      # made from the version that was just replaced
            self.save()

    def listing(self, st):
        with LOCK:
            rows, self.skipped = [], 0
            for pid in self.ids(st):
                cur = self.base(st) / pid
                moved = not cur.exists()
                if moved:
                    cur = self.out / st / pid
                self.adopt_outside_changes(st, pid, cur)
                r = self.peek(st, pid)
                src = self.source(st, pid)
                try:
                    w, h = self.size(src)
                except Exception:      # a damaged photo is left out; the rest still open
                    self.skipped += 1
                    continue
                rows.append(dict(id=pid, w=w, h=h, v=sig(cur), sv=sig(src), moved=moved,
                                 rating=r.get("rating"), rescued=bool(r.get("rescued")), edit=r.get("edit"), rev=r.get("rev", 0),
                                 done=r.get("done", 0),
                                 picked=st != MAIN and any((d / MAIN / pid).exists() for d in (self.root, self.out))))
            return rows

    def set_rating(self, st, ids, rating):
        if rating not in RATINGS:
            raise ValueError("unknown rating")
        with LOCK:
            for pid in ids:
                self.current(st, pid)
            for pid in ids:
                self.rec(st, pid)["rating"] = rating
            self.save()

    def set_edit(self, st, pid, edit, rev):
        with LOCK:
            self.current(st, pid)
            r = self.rec(st, pid)
            if rev < r.get("rev", 0):
                return
            r["edit"], r["rev"] = edit, rev
            self.save()

    def write(self, st, pid, rev, data):
        """Swap in a rendered JPEG, or (data empty) put the untouched original back."""
        with LOCK:
            r = self.rec(st, pid)
            if rev != r.get("rev", 0):
                return None
            cur, b = self.current(st, pid), self.backup(st, pid)
            if not data:
                if b.exists():
                    tmp = cur.with_name(f".{cur.name}.saving")
                    tmp.unlink(missing_ok=True)
                    clone(self.source(st, pid), tmp)
                    os.replace(tmp, cur)
            else:
                if not b.exists():
                    clone(cur, b)
                data = with_exif(data, b)
                tmp = cur.with_name(f".{cur.name}.saving")
                with open(tmp, "wb") as f:
                    f.write(data)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, cur)
            r["done"], r["sig"], r["drawn"] = rev, sig(cur), bool(data)
            self.save()
            return dict(v=sig(cur), sv=sig(self.source(st, pid)), done=rev)

    def rescue(self, st, pid, on):
        """Switch a photo to its relit version (made once, from the RAW if it can be found) or back. The original stays as it is."""
        made, out = {}, self.rescued(st, pid)
        with LOCK:
            cur, b = self.current(st, pid), self.backup(st, pid)
            if on and not b.exists():
                clone(cur, b)
                self.rec(st, pid)["sig"] = sig(cur)
        if on and not out.exists():
            raw = find_raw(self.root, b)
            with RESCUE_GATE:
                r = subprocess.run([sys.executable, str(HERE / "rescue.py"), str(b), str(out)] + ([str(raw)] if raw else []), capture_output=True, text=True, timeout=300)
            if r.returncode == 3:
                return dict(why=json.loads(r.stdout.splitlines()[-1])["error"])
            if r.returncode:
                raise RuntimeError("could not rescue this photo: " + r.stderr[-200:])
            made = json.loads(r.stdout.splitlines()[-1])
        with LOCK:
            r = self.rec(st, pid)
            r["rescued"] = bool(on)
            if made:
                r["fromraw"] = made["raw"]
            if not on and r.get("fromraw") is False:
                out.unlink(missing_ok=True)      # made without the RAW: build it again next time, in case the RAW is there
            self.save()
            return dict(sv=sig(self.source(st, pid)), rescued=bool(on), **made)

    def sort(self, st):
        """Move don't-keeps out to "Not Keeping", and anything re-rated since back in."""
        moved = back = 0
        with LOCK:
            for pid in self.ids(st):
                inside, outside = self.base(st) / pid, self.out / st / pid
                no = self.peek(st, pid).get("rating") == "no"
                a, b = (inside, outside) if no else (outside, inside)
                if a.exists() and not b.exists():
                    b.parent.mkdir(parents=True, exist_ok=True)
                    os.rename(a, b)
                    moved, back = moved + no, back + (not no)
        return dict(moved=moved, back=back)

    def pick(self, st, pid):
        with LOCK:
            cur, dst = self.current(st, pid), self.root / MAIN / pid
            if not dst.exists() and not (self.out / MAIN / pid).exists():
                clone(cur, dst)


def with_exif(data, original):
    """Check the browser's JPEG is whole, then give it the camera info from the original."""
    with Image.open(io.BytesIO(data)) as im:
        if im.format != "JPEG":
            raise ValueError("not a JPEG")
        im.load()
        w, h = im.size
    with Image.open(original) as o:
        ex = o.getexif()
        if not len(ex):
            return data
        ex[274] = 1
        sub = ex.get_ifd(0x8769)
        sub[0xA002], sub[0xA003] = w, h
        raw = ex.tobytes()
    if not raw.startswith(b"Exif\0\0"):
        raw = b"Exif\0\0" + raw
    if len(raw) > 65533:
        return data
    return data[:2] + b"\xff\xe1" + (len(raw) + 2).to_bytes(2, "big") + raw + data[2:]


def preview(path, px):
    key = hashlib.sha1(f"{path}|{sig(path)}|{px}".encode()).hexdigest()
    out = CACHE / f"{key}.jpg"
    if not out.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as im:
            im.draft("RGB", (px, px))
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((px, px), Image.LANCZOS)
            tmp = CACHE / f"{key}.{threading.get_ident()}.tmp"
            im.save(tmp, "JPEG", quality=92 if px > 1000 else 82, subsampling=0)
            os.replace(tmp, out)
    return out


def taken(path):
    with Image.open(path) as im:
        ex = im.getexif()
        return ex.get_ifd(0x8769).get(0x9003) or ex.get(306)


def find_raw(root, photo):
    """The RAW file of this photo: in the event folder, its copy on another drive, or on a camera card. The time taken has to match."""
    names = [photo.stem + e for e in (".CR2", ".cr2", ".CR3", ".NEF", ".ARW", ".DNG", ".RAF")]
    places = [root]
    for v in sorted(Path("/Volumes").iterdir()):
        places += [v / root.name] + ([p for p in (v / "DCIM").iterdir() if p.is_dir()] if (v / "DCIM").is_dir() else [])
    for place in places:
        if not place.is_dir():
            continue
        for folder in [place] + [p for p in place.rglob("*") if p.is_dir()]:
            for n in names:
                try:
                    if (folder / n).exists() and taken(folder / n) == taken(photo):
                        return folder / n
                except Exception:
                    continue
    return None


def find_eyes(path):
    """Where the eyes are, from the small Mac program built from find-eyes.swift."""
    key = (str(path), sig(path))
    if key not in EYES:
        with EYES_GATE:
            r = subprocess.run([str(HERE / "find-eyes"), str(path)], capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise RuntimeError("could not look for eyes: " + r.stderr[-200:])
        EYES[key] = json.loads(r.stdout)
    return EYES[key]


def subject(path, x, y):
    """A grey cut-out of whoever is at this spot, from the program built from find-subject.swift. None if nobody is."""
    key = hashlib.sha1(f"subject|{path}|{sig(path)}|{x}|{y}".encode()).hexdigest()
    out = CACHE / f"{key}.png"
    if not out.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = CACHE / f"{key}.{threading.get_ident()}.tmp.png"
        with EYES_GATE:
            r = subprocess.run([str(HERE / "find-subject"), str(path), str(tmp), str(x), str(y)], capture_output=True, text=True, timeout=90)
        if r.returncode == 3:
            return None
        if r.returncode:
            raise RuntimeError("could not cut out the subject: " + r.stderr[-200:])
        os.replace(tmp, out)
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    lib = None
    port = 0
    can = []

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", kind="application/json", cache="no-store"):
        if not isinstance(body, (bytes, bytearray)):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        return self.headers.get("Host") in (f"localhost:{self.port}", f"127.0.0.1:{self.port}")

    def handle_safely(self, fn):
        try:
            fn()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except KeyError as e:
            self.reply(404, dict(error=f"photo not found: {e}"))
        except Exception as e:
            print("problem:", repr(e), file=sys.stderr, flush=True)
            self.reply(500, dict(error=str(e)))

    def do_GET(self):
        self.handle_safely(self.get)

    def do_POST(self):
        self.handle_safely(self.post)

    def get(self):
        if not self.local():
            return self.reply(403, dict(error="local only"))
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self.reply(200, (HERE / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path == "/api/ping":
            return self.reply(200, dict(app="micro-photo-editor", version=VERSION, root=str(self.lib.root), can=self.can))
        if u.path == "/api/list":
            st = q.get("set") if q.get("set") in self.lib.sets else self.lib.sets[0]
            with LOCK:
                rows = self.lib.listing(st)
                return self.reply(200, dict(event=self.lib.root.name, sets=self.lib.sets, set=st, photos=rows, skipped=self.lib.skipped))
        if u.path == "/api/eyes":
            return self.reply(200, dict(eyes=find_eyes(self.lib.source(q["set"], q["id"]))))
        if u.path == "/api/subject":
            x, y = (min(max(float(q[k]), 0.0), 1.0) for k in "xy")
            cut = subject(self.lib.source(q["set"], q["id"]), x, y)
            return self.reply(200, cut.read_bytes(), "image/png") if cut else self.reply(404, dict(error="nothing there"))
        if u.path == "/img":
            path = (self.lib.source if q["kind"] == "src" else self.lib.current)(q["set"], q["id"])
            px = int(q.get("px", 0))
            if px:
                path = preview(path, min(max(px, 100), 3000))
            return self.reply(200, path.read_bytes(), "image/jpeg", "private, max-age=31536000, immutable")
        self.reply(404, dict(error="no such page"))

    def post(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not self.local() or self.headers.get("X-Editor") != "1" or n > 150_000_000:
            self.close_connection = True
            return self.reply(403, dict(error="refused"))
        body = self.rfile.read(n)
        u = urlparse(self.path)
        if u.path == "/api/render":
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            res = self.lib.write(q["set"], q["id"], int(q["rev"]), body)
            return self.reply(200, res) if res else self.reply(409, dict(error="newer edit exists"))
        d = json.loads(body)
        st = d["set"]
        if u.path == "/api/rate":
            self.lib.set_rating(st, d["ids"], d["rating"])
        elif u.path == "/api/edit":
            self.lib.set_edit(st, d["id"], d["edit"], int(d["rev"]))
        elif u.path == "/api/rescue":
            return self.reply(200, self.lib.rescue(st, d["id"], bool(d["on"])))
        elif u.path == "/api/sort":
            return self.reply(200, self.lib.sort(st))
        elif u.path == "/api/pick":
            self.lib.pick(st, d["id"])
        else:
            return self.reply(404, dict(error="no such command"))
        self.reply(200, dict(ok=True))


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):      # a closed browser tab is no reason to print an error
            super().handle_error(request, client_address)


def build_tools():
    """The Mac tools are compiled on first use. Returns what this computer can do beyond the plain editor."""
    have = {}
    for name in ("find-eyes", "find-subject", "develop-raw"):
        tool, code = HERE / name, HERE / f"{name}.swift"
        if sys.platform == "darwin" and code.exists() and shutil.which("swiftc") and (not tool.exists() or tool.stat().st_mtime < code.stat().st_mtime):
            print(f"  Getting {name} ready (first time only)...", flush=True)
            tmp = HERE / f".{name}.{os.getpid()}.new"
            r = subprocess.run(["swiftc", "-O", "-o", str(tmp), str(code)], capture_output=True, text=True)
            if r.returncode == 0:
                os.replace(tmp, tool)
            else:
                print("  That didn't work, so some tools will be missing:", r.stderr[-300:], file=sys.stderr)
        have[name] = tool.exists()
    return [k for k, ok in (("eyes", have["find-eyes"]), ("subject", have["find-subject"]), ("rescue", all(have.values()) and has_numpy())) if ok]


def has_numpy():
    try:
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


def ask_folder():
    if sys.platform != "darwin":
        sys.exit("Say which folder: python3 server.py /path/to/photos")
    r = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Which folder of photos do you want to open?")'], capture_output=True, text=True)
    return r.stdout.strip() or sys.exit("No folder chosen.")


def running(url):
    """What the photo editor at this address has open, or {} if there isn't one."""
    try:
        d = json.load(urllib.request.urlopen(url + "api/ping", timeout=3))
        return d if d.get("app") == "micro-photo-editor" else {}
    except Exception:
        return {}


def warm(lib):
    """Build small previews ahead of time so the first look through is quick."""
    def one(st, pid):
        try:
            preview(lib.current(st, pid), 480)
            preview(lib.source(st, pid), 2400)
        except Exception:
            pass
    for st in lib.sets[:1]:
        for pid in lib.ids(st):
            POOL.submit(one, st, pid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--port", type=int, default=8795)
    ap.add_argument("--no-open", action="store_true")
    a = ap.parse_args()
    root = Path(a.folder or ask_folder()).expanduser().resolve()
    lib = Library(root)
    if not lib.sets:
        sys.exit(f"There are no JPG photos in {root}")
    can = build_tools()      # before taking a port: from then on it has to answer, or a second start would think nobody's there
    srv = None
    for port in range(a.port, a.port + 10):      # each open folder gets its own; the same folder is never opened twice
        url = f"http://localhost:{port}/"
        try:
            srv = srv or Server(("127.0.0.1", port), Handler)
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                raise
        if srv and srv.server_port == port:
            continue      # ours; keep looking in case this folder is open on a later one
        other = running(url)
        if other.get("root") == str(root):
            if other.get("version") != VERSION:
                sys.exit("An older Photo Editor still has this folder open. Close its Terminal window, then open this again.")
            print("This folder is already open. Showing it.")
            if not a.no_open:
                webbrowser.open(url)
            return
    if not srv:
        sys.exit("Too many photo editors are open. Close some of their Terminal windows first.")
    url = f"http://localhost:{srv.server_port}/"
    Handler.lib, Handler.port, Handler.can = lib, srv.server_port, can
    warm(lib)
    print(f"\n  Photo editor is running: {url}\n  Photos: {root}\n\n  Leave this window open while you edit. Close it when you're done.\n", flush=True)
    if not a.no_open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    os._exit(0)


if __name__ == "__main__":
    main()
