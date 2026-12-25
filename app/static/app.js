(function () {
  var countdown = document.querySelector('.countdown[data-target]');
  if (countdown) {
    var updateCountdown = function () {
      var target = new Date(countdown.dataset.target + 'T00:00:00');
      var now = new Date();
      var today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
      var totalDays = Math.ceil((target - today) / 86400000);
      if (totalDays < 0) {
        countdown.textContent = 'Datum erreicht';
        return;
      }
      var months = (target.getFullYear() - today.getFullYear()) * 12 + target.getMonth() - today.getMonth();
      if (months > 0) {
        var monthTarget = new Date(today.getFullYear(), today.getMonth() + months, today.getDate());
        if (monthTarget > target) months -= 1;
      }
      var base = new Date(today.getFullYear(), today.getMonth() + months, today.getDate());
      var remaining = Math.max(0, Math.ceil((target - base) / 86400000));
      var weeks = Math.floor(remaining / 7);
      var days = remaining % 7;
      countdown.textContent = 'Noch ' + months + ' Monat' + (months === 1 ? '' : 'e') + ', ' +
        weeks + ' Woche' + (weeks === 1 ? '' : 'n') + ', ' +
        days + ' Tag' + (days === 1 ? '' : 'e') +
        ' (' + totalDays + ' Tage insgesamt)';
    };
    updateCountdown();
    window.setInterval(updateCountdown, 60000);
  }
  var greeting = document.getElementById('greeting');
  var startTime = document.getElementById('start-time');
  var startDate = document.getElementById('start-date');
  if (greeting && startTime && startDate) {
    var berlinTime = new Intl.DateTimeFormat('de-DE', {
      timeZone: 'Europe/Berlin',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23'
    });
    var berlinDate = new Intl.DateTimeFormat('de-DE', {
      timeZone: 'Europe/Berlin',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      weekday: 'long'
    });
    var berlinHour = new Intl.DateTimeFormat('de-DE', {
      timeZone: 'Europe/Berlin',
      hour: '2-digit',
      hourCycle: 'h23'
    });
    var updateStartPage = function () {
      var now = new Date();
      var hourPart = berlinHour.formatToParts(now).find(function (part) { return part.type === 'hour'; });
      var hour = hourPart ? Number(hourPart.value) : 0;
      greeting.textContent = hour < 12 ? 'Guten Morgen' : hour < 18 ? 'Guten Mittag' : 'Guten Abend';
      startTime.textContent = berlinTime.format(now);
      var dateParts = berlinDate.formatToParts(now);
      var dateValues = {};
      dateParts.forEach(function (part) { dateValues[part.type] = part.value; });
      startDate.textContent = dateValues.day + '.' + dateValues.month + '.' + dateValues.year +
        ' – ' + dateValues.weekday;
    };
    updateStartPage();
    window.setInterval(updateStartPage, 1000);
  }

  document.querySelectorAll('.hidden').forEach(function (amount) {
    amount.setAttribute('data-alt', amount.textContent.trim().replace(/[0-9]/g, '•'));
  });

  function debounce(fn, ms) { var t; return function () { clearTimeout(t); t = setTimeout(fn, ms); }; }
  function params(form) {
    var p = new URLSearchParams();
    new FormData(form).forEach(function (v, k) { if (k !== 'csrf_token') p.append(k, v); });
    return p;
  }
  function getJSON(url, cb) {
    fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json(); }).then(cb).catch(function () {});
  }

  document.querySelectorAll('form[data-confirm]').forEach(function (f) {
    f.addEventListener('submit', function (ev) { if (!window.confirm(f.getAttribute('data-confirm'))) ev.preventDefault(); });
  });

  var ef = document.getElementById('entry-form');
  if (ef && ef.elements.category && ef.elements.cap_type && ef.elements.direction) {
    var out = document.getElementById('preview');
    var update = function () {
      var item = ef.elements.category.value === 'item';
      ef.querySelectorAll('.only-item').forEach(function (n) { n.hidden = !item; });
      ef.querySelectorAll('.only-money').forEach(function (n) { n.hidden = item; });
      var give = ef.elements.direction.value === 'give';
      ef.querySelectorAll('.only-give').forEach(function (n) { n.hidden = !give; });
      var ct = ef.elements.cap_type.value;
      document.getElementById('cap-row').hidden = ct === 'none';
      var p = params(ef);
      getJSON(ef.getAttribute('data-preview') + '?' + p.toString(), function (d) {
        if (d.error) { out.textContent = d.error; return; }
        out.textContent = 'Wochensatz ' + d.rate + ' – ' + d.rows.map(function (r) {
          return 'Nach ' + r.weeks + (r.weeks === 1 ? ' Woche: ' : ' Wochen: ') + r.text;
        }).join(' · ') + ' · ' + d.cap;
      });
    };
    var deb = debounce(update, 250);
    ef.addEventListener('input', deb); ef.addEventListener('change', deb);
    update();
  }

  var pf = document.getElementById('payment-form');
  if (pf) {
    var pout = document.getElementById('preview');
    var upd = function () {
      var ret = pf.elements.kind && pf.elements.kind.value === 'return';
      pf.querySelectorAll('.only-money').forEach(function (n) { n.hidden = ret; });
      pf.querySelectorAll('.only-return').forEach(function (n) { n.hidden = !ret; });
      var p = params(pf);
      var ex = pf.getAttribute('data-exclude');
      if (ex) p.append('exclude', ex);
      getJSON(pf.getAttribute('data-preview') + '?' + p.toString(), function (d) {
        if (d.error) { pout.textContent = 'Saldo vorher: ' + d.before + ' – ' + d.error; return; }
        var t = 'Saldo vorher: ' + d.before + ' → nachher: ' + d.after +
          ' (offener Aufpreis ' + d.open_surcharge + ', offene Hauptschuld ' + d.open_principal + ')';
        if (d.overpaid) t += ' – Überzahlt um ' + d.overpaid;
        pout.textContent = t;
      });
    };
    var dep = debounce(upd, 250);
    pf.addEventListener('input', dep); pf.addEventListener('change', dep);
    upd();
  }

  var alertPreview = document.getElementById('alert-preview');
  if (alertPreview) {
    var previewForm = alertPreview.closest('form');
    var previewAlerts = [];
    var previewIndex = 0;
    var previewTimer = null;

    function renderAlertPreview() {
      if (!previewAlerts.length) {
        alertPreview.textContent = '';
        alertPreview.hidden = true;
        return;
      }
      alertPreview.hidden = false;
      if (previewIndex >= previewAlerts.length) previewIndex = 0;
      var item = previewAlerts[previewIndex];
      var previewLevel = item.level || 'info';
      alertPreview.className = 'alert-preview alert-preview-' + previewLevel;
        alertPreview.innerHTML =
          '<strong>' + escapeAlertText(item.title) + '</strong>' +
          '<p>' + escapeAlertText(item.text) + '</p>' +
          '<div '+(previewAlerts.length < 2 ? 'hidden ' : '')+'class="alert-toast-nav">' +
            '<button type="button" id="preview-prev"' + (previewAlerts.length < 2 ? ' disabled' : '') + '>←</button>' +
            '<span class="alert-toast-count">' + (previewIndex + 1) + ' / ' + previewAlerts.length + '</span>' +
            '<button type="button" id="preview-next"' + (previewAlerts.length < 2 ? ' disabled' : '') + '>→</button>' +
          '</div>';

      document.getElementById('preview-prev').addEventListener('click', function () {
        previewIndex -= 1;
        if (previewIndex < 0) previewIndex = previewAlerts.length - 1;
        renderAlertPreview();
      });
      document.getElementById('preview-next').addEventListener('click', function () {
        previewIndex += 1;
        if (previewIndex >= previewAlerts.length) previewIndex = 0;
        renderAlertPreview();
      });
    }

    function escapeAlertText(value) {
      var div = document.createElement('div');
      div.textContent = value || '';
      return div.innerHTML;
    }

    function loadAlertPreview() {
      if (!previewForm) return;
      var p = new URLSearchParams();
      ['amount', 'stock_item_id'].forEach(function (name) {
        var el = previewForm.elements[name];
        if (el && el.value) p.append(name, el.value);
      });
      var categoryEl = previewForm.elements.category;
      var isItem = categoryEl ? categoryEl.value === 'item' : alertPreview.dataset.scope === 'loan';
      var quantityEl = previewForm.elements.quantity;
      var stockQtyEl = previewForm.elements.stock_qty;
      var piecesEl = previewForm.elements.pieces;
      if (isItem && quantityEl && quantityEl.value) p.append('quantity', quantityEl.value);
      if (!isItem && stockQtyEl && stockQtyEl.value) p.append('quantity', stockQtyEl.value);
      if (piecesEl && piecesEl.value) p.append('quantity', piecesEl.value);
      fetch(alertPreview.dataset.url + '?' + p.toString(), { credentials: 'same-origin', headers: { Accept: 'application/json' } })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          previewAlerts = d.alerts || [];
          if (previewIndex >= previewAlerts.length) previewIndex = 0;
          renderAlertPreview();
        })
        .catch(function () {});
    }

    function laterAlertPreview() {
      clearTimeout(previewTimer);
      previewTimer = setTimeout(loadAlertPreview, 250);
    }
    ['amount', 'pieces', 'quantity', 'stock_qty', 'stock_item_id', 'category', 'direction'].forEach(function (name) {
      var el = previewForm.elements[name];
      if (el) {
        el.addEventListener('input', laterAlertPreview);
        el.addEventListener('change', laterAlertPreview);
      }
    });
    loadAlertPreview();
  }

  var toastStack = document.getElementById('alert-toast-stack');
  if (toastStack) {
    var alerts = [];
    var alertIndex = 0;

    function renderAlert() {
      if (!alerts.length) {
        toastStack.hidden = true;
        toastStack.innerHTML = '';
        return;
      }
      if (alertIndex >= alerts.length) alertIndex = 0;
      if (alertIndex < 0) alertIndex = alerts.length - 1;
      var alert = alerts[alertIndex];
      toastStack.hidden = false;
      toastStack.innerHTML =
        '<div class="alert-toast alert-toast-' + (alert.level || 'info') + '">' +
          '<strong>' + escapeAlertText(alert.title) + '</strong>' +
          '<p>' + escapeAlertText(alert.text) + '</p>' +
          '<div '+(alerts.length < 2 ? 'hidden ' : '')+'class="alert-toast-nav">' +
            '<button type="button" id="alert-prev"' + (alerts.length < 2 ? ' disabled' : '') + ' aria-label="Vorheriger Alert">←</button>' +
            '<span class="alert-toast-count">' + (alertIndex + 1) + ' / ' + alerts.length +
              (alerts.length > 1 ? ' · weitere Alerts' : '') + '</span>' +
            '<button type="button" id="alert-next"' + (alerts.length < 2 ? ' disabled' : '') + ' aria-label="Nächster Alert">→</button>' +
          '</div>' +
          '<button type="button" id="alert-dismiss" class="alert-dismiss" aria-label="Alert schließen">×</button>' +
        '</div>';
      document.getElementById('alert-prev').addEventListener('click', function () {
        alertIndex -= 1;
        renderAlert();
      });
      document.getElementById('alert-next').addEventListener('click', function () {
        alertIndex += 1;
        renderAlert();
      });
      document.getElementById('alert-dismiss').addEventListener('click', function () {
        dismissAlert(alert.id);
      });
    }

    function escapeAlertText(value) {
      var div = document.createElement('div');
      div.textContent = value || '';
      return div.innerHTML;
    }

    function loadAlerts() {
      fetch('/alerts/active', { credentials: 'same-origin', headers: { Accept: 'application/json' } })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          alerts = data.alerts || [];
          renderAlert();
        })
        .catch(function () {});
    }

    function dismissAlert(id) {
      var token = document.querySelector('meta[name="csrf-token"]');
      fetch('/alerts/' + id + '/dismiss', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/x-www-form-urlencoded',
          'X-CSRF-Token': token ? token.getAttribute('content') : ''
        },
        body: ''
      }).then(function () {
        alerts.splice(alertIndex, 1);
        if (alertIndex >= alerts.length) alertIndex = Math.max(0, alerts.length - 1);
        renderAlert();
      }).catch(function () {});
    }

    loadAlerts();
    window.setInterval(loadAlerts, 30000);
  }
})();
