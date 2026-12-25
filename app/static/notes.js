(() => {
  document.querySelectorAll('form[data-confirm]').forEach(f =>
    f.addEventListener('submit', e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));

  const title = document.getElementById('n-title');
  if (!title) return;
  const body = document.getElementById('n-body');
  const prev = document.getElementById('n-preview');
  const status = document.getElementById('n-status');
  const csrf = document.querySelector('meta[name=csrf-token]').content;
  let timer = null;

  async function save() {
    const fd = new FormData();
    fd.append('csrf_token', csrf);
    fd.append('title', title.value);
    fd.append('body', body.value);
    status.textContent = 'Speichere…';
    try {
      const r = await fetch(title.dataset.save, { method: 'POST', body: fd });
      status.textContent = r.ok ? 'Gespeichert' : 'Fehler beim Speichern';
    } catch { status.textContent = 'Offline – nicht gespeichert'; }
  }
  const queue = () => { status.textContent = '…'; clearTimeout(timer); timer = setTimeout(save, 800); };
  title.addEventListener('input', queue);
  body.addEventListener('input', queue);
  window.addEventListener('beforeunload', () => { if (timer) { clearTimeout(timer); save(); } });

  function wrap(l, r = l) {
    const s = body.selectionStart, e = body.selectionEnd, t = body.value;
    body.value = t.slice(0, s) + l + t.slice(s, e) + r + t.slice(e);
    body.setSelectionRange(s + l.length, e + l.length);
    body.focus(); queue();
  }
  function prefix(p) {
    const s = body.selectionStart, t = body.value;
    const ls = t.lastIndexOf('\n', s - 1) + 1;
    body.value = t.slice(0, ls) + p + t.slice(ls);
    body.setSelectionRange(s + p.length, s + p.length);
    body.focus(); queue();
  }
  const actions = { b: () => wrap('**'), i: () => wrap('*'), h: () => prefix('# '),
                    ul: () => prefix('- '), todo: () => prefix('- [ ] ') };
  document.getElementById('n-toolbar').addEventListener('click', e => {
    const f = e.target.closest('[data-fmt]');
    if (f) actions[f.dataset.fmt]();
  });

  function inline(parent, text) {
    text.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/).forEach(p => {
      let el;
      if (/^\*\*[^*]+\*\*$/.test(p)) { el = document.createElement('strong'); el.textContent = p.slice(2, -2); }
      else if (/^\*[^*]+\*$/.test(p)) { el = document.createElement('em'); el.textContent = p.slice(1, -1); }
      else el = document.createTextNode(p);
      parent.appendChild(el);
    });
  }
  function render() {
    prev.replaceChildren();
    let ul = null;
    body.value.split('\n').forEach((line, idx) => {
      let m;
      if ((m = line.match(/^- \[( |x)\] (.*)/i))) {
        if (!ul) prev.appendChild(ul = document.createElement('ul'));
        const li = document.createElement('li'), cb = document.createElement('input');
        cb.type = 'checkbox'; cb.checked = m[1].toLowerCase() === 'x';
        cb.addEventListener('change', () => {
          const L = body.value.split('\n');
          L[idx] = (cb.checked ? '- [x] ' : '- [ ] ') + m[2];
          body.value = L.join('\n'); queue(); render();
        });
        const sp = document.createElement('span'); if (cb.checked) sp.className = 'done';
        inline(sp, ' ' + m[2]); li.append(cb, sp); ul.appendChild(li); return;
      }
      if ((m = line.match(/^- (.*)/))) {
        if (!ul) prev.appendChild(ul = document.createElement('ul'));
        const li = document.createElement('li'); inline(li, m[1]); ul.appendChild(li); return;
      }
      ul = null;
      if ((m = line.match(/^(#{1,3}) (.*)/))) {
        const h = document.createElement('h' + (m[1].length + 1)); inline(h, m[2]); prev.appendChild(h);
      } else { const p = document.createElement('p'); inline(p, line); prev.appendChild(p); }
    });
  }
  document.getElementById('n-toggle').addEventListener('click', e => {
    const show = prev.hidden;
    if (show) render();
    prev.hidden = !show; body.hidden = show;
    e.target.textContent = show ? 'Bearbeiten' : 'Vorschau';
  });
})();
