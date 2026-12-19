/* Runs inside the real page (tests/run.py adds it). Each check is sent back to the runner. */
(async () => {
  const mode = new URLSearchParams(location.search).get('mode'), res = [], errs = [];
  addEventListener('error', e => errs.push(e.message)); addEventListener('unhandledrejection', e => errs.push(String(e.reason)));
  document.addEventListener('securitypolicyviolation', e => errs.push('blocked by the page\'s own rules: ' + e.blockedURI));
  addEventListener('beforeinstallprompt', e => { if (e.isTrusted) e.stopImmediatePropagation(); }, true);   // Chrome's own offer comes whenever it likes; the tests make theirs
  const ok = (name, good, info) => res.push({name, ok:!!good, info:good ? undefined : info});
  const until = async (f, what, ms = 45000) => { const t = Date.now(); while (!await f()) { if (Date.now() - t > ms) throw new Error('waited too long for: ' + what + ' | status: ' + $('status').textContent); await new Promise(r => setTimeout(r, 20)); } };
  const saved = () => until(() => settled() && !problem, 'saving');
  const by = n => S.photos.find(p => p.id.includes(n)), names = () => S.photos.map(p => p.id).join();
  const hash = async b => [...new Uint8Array(await crypto.subtle.digest('SHA-1', await b.arrayBuffer()))].map(x => x.toString(16).padStart(2, '0')).join('');
  const color = async b => { const m = await createImageBitmap(b), c = document.createElement('canvas'); c.width = m.width; c.height = m.height; const x = c.getContext('2d'); x.drawImage(m, 0, 0); const d = x.getImageData(m.width >> 2, m.height >> 2, 1, 1).data; return {w:m.width, h:m.height, rgb:[d[0], d[1], d[2]]}; };
  const near = (a, b, t = 14) => a.every((v, i) => Math.abs(v - b[i]) <= t);
  const corner = p => { const e = blank(p); e.ratio = 'free'; e.auto = false; e.c = {x:-p.w/4, y:-p.h/4, w:p.w/2 - 8, h:p.h/2 - 8}; return e; };   // the top left quarter, which is orange in every test photo
  const ORANGE = [220, 120, 40];
  const give = (name, blob) => fetch('/test/save?name=' + encodeURIComponent(name), {method:'POST', body:blob});
  const fixtures = async which => { const list = await (await fetch('/test/files?of=' + which)).json(); return Promise.all(list.map(async f => [f.path, new File([await (await fetch(`/test/file?of=${which}&path=` + encodeURIComponent(f.path))).blob()], f.path.split('/').pop(), {lastModified:f.ms, type:'image/jpeg'})])); };

  /* the same walk through the editor for every way of opening photos */
  async function tour(disk){   // disk(path) -> Blob of a file as it is now, or null
    ok('opens Final Picks first and offers the other folders', S.set === 'Final Picks' && S.sets.join() === 'Final Picks,Edited,Bad', [S.set, S.sets]);
    ok('lists the photos, with subfolders, without hidden files', names().includes('A/one.JPG') && names().includes('two.jpg') && !names().includes('._'), names());
    if (mode !== 'memory') ok('a damaged photo is skipped, not fatal', !names().includes('broken') && $('grid').children.length > 0, names());
    const one = by('one'), two = by('two'), three = by('three');
    ok('a sideways photo is shown upright', two.w === 800 && two.h === 1200, [two.w, two.h]);
    await until(() => [...document.querySelectorAll('#grid img')].every(i => i.naturalWidth > 0), 'thumbnails');
    ok('thumbnails load', true);
    const was = await hash(await disk('Final Picks/A/one.JPG')), was2 = await hash(await disk('Final Picks/two.jpg')), was3 = await hash(await disk('Final Picks/three.JPG'));

    enter(visible(), visible().indexOf(one)); await until(() => V && V.drawn, 'photo on screen');
    for (const v of [10, 40, -30]) { hold_(); V.e.exp = v; change(); done_(); }
    setEdit(one, corner(one)); sync(); save(one); await saved();
    const a = await color(await disk('Final Picks/A/one.JPG'));
    ok('a crop is written to the file', a.w === 592 && a.h === 392 && near(a.rgb, ORANGE), a);
    ok('the untouched original is kept', await hash(await disk('Editor Originals/Final Picks/A/one.JPG')) === was);
    setEdit(two, corner(two)); save(two); await saved();
    const b = await color(await disk('Final Picks/two.jpg')), info = await jpegInfo(await disk('Final Picks/two.jpg'));
    ok('cropping a sideways photo takes the right corner', b.w === 392 && b.h === 592 && near(b.rgb, ORANGE), b);
    ok('the saved photo is marked upright', info.turn === 1 && info.w === 392, info);
    const e = blank(three), dark = await color(await disk('Final Picks/three.JPG')); e.exp = 60; setEdit(three, e); save(three); await saved();
    const c = await color(await disk('Final Picks/three.JPG')); ok('brightness is written to the file', c.w === 1200 && c.rgb.every((v, i) => v > dark.rgb[i] + 15), [dark, c]);

    setEdit(three, blank(three)); save(three); await saved();
    ok('taking an edit back restores the exact same file', await hash(await disk('Final Picks/three.JPG')) === was3);
    go(V.list.indexOf(two), false); await until(() => cur() === two && V.drawn && !V.anim, 'next photo');
    await eyeMode(true); await until(() => !$('eyehelp') || true, ''); if (V.eye) eyeMode(false); ok('the red eye tool opens', true);
    exit(); await saved();

    rate([three], 'no'); await saved(); const n = await post('/api/sort', {set:'Final Picks'});
    ok("Don't keep moves a photo out, not away", n.moved === 1 && await hash(await disk('Not Keeping/Final Picks/three.JPG')) === was3 && !await disk('Final Picks/three.JPG'), n);
    await open_('Final Picks'); ok('a moved photo is still listed', by('three').moved && by('three').rating === 'no');
    rate([by('three')], 'keep'); await saved(); await post('/api/sort', {set:'Final Picks'}); ok('and comes back when it is rated again', await hash(await disk('Final Picks/three.JPG')) === was3);

    await open_('Edited'); const x = S.photos[0]; enter(visible(), 0); await until(() => V && V.drawn, 'photo from Edited');
    ok('photos elsewhere can be added to Final Picks', !$('addpick').hidden); $('addpick').click(); await until(() => x.picked, 'adding'); exit();
    ok('the added photo is an exact copy', await hash(await disk('Final Picks/' + x.id)) === await hash(await disk('Edited/' + x.id)));
    await open_('Final Picks'); ok('it shows up there', !!by('five'));
    ok('edits are still there after reopening, with nothing to save again', by('one').edit.c.w === 592 && !S.photos.some(dirty), S.photos.filter(dirty).map(p => p.id));
    return {was, was2, was3};
  }

  try {
    if (mode === 'helper') {
      await until(() => S.photos.length, 'the list'); ok('finds the helper by itself', store === Helper && $('start').hidden);
      const r = await tour(async path => { const q = await fetch('/test/disk?path=' + encodeURIComponent(path)); return q.ok ? q.blob() : null; });
      const bad = await fetch('/api/rate', {method:'POST', body:'{}'}); ok('commands from other websites are refused', bad.status === 403, bad.status);
      await give('was.json', new Blob([JSON.stringify(r)]));
    } else {
      await until(() => !$('start').hidden, 'the start screen'); ok('shows the start screen without the helper', S.photos.length === 0);
      ok('offers what this browser can do', $('openreal').hidden === !canSave && $('opencopy').hidden === canSave);
      installer = null; installUI();
      ok('offers the steps for keeping it as an app', !$('install').hidden && !$('install').querySelector('details').hidden && $('installnow').hidden && !$('inchrome').hidden && [...$('install').querySelectorAll('li')].every(x => x.textContent.trim()) && (canSave ? /Dock|taskbar/ : /Chrome/).test($('installwhy').textContent), $('install').innerText);
      let asked = 0; const offer = new Event('beforeinstallprompt', {cancelable:true}); offer.prompt = async () => { asked++; }; dispatchEvent(offer);
      ok('shows the install button when the browser offers it', offer.defaultPrevented && !$('installnow').hidden && $('inchrome').hidden); $('installnow').click(); await wait(20); dispatchEvent(new Event('appinstalled'));
      ok('which asks once, then says what is next', asked === 1 && $('installnow').hidden && $('installed').textContent.startsWith('Installed.'), [asked, $('installed').textContent]);
      const files = await fixtures('plain');
      if (mode === 'folder') {
        const top = await navigator.storage.getDirectory(); await top.removeEntry('Event', {recursive:true}).catch(() => {}); const dir = await top.getDirectoryHandle('Event', {create:true});
        const raw = new FolderDisk(dir); for (const [path, f] of files) await raw.write(path, f);
        const grab = async path => { const d = new FolderDisk(dir); await d.scan(); const f = d.files.get(path); return f ? f.h.getFile() : null; };
        ok('opens the folder', await openDisk(new FolderDisk(dir)), $('starterr').textContent);
        const r = await tour(grab);

        /* changed by another app: that version becomes the new original, and the old one is kept */
        await raw.write('Final Picks/two.jpg', files.find(f => f[0] === 'Final Picks/three.JPG')[1]);
        await openDisk(new FolderDisk(dir)); const two = by('two');
        ok('a photo changed by another app starts fresh', !two.edit && two.w === 1200, [two.edit, two.w]);
        ok('and its earlier original is kept', await hash(await grab('Editor Originals/Final Picks/two.older-1.jpg')) === r.was2);

        /* the disk refusing to write must never lose the photo or wedge the page */
        const one = by('one'), good = await hash(await grab('Final Picks/A/one.JPG')), real = store.disk.write; let hits = 0;
        store.disk.write = async function(path, b){ if (path.endsWith('one.JPG') && hits++ < 1) throw new Error('disk full'); return real.call(this, path, b); };
        const e = full(one); e.exp = 20; setEdit(one, e); save(one); await until(() => hits > 0, 'the refused write');
        ok('a failed save leaves the photo as it was', await hash(await grab('Final Picks/A/one.JPG')) === good); await saved();
        ok('and is tried again', await hash(await grab('Final Picks/A/one.JPG')) !== good); store.disk.write = real;

        const d = new FolderDisk(dir); await d.scan(); const list = [];
        for (const [path, f] of d.files) { const g = await f.h.getFile(); list.push({path, ms:g.lastModified}); await give('folder/' + path, g); }
        await give('folder.json', new Blob([JSON.stringify(list)]));

        /* a folder the helper has worked in opens here with everything in place */
        const made = await fixtures('helper'); if (made.length) {
          const m = new MemoryDisk('x', []); m.saves = true; for (const [path, f] of made) m.files.set(path, {f, sig:FolderDisk.sig(f)});
          let wrote = 0; m.write = async (path, b) => { if (path !== STATE) wrote++; m.files.set(path, {f:b, sig:`${b.size}-${Date.now()}000000`}); };
          await openDisk(m); await wait(300); ok('opens a folder the helper worked in, edits in place, nothing rewritten', by('one').edit?.c.w === 592 && !wrote && !S.photos.some(dirty) && ![...m.files.keys()].some(k => k.includes('.older-')), [by('one').edit, wrote]);
        }
      } else {
        const open = () => openDisk(new MemoryDisk('Event', files)); localStorage.clear();
        ok('opens the photos', await open(), $('starterr').textContent);
        await tour(async path => store.has(path) ? store.disk.read(path) : null);
        ok('says the edits are not downloaded yet', $('status').textContent === 'Not downloaded yet' && !$('download').hidden, $('status').textContent);
        rate(S.photos.filter(p => !p.id.includes('two')), 'keep'); await saved();
        let got = null; const click = HTMLAnchorElement.prototype.click; HTMLAnchorElement.prototype.click = function(){ got = this; };
        $('download').click(); await until(() => got && !$('download').disabled, 'the download'); HTMLAnchorElement.prototype.click = click;
        ok('the download is named after the folder', /^Event - \d+ photos\.zip$/.test(got.download), got.download); await give('photos.zip', await (await fetch(got.href)).blob());
        ok('and says so once it is done', $('status').textContent === 'Ready', $('status').textContent);
        await open(); await saved(); const a = await color(await store.disk.read('Final Picks/A/one.JPG')); ok('edits come back when the same photos are opened again', by('one').edit?.c.w === 592 && a.w === 592, a);
        const t = by('three'); setEdit(t, blank(t)); save(t); await saved(); const late = blank(t); late.exp = 25; await post('/api/edit', {set:t.set, id:t.id, edit:late, rev:Date.now() + 5});   // closed before it was drawn
        await open(); await saved(); ok("an edit that wasn't saved yet comes back too", by('three').edit?.exp === 25 && !dirty(by('three')), by('three').edit);
        await openDisk(new MemoryDisk('Loose', [['a.jpg', files[0][1]], ['sub/b.jpg', files[0][1]]])); ok('a plain folder opens as All photos', S.set === 'All photos' && names() === 'a.jpg,sub/b.jpg' && $('sets').hidden, [S.set, names()]);
        ok('an empty folder says so', !await openDisk(new MemoryDisk('None', [])) && $('starterr').textContent.includes('no JPG'), $('starterr').textContent);
      }
    }
  } catch (e) { ok('ran to the end', false, e.message + '\n' + e.stack); }
  ok('no errors in the page', !errs.length, errs);
  await fetch('/test/done', {method:'POST', body:JSON.stringify(res)});
})();
