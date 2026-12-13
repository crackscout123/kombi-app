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
  const fail = (e) => {
    msg(e.name === 'NotAllowedError' ? 'Abgebrochen oder nicht erlaubt.' : e.message);
  };

  // Safari/iOS (< 17.4) verlangt, dass navigator.credentials.* synchron im Klick startet.
  // Darum werden die Optionen vorab geladen; der Klick-Handler ruft den Browser ohne await davor auf.
  // Nacheinander laden: die Challenges liegen im Cookie-Session-Store und würden sich sonst überschreiben.
  let regOpts = null;
  let authOpts = null;

  const loadReg = async () => {
    try {
      const o = await post('/register/options', {});
      o.challenge = dec(o.challenge);
      o.user.id = dec(o.user.id);
      (o.excludeCredentials || []).forEach((c) => { c.id = dec(c.id); });
      regOpts = o;
    } catch (e) { regOpts = null; fail(e); }
  };

  const loadAuth = async () => {
    try {
      const o = await post('/auth/options', {});
      o.challenge = dec(o.challenge);
      (o.allowCredentials || []).forEach((c) => { c.id = dec(c.id); });
      authOpts = o;
    } catch (e) { authOpts = null; fail(e); }
  };

  const register = () => {
    const label = document.getElementById('dev-label').value.trim();
    if (!label) { msg('Bitte einen Gerätenamen eingeben.'); return; }
    if (!regOpts) { msg('Wird vorbereitet … bitte gleich noch einmal tippen.'); loadReg(); return; }
    const publicKey = regOpts;
    regOpts = null;
    msg('');
    navigator.credentials.create({publicKey}).then(async (c) => {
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
      const r = await post('/register/verify', {credential, label, approve: ui.dataset.approve === '1'});
      if (r.status === 'approved') { location.reload(); return; }
      msg('Anfrage gesendet. Sobald ein Admin dieses Gerät freigibt, kannst du dich anmelden.');
    }).catch(fail).finally(loadReg);
  };

  const login = () => {
    if (!authOpts) { msg('Wird vorbereitet … bitte gleich noch einmal tippen.'); loadAuth(); return; }
    const publicKey = authOpts;
    authOpts = null;
    msg('');
    navigator.credentials.get({publicKey}).then(async (c) => {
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
    }).catch(fail).finally(loadAuth);
  };

  const reg = document.getElementById('dev-register');
  const log = document.getElementById('dev-login');
  if (reg) reg.addEventListener('click', register);
  if (log) log.addEventListener('click', login);
  (async () => {
    if (log) await loadAuth();
    if (reg) await loadReg();
  })();
})();
