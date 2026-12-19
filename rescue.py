#!/usr/bin/env python3
"""Relight a photo whose people came out too dark (a flash that didn't fire, a bright wall behind them).

    python3 rescue.py photo.JPG out.JPG [photo.CR2]

How it works, in order:
  1. Develop the RAW in linear light. Its shadows hold far more than the JPG's. (No RAW: the JPG is used, with rougher results.)
  2. Make a brightened copy to find the faces, then cut each person out.
  3. Measure how dark the faces are and lift only the people, with a soft shoulder so highlights don't blow out.
     Deep shadows get their color cast and noise removed first, because lifting multiplies those too.
  4. Treat what's behind them on its own. A plain lit backdrop is evened out and loses its color cast;
     any other background is only lifted a little.
  5. Where bright background shows through hair, keep the background's light so there's no glowing edge.
It refuses photos where the flash fired. A dark face there is usually just a darker-skinned person who is lit perfectly
well, and "rescuing" them would lighten their skin. Those are for the normal sliders, where a person decides.
The last line printed is JSON saying what was done. Exit code 3 means there was nothing to rescue.
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

HERE = Path(__file__).resolve().parent
Y = np.array([.2126, .7152, .0722], np.float32)
FACE = .132          # how bright (in linear light) a rescued face ends up; the editor's sliders take it from there


def box(x, r):
    for ax in (0, 1):
        pad = [(0, 0)] * x.ndim
        pad[ax] = (r + 1, r)
        c = np.cumsum(np.pad(x, pad, mode="edge"), axis=ax, dtype=np.float64)
        n = x.shape[ax]
        hi = [slice(None)] * x.ndim; lo = list(hi)
        hi[ax], lo[ax] = slice(2 * r + 1, 2 * r + 1 + n), slice(0, n)
        x = ((c[tuple(hi)] - c[tuple(lo)]) / (2 * r + 1)).astype(np.float32)
    return x


def blur(x, r, n=3):
    for _ in range(n):
        x = box(x, r)
    return x


def guided(guide, x, r, eps):
    """Smooths x but keeps the edges that are in guide."""
    mg, mx = box(guide, r), box(x, r)
    a = (box(guide * x, r) - mg * mx) / (box(guide * guide, r) - mg * mg + eps)
    return box(a, r) * guide + box(mx - a * mg, r)


def encode(v):
    v = np.clip(v, 0, None)
    return np.clip(np.where(v < .0031308, 12.92 * v, 1.055 * np.clip(v, 1e-6, None) ** (1 / 2.4) - .055), 0, 1)


def picture(v):
    return Image.fromarray((v * 255 + .5).astype(np.uint8))


def load(jpg, raw, tmp):
    with Image.open(jpg) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        size = im.size
        flat = np.asarray(im, np.float32) / 255
    if raw:
        out = tmp / "raw.f16"
        r = subprocess.run([str(HERE / "develop-raw"), str(raw), str(out)], capture_output=True, text=True)
        if r.returncode == 0:
            d = json.loads(r.stdout)
            a = np.fromfile(out, np.float16).reshape(d["h"], d["w"], 4)[..., :3].astype(np.float32)
            out.unlink()
            if (d["w"], d["h"]) == size:
                return a, True
    return np.where(flat <= .04045, flat / 12.92, ((flat + .055) / 1.055) ** 2.4).astype(np.float32), False


def find_people(a, tmp):
    """Faces (middle, eye spacing, brightness) and one soft cut-out of everyone, found on a brightened copy."""
    H, W = a.shape[:2]
    small = np.clip(a[::2, ::2], 0, None)
    l = small @ Y
    lift = np.clip(.18 / (blur(l, 40, 2) + .004), 1, 30)[..., None]
    seen = tmp / "seen.jpg"
    picture(encode(small * lift / (1 + small * lift * .6))).resize((W, H)).save(seen, quality=92)
    eyes = json.loads(subprocess.run([str(HERE / "find-eyes"), str(seen)], capture_output=True, text=True, check=True).stdout)
    faces, mask = [], np.zeros((H, W), np.float32)
    for p, q in zip(eyes[::2], eyes[1::2]):
        x, y = (p["x"] + q["x"]) / 2 * W, (p["y"] + q["y"]) / 2 * H
        d = float(np.hypot((p["x"] - q["x"]) * W, (p["y"] - q["y"]) * H))
        if d < W * .006:
            continue
        # the middle of the face, below the eyes and inside the cheeks
        f = a[int(max(0, y - d * .2)):int(y + d * 1.1), int(max(0, x - d * .55)):int(x + d * .55)]
        if f.size:
            faces.append(dict(x=x, y=y, d=d, light=float(np.median(np.clip(f, 0, None) @ Y))))
    faces.sort(key=lambda f: -f["d"])
    faces = [f for f in faces if f["d"] > faces[0]["d"] * .4][:10] if faces else []
    for i, f in enumerate(faces):
        if mask[int(min(H - 1, f["y"] + f["d"] * .4)), int(min(W - 1, max(0, f["x"])))] > .5:
            continue
        out = tmp / f"who{i}.png"
        r = subprocess.run([str(HERE / "find-subject"), str(seen), str(out), str(f["x"] / W), str((f["y"] + f["d"] * .4) / H)], capture_output=True)
        if r.returncode == 0:
            with Image.open(out) as m:
                mask = np.maximum(mask, np.asarray(m.convert("L").resize((W, H), Image.BICUBIC), np.float32) / 255)
    return faces, mask


def background(a, mask):
    """How to light what's behind the people: a gain for every pixel and color, and whether it's a plain backdrop."""
    H, W = a.shape[:2]
    k = 20
    cut = lambda v: v[:H // k * k, :W // k * k]
    s = cut(a).reshape(H // k, k, W // k, k, 3).mean((1, 3))
    ms = cut(mask).reshape(H // k, k, W // k, k).mean((1, 3))
    l = s @ Y
    free = ms < .02
    tone = s / np.maximum(l, 1e-4)[..., None]
    usual = np.median(tone[free], 0) if free.any() else np.ones(3)
    cloth = np.abs(tone / np.maximum(usual, 1e-3) - 1).max(2) < .35          # a sign or a painting isn't the wall's color
    w = (free & cloth & (l > .75 * blur(l, 6, 2))).astype(np.float32)
    near, wide = blur(w, 11), blur(w, 45)
    t = np.clip(near / .08, 0, 1)
    ill = np.stack([t * blur(s[..., i] * w, 11) / np.maximum(near, 1e-4) + (1 - t) * blur(s[..., i] * w, 45) / np.maximum(wide, 1e-3) for i in range(3)], 2)
    ill = np.maximum(ill, 1e-3)
    il = (ill @ Y)[..., None]
    even = float((np.abs(l / il[..., 0] - 1)[free] < .16).mean()) if free.any() else 0
    plain = even > .6 and float(np.median(l[free])) > .04 and float(cloth[free].mean()) > .7
    if plain:
        gain = (1.02 / il) ** .80 * np.clip(il / ill, .7, 1.5) ** .82
    else:
        mid = float(np.median(l[free])) if free.any() else .2
        gain = np.full_like(ill, np.clip((.10 / max(mid, 1e-3)) ** .5, 1.5, 2.2))
    big = np.stack([np.asarray(Image.fromarray(gain[..., i].astype(np.float32)).resize((W, H), Image.BICUBIC)) for i in range(3)], 2)
    return big, plain, even


def rescue(a, faces, mask, deep):
    H, W = a.shape[:2]
    light = a @ Y
    face = float(np.median([f["light"] for f in faces]))
    bg, plain, even = background(a, mask)
    if plain:      # close holes in the cut-out: in front of a bright wall, anything dark inside it belongs to the person
        b = (mask > .5).astype(np.float32)
        grown = (box(b, 70) > 1e-4).astype(np.float32)
        closed = (box(grown, 74) > .9995).astype(np.float32)
        mask = np.maximum(mask, blur(closed * (light < face * 2.4), 2, 2))
        bg, plain, even = background(a, mask)

    ys, xs = np.where(mask[::8, ::8] > .02)
    y0, y1, x0, x1 = max(0, ys.min() * 8 - 60), min(H, ys.max() * 8 + 68), max(0, xs.min() * 8 - 60), min(W, xs.max() * 8 + 68)
    q, m, gb = a[y0:y1, x0:x1].copy(), mask[y0:y1, x0:x1], bg[y0:y1, x0:x1]
    u = face / .0085                                   # everything below was tuned on a face this dark; scale to this one
    if deep:
        dark = (m > .98) & ((q @ Y) < .0015)
        if dark.sum() > 5000:
            q -= np.median(q[dark], 0)
            q += .00035
    ql = q @ Y
    pre = box(ql, 1)
    g = np.sqrt(np.clip(pre, 0, None) + 2e-5)
    fine, soft = guided(g, pre, 3, 1.2e-5 * u), guided(g, pre, 7, 9e-5 * u)
    t = np.clip(soft / (.006 * u), 0, 1)
    L = np.sqrt(np.clip(fine * t + soft * (1 - t), 0, None) ** 2 + 1.2e-4 ** 2)
    color = np.stack([guided(g, q[..., i] - ql, 14, 4e-5 * u) for i in range(3)], 2)
    real = np.clip(L / .0022, 0, 1) ** 1.2             # color fades out where there's no real signal
    q = np.clip(L[..., None] + color * real[..., None], 0, None)

    want = np.full(L.shape, FACE / face, np.float32)   # people who are less dark get less lift
    if len(faces) > 1:
        yy, xx = np.mgrid[y0:y1:8, x0:x1:8]
        near = [np.exp(-((xx - f["x"]) / (f["d"] * 2.2)) ** 2) + 1e-6 for f in faces]
        each = [np.clip(FACE / max(f["light"], 1e-4), 1, 2.5 * FACE / face) for f in faces]
        want = np.asarray(Image.fromarray((sum(n * e for n, e in zip(near, each)) / sum(near)).astype(np.float32)).resize((L.shape[1], L.shape[0]), Image.BICUBIC))
    t = np.maximum(want, 1) * L
    out = t / (1 + (t / .62) ** 1.6) ** (1 / 1.6)
    wb = np.array([1, 1, 1.06], np.float32)
    wb /= wb @ Y
    rim = np.clip((L / u - .016) / .02, 0, 1)[..., None] if plain else np.zeros(L.shape + (1,), np.float32)
    gp = (out / L)[..., None] * (wb * (1 - rim) + gb / (gb @ Y)[..., None] * rim)
    if plain:                                          # a colored wall glows through hair: calm that, around heads only
        yy, xx = np.mgrid[y0:y1, x0:x1]
        hair = np.zeros(L.shape, np.float32)
        for f in faces:
            s = f["d"] / 230
            hair = np.maximum(hair, np.clip((f["y"] + 430 * s - yy) / (120 * s), 0, 1) * np.clip((600 * s - np.abs(xx - f["x"])) / (60 * s), 0, 1))
        pink = np.clip((np.minimum(q[..., 0], q[..., 2]) - q[..., 1]) / np.clip(q @ Y, 1e-5, None) / .12, 0, 1) * hair * .8
        q = q * (1 - pink[..., None]) + (q @ Y)[..., None] * pink[..., None]
    q = q * .93 + (q @ Y)[..., None] * .07
    over = np.clip(gb.mean(2, keepdims=True) / np.clip(gp.mean(2, keepdims=True), 1e-3, None), 0, 10)
    take = np.clip(blur(m, 2, 2) * 1.15, 0, 1)[..., None] * np.clip((1.15 - over) / .5, 0, 1)
    mixed = np.exp(np.log(np.clip(a[y0:y1, x0:x1] * gb, 1e-5, None)) * (1 - take) + np.log(np.clip(q * gp, 1e-5, None)) * take)
    f = np.clip(a * bg, 0, None)
    f[y0:y1, x0:x1] = mixed
    l = f @ Y
    f *= (np.where(l > .5, .5 + .5 * (1 - np.exp(-(l - .5) / .5)), l) / np.clip(l, 1e-5, None))[..., None]
    v = encode(f)
    return np.clip(v + .10 * (v * v * (3 - 2 * v) - v), 0, 1), plain, even


def main():
    jpg, out = Path(sys.argv[1]), Path(sys.argv[2])
    raw = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    with Image.open(jpg) as im:
        if (im.getexif().get_ifd(0x8769).get(0x9209) or 0) & 1:
            print(json.dumps(dict(error="flash fired")))
            sys.exit(3)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        a, used = load(jpg, raw, tmp)
        faces, mask = find_people(a, tmp)
        if not faces or (mask > .5).mean() < .004:
            print(json.dumps(dict(error="no people found")))
            sys.exit(3)
        face = float(np.median([f["light"] for f in faces]))
        if face > FACE * .62:
            print(json.dumps(dict(error="not dark", face=round(face, 4))))
            sys.exit(3)
        v, plain, even = rescue(a, faces, mask, used)
    im = picture(v)
    with Image.open(jpg) as o:
        ex = o.getexif()
        ex[274] = 1
        sub = ex.get_ifd(0x8769)
        sub[0xA002], sub[0xA003] = im.size
    part = out.with_name(out.name + ".part")
    im.save(part, "JPEG", quality=95, subsampling=0, exif=ex)
    os.replace(part, out)
    print(json.dumps(dict(raw=used, people=len(faces), lift=round(FACE / face, 1), face=round(face, 4), plain=bool(plain), even=round(even, 2))))


if __name__ == "__main__":
    main()
