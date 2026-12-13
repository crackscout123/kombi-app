(() => {
  const ui = document.getElementById('device-ui');
  const out = document.getElementById('dev-msg');
  if (!ui) return;
  const msg = (t) => { out.textContent = t; };
  if (!window.PublicKeyCredential) { msg('Dieser Browser unterstützt keine Passkeys (WebAuthn).'); return; }

  const base = ui.dataset.base.endsWith('/') ? ui.dataset.base.slice(0, -1) : ui.dataset.base;
  const dec = (s) => {
    s = s.replaceAll('-', '+').replaceAll('_', '/');
    while (s.length % 4) s += '=';
    return Uint8Array.from(atob(s), (c) => c.charCodeAt(0)).buffer;
  };
  const enc = (b) => btoa(String.fromCharCode(...new Uint8Array(b)))
    .replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');
  const post = async (path, body) => {
    const r = await fetch(base + path, {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRF-Token': ui.dataset.csrf},
      body: JSON.stringify(body),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.ok === false) throw new Error(j.error || 'Fehler ' + r.status);
    return j;
  };
  const run = (fn) => async () => {
    msg('');
    try { await fn(); } catch (e) {
      msg(e.name === 'NotAllowedError' ? 'Abgebrochen oder nicht erlaubt.' : e.message);
    }
  };

  const register = async () => {
    const label = document.getElementById('dev-label').value.trim();
    if (!label) { msg('Bitte einen Gerätenamen eingeben.'); return; }
    const approve = ui.dataset.approve === '1';
    const o = await post('/register/options', {label});
    o.challenge = dec(o.challenge);
    o.user.id = dec(o.user.id);
    (o.excludeCredentials || []).forEach((c) => { c.id = dec(c.id); });
    const c = await navigator.credentials.create({publicKey: o});
    const credential = {
      id: c.id, rawId: enc(c.rawId), type: c.type,
      response: {
        attestationObject: enc(c.response.attestationObject),
        clientDataJSON: enc(c.response.clientDataJSON),
        transports: c.response.getTransports ? c.response.getTransports() : [],
      },
      clientExtensionResults: c.getClientExtensionResults(),
      authenticatorAttachment: c.authenticatorAttachment,
    };
    const r = await post('/register/verify', {credential, approve});
    if (r.status === 'approved') { location.reload(); return; }
    msg('Anfrage gesendet. Sobald ein Admin dieses Gerät freigibt, kannst du dich anmelden.');
  };

  const login = async () => {
    const o = await post('/auth/options', {});
    o.challenge = dec(o.challenge);
    (o.allowCredentials || []).forEach((c) => { c.id = dec(c.id); });
    const c = await navigator.credentials.get({publicKey: o});
    const credential = {
      id: c.id, rawId: enc(c.rawId), type: c.type,
      response: {
        authenticatorData: enc(c.response.authenticatorData),
        clientDataJSON: enc(c.response.clientDataJSON),
        signature: enc(c.response.signature),
        userHandle: c.response.userHandle ? enc(c.response.userHandle) : null,
      },
      clientExtensionResults: c.getClientExtensionResults(),
      authenticatorAttachment: c.authenticatorAttachment,
    };
    const r = await post('/auth/verify', {credential, next: ui.dataset.next});
    location.href = r.next;
  };

  const reg = document.getElementById('dev-register');
  const log = document.getElementById('dev-login');
  if (reg) reg.addEventListener('click', run(register));
  if (log) log.addEventListener('click', run(login));
})();
