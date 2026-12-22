(function () {
  var form = document.getElementById('raffle-form');
  if (form) {
    var cnt = form.elements.winner_count, perm = form.elements.permanent;
    var rows = form.querySelectorAll('[data-place]');
    var sync = function () {
      var n = parseInt(cnt.value, 10) || 1;
      rows.forEach(function (r) { r.hidden = parseInt(r.dataset.place, 10) > n; });
      form.elements.start_date.disabled = perm.checked;
      form.elements.end_date.disabled = perm.checked;
    };
    cnt.addEventListener('input', sync);
    perm.addEventListener('change', sync);
    sync();
  }

  var panel = document.getElementById('raffle-panel');
  var ef = document.getElementById('entry-form');
  if (!panel || !ef) return;
  var checked = {}, counts = {}, timer = null;

  function val(n) { return ef.elements[n] ? ef.elements[n].value : ''; }
  function mk(tag, props) {
    var e = document.createElement(tag);
    Object.keys(props || {}).forEach(function (k) { e[k] = props[k]; });
    return e;
  }
  function fixExclusive(cb) {
    panel.querySelectorAll('input[name=raffle_ids]').forEach(function (o) {
      if (o === cb || o.disabled) return;
      if (cb.dataset.exclusive || o.dataset.exclusive) { o.checked = false; checked[o.value] = false; }
    });
  }
  function render(items) {
    panel.textContent = '';
    if (!items.length) return;
    panel.appendChild(mk('input', { type: 'hidden', name: 'raffle_panel', value: '1' }));
    panel.appendChild(mk('strong', { textContent: 'Verlosungen' }));
    items.forEach(function (it) {
      var auto = it.mode === 'auto';
      var on = auto ? true : (it.id in checked ? checked[it.id] : (panel.dataset.entry ? it.existing > 0 : true));
      var row = mk('label', {});
      row.style.display = 'block';
      var cb = mk('input', { type: 'checkbox', name: 'raffle_ids', value: it.id, checked: on, disabled: auto });
      cb.dataset.exclusive = it.exclusive ? '1' : '';
      cb.addEventListener('change', function () { checked[it.id] = cb.checked; if (cb.checked) fixExclusive(cb); });
      var num = mk('input', { type: 'number', name: 'tickets_' + it.id, min: 1, value: counts[it.id] || it.existing || 1 });
      if (it.remaining !== null) num.max = it.remaining;
      num.style.width = '5em';
      num.addEventListener('input', function () { counts[it.id] = num.value; });
      var info = ' ' + it.name + (auto ? ' – wird automatisch eingetragen' : '') +
        (it.exclusive ? ' (nicht kombinierbar)' : '') +
        (it.remaining !== null ? ' (noch max. ' + it.remaining + ' Lose)' : '') + ' – Lose: ';
      row.appendChild(cb);
      row.appendChild(document.createTextNode(info));
      row.appendChild(num);
      panel.appendChild(row);
    });
  }
  function load() {
    var p = new URLSearchParams({
      direction: val('direction'), amount: val('amount'), pieces: val('pieces'),
      occurred_on: val('occurred_on'), contact_id: val('contact_id'), entry_id: panel.dataset.entry || ''
    });
    fetch(panel.dataset.url + '?' + p.toString(), { credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) { render(d.items || []); })
      .catch(function () {});
  }
  function later() { clearTimeout(timer); timer = setTimeout(load, 300); }
  ['direction', 'amount', 'pieces', 'occurred_on', 'contact_id'].forEach(function (n) {
    if (ef.elements[n]) {
      ef.elements[n].addEventListener('input', later);
      ef.elements[n].addEventListener('change', later);
    }
  });
  load();
})();
