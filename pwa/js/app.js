const root = document.getElementById("root");

const state = {
  lang: new URLSearchParams(location.search).get("lang") === "en" ? "en" : "es",
  privacy: false,
  isDemo: false,
  user: null,
  view: "dashboard",
  year: new Date().getFullYear(),
  summary: null,
  pensionSummary: null,
  payrolls: [],
  pensions: [],
  oncallConfig: null,
  oncallShifts: [],
  oncallCallouts: [],
  oncallAudit: null,
  yearlyHistory: [],
  adminData: null,
  editingPension: null,
  unverifiedEmail: null,
  resetToken: null,
  mfaToken: null,
  authTab: "login",
  msg: null,
  msgType: "ok",
};

const NIF_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE";
function validateNif(raw) {
  const s = (raw || "").replace(/[\s.\-_/]+/g, "").toUpperCase();
  if (!/^(?:[0-9]{8}|[XYZ][0-9]{7})[A-Z]$/.test(s)) return false;
  const map = { X: "0", Y: "1", Z: "2" };
  const num = (map[s[0]] || s[0]) + s.slice(1, 8);
  return s[8] === NIF_LETTERS[parseInt(num, 10) % 23];
}

function eur(v) {
  const n = Number(v || 0);
  return `${n.toLocaleString("es-ES", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "include",
    headers: opts.body instanceof FormData ? {} : { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    let detail = "Error";
    try { detail = (await res.json()).detail || detail; } catch {}
    throw new Error(detail);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res;
}

function togglePrivacy() {
  state.privacy = !state.privacy;
  document.body.classList.toggle("privacy-mode", state.privacy);
  render();
}

async function loadWorkspace() {
  if (state.isDemo) {
    const d = await api(`/api/v1/demo?year=${state.year}`);
    state.user = d.user;
    state.payrolls = d.payrolls;
    state.summary = d.summary;
    state.pensionSummary = d.pension_summary;
    state.oncallAudit = d.oncall_audit;
    return;
  }
  const [me, sum, pays, pens, ocCfg, ocSh, ocAud] = await Promise.all([
    api("/api/v1/auth/me"),
    api(`/api/v1/fiscal/summary?year=${state.year}`),
    api(`/api/v1/payrolls?year=${state.year}`),
    api(`/api/v1/pensions?year=${state.year}`),
    api("/api/v1/oncall/config"),
    api("/api/v1/oncall/shifts"),
    api(`/api/v1/oncall/audit?year=${state.year}&month=${new Date().getMonth() + 1}`),
  ]);
  state.user = me.user;
  state.summary = sum.summary;
  state.pensionSummary = sum.pension_summary;
  state.yearlyHistory = sum.yearly_history || [];
  state.payrolls = pays.items;
  state.pensions = pens.items;
  state.oncallConfig = ocCfg.config;
  state.oncallShifts = ocSh.shifts;
  state.oncallCallouts = ocSh.callouts;
  state.oncallAudit = ocAud.audit;
}

function renderAuth() {
  const es = state.lang === "es";
  root.innerHTML = `
  <div class="auth-shell">
    <section class="brand-showcase">
      <div class="eyebrow">RGPD · POSTGRESQL RLS · LIRPF ESPAÑA</div>
      <div class="brand-row">
        <div class="brand-mark"><img src="/icon.svg" width="28" height="28" alt="Logo"/></div>
        <h1 class="brand-title">FiscalTracker</h1>
      </div>
      <p class="brand-sub">${es ? "Control integral de nóminas españolas, guardias, plan de pensiones y proyección real de IRPF con seguridad de grado bancario." : "Complete Spanish payroll analytics, on-call auditing, pension tax savings & GDPR bank-grade security."}</p>
      <div class="showcase-cards">
        <div class="mini-card"><h4>🔒 ${es ? "Cifrado + RLS" : "Encrypted + RLS"}</h4><p>${es ? "NIF cifrado en reposo y aislamiento por fila." : "Encrypted tax ID & strict row isolation."}</p></div>
        <div class="mini-card"><h4>⏱️ ${es ? "Auditor Guardias" : "On-Call Auditor"}</h4><p>${es ? "Importa .ics y concilia contra tu nómina." : "Import .ics & reconcile payslips."}</p></div>
        <div class="mini-card"><h4>📊 ${es ? "Renta & Beckham" : "IRPF & Beckham"}</h4><p>${es ? "18 CCAA, 2.º pagador y Excel AEAT." : "18 regions, 24% flat & AEAT Excel."}</p></div>
      </div>
    </section>

    <section class="auth-card">
      <div class="auth-top">
        <div style="display:flex;align-items:center;gap:0.55rem;">
          <img src="/icon.svg" width="26" height="26" alt="FiscalTracker"/>
          <strong>FiscalTracker</strong>
        </div>
        <div class="lang-pill">
          <button id="lang-es" class="${es ? "active" : ""}">ES</button>
          <button id="lang-en" class="${!es ? "active" : ""}">EN</button>
        </div>
      </div>

      ${state.msg ? `<div class="alert alert-${state.msgType}">${state.msg}</div>` : ""}

      ${state.mfaToken ? `
        <form id="mfa-form">
          <div class="field"><label>${es ? "Código 2FA (6 dígitos o recuperación)" : "2FA Code (6 digits or backup)"}</label><input id="mfa-code" required autocomplete="one-time-code" placeholder="123456"/></div>
          <button class="btn btn-primary" type="submit">${es ? "Verificar 2FA" : "Verify 2FA"}</button>
        </form>
      ` : `
        <button id="demo-btn" class="btn btn-secondary" style="margin-bottom:0.85rem;">👀 ${es ? "Probar Demo Interactiva (1 clic)" : "Try 1-Click Interactive Demo"}</button>
        <div class="tabs">
          <button id="tab-login" class="${state.authTab === "login" ? "active" : ""}">${es ? "Iniciar Sesión" : "Sign In"}</button>
          <button id="tab-reg" class="${state.authTab === "register" ? "active" : ""}">${es ? "Crear Cuenta" : "Sign Up"}</button>
        </div>
        ${state.authTab === "forgot" ? `
          <form id="forgot-form">
            <p style="font-size:0.88rem;color:var(--muted);margin-bottom:0.8rem;">${es ? "Te enviaremos un enlace de un solo uso para restablecer tu contraseña." : "We will email you a single-use link to reset your password."}</p>
            <div class="field"><label>${es ? "Correo electrónico" : "Email"}</label><input id="f-email" type="email" required/></div>
            <button class="btn btn-primary" type="submit">${es ? "Enviar enlace" : "Send link"}</button>
            <a href="#" id="back-login" style="display:block;margin-top:0.7rem;font-size:0.84rem;color:var(--emerald-bright);">← ${es ? "Volver" : "Back"}</a>
          </form>
        ` : state.authTab === "reset" ? `
          <form id="reset-form">
            <div class="field"><label>${es ? "Nueva contraseña (8+)" : "New password (8+)"}</label><input id="rp-pwd" type="password" minlength="8" required autocomplete="new-password"/></div>
            <button class="btn btn-primary" type="submit">${es ? "Cambiar contraseña" : "Change password"}</button>
          </form>
        ` : state.authTab === "login" ? `
          <form id="login-form">
            <div class="field"><label>${es ? "Correo electrónico" : "Email"}</label><input id="l-email" type="email" required placeholder="tu@empresa.es"/></div>
            <div class="field"><label>${es ? "Contraseña" : "Password"}</label><input id="l-pwd" type="password" required placeholder="••••••••"/></div>
            <button class="btn btn-primary" type="submit">${es ? "Entrar en mi espacio seguro" : "Sign in securely"}</button>
          </form>
          <div style="margin-top:0.6rem;font-size:0.84rem;display:flex;justify-content:space-between;gap:0.5rem;flex-wrap:wrap;">
            <a href="#" id="forgot-link" style="color:var(--emerald-bright);">${es ? "¿Olvidaste tu contraseña?" : "Forgot your password?"}</a>
            ${state.unverifiedEmail ? `<a href="#" id="resend-link" style="color:var(--amber);">${es ? "Reenviar correo de verificación" : "Resend verification email"}</a>` : ""}
          </div>
          ${window.PublicKeyCredential ? `<button id="passkey-login-btn" class="btn btn-secondary" style="margin-top:0.55rem;">🔐 ${es ? "Entrar con Passkey / Biometría" : "Sign in with Passkey / FaceID"}</button>` : ""}
        ` : `
          <form id="reg-form">
            <div class="field"><label>${es ? "Nombre completo" : "Full name"}</label><input id="r-name" required placeholder="Ana García"/></div>
            <div class="field-row">
              <div class="field"><label>${es ? "Correo" : "Email"}</label><input id="r-email" type="email" required placeholder="ana@empresa.es"/></div>
              <div class="field"><label>NIF / NIE</label><input id="r-nif" required placeholder="12345678Z"/><div id="nif-hint" class="nif-hint"></div></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Contraseña (8+)" : "Password (8+)"}</label><input id="r-pwd" type="password" minlength="8" required/></div>
              <div class="field"><label>${es ? "Comunidad" : "Region"}</label><select id="r-region"><option>Madrid</option><option>Cataluña</option><option>Andalucía</option><option>Comunidad Valenciana</option><option>Galicia</option><option>Estatal (Referencia)</option></select></div>
            </div>
            <button class="btn btn-primary" type="submit">${es ? "Crear cuenta segura" : "Create secure account"}</button>
          </form>
        `}
      `}
    </section>
  </div>`;

  document.getElementById("lang-es").onclick = () => { state.lang = "es"; render(); };
  document.getElementById("lang-en").onclick = () => { state.lang = "en"; render(); };

  if (state.mfaToken) {
    document.getElementById("mfa-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/v1/auth/2fa/verify-login", {
          method: "POST",
          body: JSON.stringify({ mfa_token: state.mfaToken, code: document.getElementById("mfa-code").value }),
        });
        state.mfaToken = null; state.msg = null;
        await loadWorkspace(); render();
      } catch (err) { state.msg = err.message; state.msgType = "err"; render(); }
    };
    return;
  }

  document.getElementById("tab-login").onclick = () => { state.authTab = "login"; state.msg = null; render(); };
  document.getElementById("tab-reg").onclick = () => { state.authTab = "register"; state.msg = null; render(); };
  document.getElementById("demo-btn").onclick = async () => {
    state.isDemo = true; state.msg = null;
    await loadWorkspace(); render();
  };

  const lf = document.getElementById("login-form");
  const forgotLink = document.getElementById("forgot-link");
  if (forgotLink) forgotLink.onclick = (e) => { e.preventDefault(); state.authTab = "forgot"; state.msg = null; render(); };
  const backLogin = document.getElementById("back-login");
  if (backLogin) backLogin.onclick = (e) => { e.preventDefault(); state.authTab = "login"; state.msg = null; render(); };
  const resendLink = document.getElementById("resend-link");
  if (resendLink) {
    resendLink.onclick = async (e) => {
      e.preventDefault();
      await api("/api/v1/auth/resend-verification", { method: "POST", body: JSON.stringify({ email: state.unverifiedEmail }) }).catch(() => {});
      state.msg = es ? "Si la cuenta existe y no está verificada, te hemos reenviado el correo." : "If the account exists and is unverified, we have resent the email.";
      state.msgType = "ok"; render();
    };
  }
  const ff = document.getElementById("forgot-form");
  if (ff) {
    ff.onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/v1/auth/forgot-password", { method: "POST", body: JSON.stringify({ email: document.getElementById("f-email").value }) }).catch(() => {});
      state.msg = es ? "Si el correo existe, recibirás un enlace para restablecer la contraseña." : "If the email exists, you will receive a reset link.";
      state.msgType = "ok"; state.authTab = "login"; render();
    };
  }
  const rsf = document.getElementById("reset-form");
  if (rsf) {
    rsf.onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/v1/auth/reset-password", { method: "POST", body: JSON.stringify({ token: state.resetToken, new_password: document.getElementById("rp-pwd").value }) });
        state.resetToken = null;
        state.msg = es ? "Contraseña actualizada. Ya puedes iniciar sesión." : "Password updated. You can now sign in.";
        state.msgType = "ok"; state.authTab = "login"; render();
      } catch (err) { state.msg = err.message; state.msgType = "err"; render(); }
    };
  }
  if (lf) {
    lf.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ email: document.getElementById("l-email").value, password: document.getElementById("l-pwd").value }),
        });
        if (res.mfa_required) { state.mfaToken = res.mfa_token; state.msg = null; render(); return; }
        state.msg = null; await loadWorkspace(); render();
      } catch (err) {
          state.msg = err.message; state.msgType = "err";
          state.unverifiedEmail = /confirmar tu correo/i.test(err.message) ? document.getElementById("l-email").value : null;
          render();
        }
    };
  }

  const rf = document.getElementById("reg-form");
  if (rf) {
    const nifInput = document.getElementById("r-nif");
    const nifHint = document.getElementById("nif-hint");
    nifInput.oninput = () => {
      const val = nifInput.value.trim();
      if (!val) { nifHint.textContent = ""; return; }
      const ok = validateNif(val);
      nifHint.className = `nif-hint ${ok ? "nif-ok" : "nif-bad"}`;
      nifHint.textContent = ok ? "✓ NIF/NIE válido (Módulo 23)" : "✗ Formato o letra de control incorrecta";
    };
    rf.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/v1/auth/register", {
          method: "POST",
          body: JSON.stringify({
            full_name: document.getElementById("r-name").value,
            email: document.getElementById("r-email").value,
            nif: nifInput.value,
            password: document.getElementById("r-pwd").value,
            autonomous_region: document.getElementById("r-region").value,
            annual_payments: 12,
          }),
        });
        if (res.requires_verification) {
          state.msg = "Revisa tu correo electrónico para activar la cuenta."; state.msgType = "ok"; state.authTab = "login"; render(); return;
        }
        state.msg = null; await loadWorkspace(); render();
      } catch (err) { state.msg = err.message; state.msgType = "err"; render(); }
    };
  }
}

const MONTHS_ES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function monthLabel(p) {
  const names = state.lang === "es" ? MONTHS_ES : MONTHS_EN;
  return `${names[(p.month || 1) - 1]}${p.is_extra_pay ? " ★" : ""}`;
}

function sortedPayrolls() {
  return [...state.payrolls].sort(
    (a, b) => a.year - b.year || a.month - b.month || Number(a.is_extra_pay) - Number(b.is_extra_pay),
  );
}

function shortEur(n) {
  return n >= 1000 ? `${(n / 1000).toFixed(1).replace(".", ",")}k` : String(Math.round(n));
}

function groupedBarChart(labels, series, es) {
  const W = 640, H = 260, L = 44, B = 34, T = 14, R = 8;
  const max = Math.max(1, ...series.flatMap((s) => s.values));
  const step = (W - L - R) / Math.max(labels.length, 1);
  const bw = Math.max(3, Math.min(22, (step * 0.8) / series.length));
  const y = (v) => T + (H - T - B) * (1 - v / max);
  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" style="width:100%;height:auto;">`;
  for (let i = 0; i <= 4; i++) {
    const v = (max * i) / 4;
    svg += `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(148,163,184,0.16)"/>`;
    svg += `<text x="${L - 6}" y="${y(v) + 4}" fill="#94A3B8" font-size="10" text-anchor="end">${shortEur(v)}</text>`;
  }
  labels.forEach((lab, i) => {
    const x0 = L + i * step + (step - bw * series.length) / 2;
    series.forEach((s, j) => {
      const v = s.values[i] || 0;
      svg += `<rect x="${x0 + j * bw}" y="${y(v)}" width="${bw - 1}" height="${H - B - y(v)}" rx="2" fill="${s.color}"><title>${s.name}: ${eur(v)}</title></rect>`;
    });
    svg += `<text x="${L + i * step + step / 2}" y="${H - 14}" fill="#94A3B8" font-size="10" text-anchor="middle">${lab}</text>`;
  });
  svg += "</svg>";
  const legend = series
    .map((s) => `<span style="display:inline-flex;align-items:center;gap:0.35rem;margin-right:0.9rem;font-size:0.8rem;color:var(--muted);"><i style="width:10px;height:10px;border-radius:2px;background:${s.color};display:inline-block;"></i>${s.name}</span>`)
    .join("");
  return `<div class="sensitive">${svg}</div><div style="margin-top:0.4rem;">${legend}</div>`;
}

function donutChart(parts) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  const r = 70, c = 2 * Math.PI * r;
  let offset = 0;
  let svg = `<svg viewBox="0 0 200 200" role="img" style="width:100%;max-width:220px;height:auto;"><g transform="rotate(-90 100 100)">`;
  parts.forEach((p) => {
    const len = (p.value / total) * c;
    svg += `<circle cx="100" cy="100" r="${r}" fill="none" stroke="${p.color}" stroke-width="28" stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-offset}"><title>${p.name}: ${eur(p.value)}</title></circle>`;
    offset += len;
  });
  svg += "</g></svg>";
  const legend = parts
    .map((p) => `<div style="font-size:0.82rem;color:var(--muted);"><i style="width:10px;height:10px;border-radius:2px;background:${p.color};display:inline-block;margin-right:0.4rem;"></i>${p.name}: <strong class="sensitive" style="color:var(--text);">${((p.value / total) * 100).toFixed(1)}%</strong></div>`)
    .join("");
  return `<div style="display:flex;flex-direction:column;align-items:center;gap:0.6rem;"><div class="sensitive">${svg}</div>${legend}</div>`;
}

function dashboardCharts(es) {
  const pays = sortedPayrolls();
  if (!pays.length) return "";
  const labels = pays.map(monthLabel);
  const C = { net: "#10B981", irpf: "#EF4444", ss: "#3B82F6", gross: "#F59E0B" };
  const num = (v) => Number(v || 0);
  const tot = pays.reduce(
    (a, p) => ({
      gross: a.gross + num(p.gross_salary),
      net: a.net + num(p.net_salary),
      irpf: a.irpf + num(p.irpf_amount),
      ss: a.ss + num(p.ss_contribution),
    }),
    { gross: 0, net: 0, irpf: 0, ss: 0 },
  );
  const monthly = groupedBarChart(
    labels,
    [
      { name: es ? "Neto" : "Net", color: C.net, values: pays.map((p) => num(p.net_salary)) },
      { name: "IRPF", color: C.irpf, values: pays.map((p) => num(p.irpf_amount)) },
      { name: es ? "Seg. Social" : "Social Sec.", color: C.ss, values: pays.map((p) => num(p.ss_contribution)) },
    ],
    es,
  );
  const donut = donutChart([
    { name: es ? "Neto" : "Net", color: C.net, value: tot.net },
    { name: "IRPF", color: C.irpf, value: tot.irpf },
    { name: es ? "Seg. Social" : "Social Sec.", color: C.ss, value: tot.ss },
  ]);
  const rows = pays
    .map(
      (p, i) => `<tr><td>${labels[i]}</td><td class="sensitive">${p.company_name}</td><td class="sensitive">${eur(p.gross_salary)}</td><td class="sensitive">${eur(p.net_salary)}</td><td class="sensitive">${eur(p.irpf_amount)}</td><td class="sensitive">${num(p.irpf_rate).toFixed(2)}%</td><td class="sensitive">${eur(p.ss_contribution)}</td></tr>`,
    )
    .join("");
  const table = `<div style="overflow-x:auto;"><table><thead><tr><th>${es ? "Mes" : "Month"}</th><th>${es ? "Empresa" : "Company"}</th><th>${es ? "Bruto" : "Gross"}</th><th>${es ? "Neto" : "Net"}</th><th>IRPF</th><th>${es ? "Tipo" : "Rate"}</th><th>SS</th></tr></thead><tbody>${rows}</tbody><tfoot><tr style="font-weight:700;"><td colspan="2">YTD</td><td class="sensitive">${eur(tot.gross)}</td><td class="sensitive">${eur(tot.net)}</td><td class="sensitive">${eur(tot.irpf)}</td><td class="sensitive">${tot.gross ? ((tot.irpf / tot.gross) * 100).toFixed(2) : "0.00"}%</td><td class="sensitive">${eur(tot.ss)}</td></tr></tfoot></table></div>`;
  let yoy = "";
  if (state.yearlyHistory.length > 1) {
    yoy = `<div class="panel"><h3>📈 ${es ? "Comparativa Interanual (Bruto · Neto · IRPF)" : "Year-over-Year (Gross · Net · IRPF)"}</h3>${groupedBarChart(
      state.yearlyHistory.map((h) => String(h.year)),
      [
        { name: es ? "Bruto" : "Gross", color: C.gross, values: state.yearlyHistory.map((h) => num(h.gross)) },
        { name: es ? "Neto" : "Net", color: C.net, values: state.yearlyHistory.map((h) => num(h.net)) },
        { name: "IRPF", color: C.irpf, values: state.yearlyHistory.map((h) => num(h.irpf)) },
      ],
      es,
    )}</div>`;
  }
  return `
    <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:0.9rem;margin-bottom:0.9rem;">
      <div class="panel" style="margin-bottom:0;"><h3>📊 ${es ? "Desglose Mensual: Neto, IRPF y Seguridad Social" : "Monthly Breakdown: Net, IRPF & Social Security"}</h3>${monthly}</div>
      <div class="panel" style="margin-bottom:0;"><h3>🍩 ${es ? "Distribución Acumulada YTD" : "YTD Distribution"}</h3>${donut}</div>
    </div>
    ${yoy}
    <div class="panel"><h3>🗓️ ${es ? "Detalle Mes a Mes" : "Month-by-Month Detail"}</h3>${table}</div>`;
}

function renderApp() {
  const s = state.summary;
  const pen = state.pensionSummary;
  const aud = state.oncallAudit;
  const es = state.lang === "es";

  const navs = [
    ["dashboard", "📊", es ? "Dashboard" : "Dashboard"],
    ["oncall", "⏱️", es ? "Guardias" : "On-Call"],
    ["pensions", "🏦", es ? "Pensiones" : "Pensions"],
    ["payrolls", "📄", es ? "Nóminas" : "Payslips"],
    ["profile", "🛡️", es ? "Seguridad" : "Security"],
  ];
  const isAdmin = !state.isDemo && state.user.role === "admin";
  if (isAdmin) navs.push(["admin", "⚙️", "Admin"]);
  if (!navs.some((n) => n[0] === state.view)) state.view = "dashboard";

  let bodyHtml = "";
  if (state.view === "dashboard" && s) {
    const q4Margin = pen ? Number(pen.remaining_individual_margin || 0) : 0;
    bodyHtml = `
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">${es ? "Bruto YTD" : "Gross YTD"}</div><div class="kpi-val sensitive">${eur(s.total_gross)}</div><div class="kpi-sub">${s.payrolls_count} nóminas · ${s.distinct_payers} pagador(es)</div></div>
        <div class="kpi-card"><div class="kpi-label">${es ? "Neto YTD" : "Net YTD"}</div><div class="kpi-val sensitive">${eur(s.total_net)}</div></div>
        <div class="kpi-card"><div class="kpi-label">${es ? "IRPF Retenido" : "IRPF Withheld"}</div><div class="kpi-val sensitive">${eur(s.total_irpf)}</div><div class="kpi-sub">${s.effective_irpf_rate}%</div></div>
        <div class="kpi-card"><div class="kpi-label">${es ? "Renta Estimada" : "Est. Renta"}</div><div class="kpi-val sensitive">${eur(s.projected_renta_delta)}</div><div class="kpi-sub">${s.retention_label}</div></div>
      </div>
      ${s.multi_payer_alert ? `<div class="alert alert-warn">⚠️ ${s.multi_payer_alert}</div>` : ""}
      ${q4Margin > 0 ? `<div class="alert alert-ok">🎯 <strong>Alerta Q4:</strong> Te quedan <span class="sensitive">${eur(q4Margin)}</span> de margen en tu Plan de Pensiones individual (ahorro estimado actual: <span class="sensitive">${eur(pen.estimated_tax_savings_eur)}</span>).</div>` : ""}
      ${dashboardCharts(es)}
      <div class="panel">
        <h3>📑 ${es ? "Exportación Listo para la Renta (Casillas AEAT)" : "Tax-Ready Exports (AEAT Modelo 100)"}</h3>
        <div style="display:flex;gap:0.65rem;flex-wrap:wrap;">
          ${!state.isDemo ? `
            <a class="btn btn-primary btn-sm" href="/api/v1/fiscal/report.pdf?year=${state.year}">⬇️ PDF Modelo 100</a>
            <a class="btn btn-secondary btn-sm" href="/api/v1/fiscal/report.xlsx?year=${state.year}">⬇️ Excel (.xlsx)</a>
          ` : `<span style="color:var(--muted);font-size:0.86rem;">${es ? "Crea una cuenta para descargar PDF/Excel de tus datos reales." : "Sign up to download PDF/Excel for your real payslips."}</span>`}
        </div>
      </div>
    `;
  } else if (state.view === "oncall") {
    bodyHtml = `
      <div class="panel">
        <h3>⏱️ ${es ? "Auditor de Guardias y Conciliación" : "On-Call & Overtime Reconciliation"}</h3>
        ${aud ? `
          <div class="kpi-grid">
            <div class="kpi-card"><div class="kpi-label">Días Guardia</div><div class="kpi-val">${aud.standby_days}</div></div>
            <div class="kpi-card"><div class="kpi-label">Horas Extra</div><div class="kpi-val">${aud.overtime_hours} h</div></div>
            <div class="kpi-card"><div class="kpi-label">Devengo Teórico</div><div class="kpi-val sensitive">${eur(aud.theoretical_total_eur)}</div></div>
            <div class="kpi-card"><div class="kpi-label">Diferencia Nómina</div><div class="kpi-val sensitive">${eur(aud.discrepancy_eur)}</div><div class="kpi-sub">${aud.status}</div></div>
          </div>
          ${aud.hr_claim_draft ? `<div class="alert alert-warn"><strong>Borrador Reclamación RRHH:</strong><pre style="white-space:pre-wrap;margin-top:0.4rem;font-family:inherit;">${aud.hr_claim_draft}</pre></div>` : ""}
        ` : ""}
        ${!state.isDemo ? `
          <form id="ics-form" style="margin-top:1rem;">
            <div class="field"><label>Importar calendario de guardias (.ics)</label><input id="ics-file" type="file" accept=".ics" required/></div>
            <button class="btn btn-primary btn-sm" type="submit">📅 Importar .ics</button>
          </form>
        ` : ""}
      </div>
    `;
  } else if (state.view === "pensions") {
    bodyHtml = `
      <div class="panel">
        <h3>🏦 ${es ? "Plan de Pensiones" : "Pension Plan"} (${state.year})</h3>
        ${pen ? `<p style="margin-bottom:0.8rem;">Aportado: <strong class="sensitive">${eur(pen.total_contributed || pen.individual_contributed)}</strong> · Ahorro fiscal IRPF estimado: <strong class="sensitive">${eur(pen.estimated_tax_savings_eur)}</strong></p>` : ""}
        ${!state.isDemo ? (() => {
          const ed = state.editingPension;
          const today = new Date().toISOString().slice(0, 10);
          return `
          ${ed ? `<div class="alert alert-warn" style="margin-bottom:0.8rem;">✏️ ${es ? "Editando aportación" : "Editing contribution"} · <a href="#" id="pen-cancel-edit" style="color:var(--emerald-bright);">${es ? "Cancelar" : "Cancel"}</a></div>` : ""}
          <form id="pen-form" class="field-row">
            <div class="field"><label>${es ? "Importe (€)" : "Amount (€)"}</label><input id="pen-amt" type="number" step="0.01" min="0.01" required value="${ed ? ed.amount : ""}"/></div>
            <div class="field"><label>${es ? "Fecha" : "Date"}</label><input id="pen-date" type="date" required value="${ed ? ed.contribution_date : today}"/></div>
            <div class="field"><label>${es ? "Tipo" : "Type"}</label><select id="pen-type" class="year-select" style="margin-top:0;"><option value="individual" ${ed && ed.plan_type === "individual" || !ed ? "selected" : ""}>${es ? "Individual" : "Individual"}</option><option value="employer_promoted" ${ed && ed.plan_type === "employer_promoted" ? "selected" : ""}>${es ? "Promovido por empresa" : "Employer-promoted"}</option></select></div>
            <div class="field"><label>${es ? "Entidad" : "Provider"}</label><input id="pen-prov" placeholder="Indexa / MyInvestor" value="${ed ? ed.provider_name : ""}"/></div>
            <button class="btn btn-primary btn-sm" type="submit">${ed ? (es ? "💾 Guardar cambios" : "💾 Save changes") : (es ? "➕ Registrar aportación" : "➕ Add contribution")}</button>
          </form>`;
        })() : ""}
      </div>
      ${!state.isDemo ? `
      <div class="panel">
        <h3>📋 ${es ? "Aportaciones registradas" : "Registered contributions"} (${state.year})</h3>
        ${state.pensions.length ? `<div style="overflow-x:auto;"><table><thead><tr><th>${es ? "Fecha" : "Date"}</th><th>${es ? "Tipo" : "Type"}</th><th>${es ? "Entidad" : "Provider"}</th><th>${es ? "Importe" : "Amount"}</th><th></th></tr></thead><tbody>
          ${state.pensions.map((c) => `<tr><td>${c.contribution_date}</td><td>${c.plan_type === "individual" ? (es ? "Individual" : "Individual") : (es ? "Empresa" : "Employer")}</td><td class="sensitive">${c.provider_name || "—"}</td><td class="sensitive">${eur(c.amount)}</td><td style="white-space:nowrap;"><button class="btn btn-secondary btn-sm" data-edit-pen="${c.id}" title="${es ? "Editar" : "Edit"}">✏️</button> <button class="btn btn-danger btn-sm" data-del-pen="${c.id}" title="${es ? "Eliminar" : "Delete"}">🗑️</button></td></tr>`).join("")}
        </tbody></table></div>` : `<p style="color:var(--muted);font-size:0.86rem;">${es ? "Aún no has registrado aportaciones este año." : "No contributions registered for this year yet."}</p>`}
      </div>` : ""}
    `;
  } else if (state.view === "payrolls") {
    bodyHtml = `
      <div class="panel">
        <h3>📄 ${es ? "Subida Masiva (Bulk PDF)" : "Bulk PDF Upload"}</h3>
        ${!state.isDemo ? `
          <form id="bulk-pdf-form" style="display:flex;gap:0.7rem;flex-wrap:wrap;align-items:center;">
            <input id="pdf-files" type="file" accept=".pdf" multiple required/>
            <button class="btn btn-primary btn-sm" type="submit">📤 Procesar lote PDF</button>
          </form>
        ` : `<p style="color:var(--muted);font-size:0.86rem;">Modo demo de solo lectura.</p>`}
      </div>
      <div class="panel">
        <h3>📑 ${es ? "Historial de Nóminas" : "Payslip History"}</h3>
        <table><thead><tr><th>Periodo</th><th>Empresa</th><th>Bruto</th><th>IRPF</th><th>Neto</th></tr></thead><tbody>
        ${state.payrolls.map((p) => `<tr><td>${p.year}-${String(p.month).padStart(2, "0")}</td><td class="sensitive">${p.company_name}</td><td class="sensitive">${eur(p.gross_salary)}</td><td class="sensitive">${eur(p.irpf_amount)}</td><td class="sensitive">${eur(p.net_salary)}</td></tr>`).join("")}
        </tbody></table>
      </div>
    `;
  } else if (state.view === "admin" && isAdmin) {
    const ad = state.adminData;
    const m = ad ? ad.metrics : null;
    bodyHtml = ad ? `
      <div class="kpi-grid">
        <div class="kpi-card"><div class="kpi-label">${es ? "Usuarios" : "Users"}</div><div class="kpi-val">${m.total_users}</div></div>
        <div class="kpi-card"><div class="kpi-label">${es ? "Verificados" : "Verified"}</div><div class="kpi-val">${m.verified_users}</div></div>
        <div class="kpi-card"><div class="kpi-label">${es ? "Sin verificar" : "Unverified"}</div><div class="kpi-val">${m.unverified_users}</div></div>
        <div class="kpi-card"><div class="kpi-label">${es ? "Nóminas" : "Payslips"}</div><div class="kpi-val">${m.total_payrolls_stored}</div></div>
      </div>
      <div class="panel"><h3>👥 ${es ? "Directorio minimizado (RGPD)" : "Minimized directory (GDPR)"}</h3>
        <div style="overflow-x:auto;"><table><thead><tr><th>Email</th><th>NIF</th><th>Rol</th><th>${es ? "Verificado" : "Verified"}</th><th>${es ? "Nóminas" : "Payslips"}</th><th></th></tr></thead><tbody>
        ${ad.users.map((u) => `<tr><td class="sensitive">${u.email}</td><td class="sensitive">${u.masked_nif}</td><td>${u.role}</td><td>${u.is_email_verified ? "✅" : "⏳"}</td><td>${u.payrolls_count}</td><td>${u.user_id === state.user.user_id ? "" : `<button class="btn btn-danger btn-sm" data-del-user="${u.user_id}">🗑️</button>`}</td></tr>`).join("")}
        </tbody></table></div>
      </div>
      <div class="panel"><h3>📜 ${es ? "Registro de auditoría (sin PII)" : "Audit log (no PII)"}</h3>
        <div style="overflow-x:auto;"><table><thead><tr><th>${es ? "Fecha" : "Date"}</th><th>${es ? "Acción" : "Action"}</th><th>${es ? "Detalle" : "Details"}</th></tr></thead><tbody>
        ${ad.audit_logs.map((l) => `<tr><td>${new Date(l.created_at).toLocaleString(es ? "es-ES" : "en-GB")}</td><td>${l.action}</td><td>${l.details}</td></tr>`).join("")}
        </tbody></table></div>
      </div>
    ` : `<div class="panel">${es ? "Cargando…" : "Loading…"}</div>`;
  } else {
    bodyHtml = `
      <div class="panel">
        <h3>🛡️ ${es ? "Perfil, 2FA y Derechos RGPD" : "Profile, 2FA & GDPR Rights"}</h3>
        <p style="margin-bottom:0.8rem;">NIF: <strong class="sensitive">${state.user.nif}</strong> · Región: <strong>${state.user.autonomous_region}</strong> · 2FA: <strong>${state.user.totp_enabled ? "✅ Activo" : "⏳ Inactivo"}</strong></p>
        ${!state.isDemo ? `
          <div style="display:flex;gap:0.65rem;flex-wrap:wrap;">
            <button id="setup-2fa-btn" class="btn btn-secondary btn-sm">🔐 Configurar 2FA (TOTP)</button>
            <a class="btn btn-secondary btn-sm" href="/api/v1/fiscal/export.json">📦 Exportar JSON (Art. 20 RGPD)</a>
            <button id="logout-all-btn" class="btn btn-secondary btn-sm">🚪 Cerrar todas las sesiones</button>
          </div>
          <div id="totp-box" style="margin-top:1rem;"></div>
        ` : ""}
      </div>
    `;
  }

  root.innerHTML = `
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand-row"><img src="/icon.svg" width="28" height="28"/><strong>FiscalTracker</strong></div>
      <div class="panel" style="margin:0;padding:0.8rem;display:grid;gap:0.3rem;">
        <div style="display:flex;align-items:center;gap:0.4rem;flex-wrap:wrap;"><strong>${state.user.full_name}</strong>${isAdmin ? `<span style="background:rgba(245,158,11,0.18);color:var(--amber);border-radius:6px;padding:0.1rem 0.4rem;font-size:0.7rem;font-weight:700;">ADMIN</span>` : ""}</div>
        <div class="sensitive" style="font-size:0.8rem;color:var(--muted);word-break:break-all;">${state.user.email}</div>
        <div style="font-size:0.8rem;color:var(--muted);">${state.isDemo ? "🧪 DEMO" : `🔒 NIF <span class="sensitive">${state.user.nif}</span>`}</div>
        <div style="font-size:0.8rem;color:var(--muted);">${state.user.autonomous_region} · ${state.user.annual_payments} ${es ? "pagas" : "payments"}${state.user.is_beckham_regime ? " · Beckham 24%" : ""}</div>
        <select id="year-select" aria-label="${es ? "Ejercicio fiscal" : "Fiscal year"}" class="year-select">${[0, 1, 2, 3, 4].map((i) => { const y = new Date().getFullYear() - i; return `<option value="${y}" ${y === state.year ? "selected" : ""}>${es ? "Ejercicio" : "Fiscal year"} ${y}</option>`; }).join("")}</select>
      </div>
      ${navs.map(([id, icon, lbl]) => `<button class="nav-item ${state.view === id ? "active" : ""}" data-nav="${id}">${icon} ${lbl}</button>`).join("")}
      <div style="margin-top:auto;display:grid;gap:0.5rem;">
        <button id="privacy-btn" class="btn btn-secondary btn-sm">${state.privacy ? "🙈 Quitar Blur" : "👁️ Modo Privacidad"}</button>
        <button id="exit-btn" class="btn btn-danger btn-sm">${state.isDemo ? "Salir de Demo" : "Cerrar sesión"}</button>
      </div>
    </aside>
    <main class="main-area">
      <div class="topbar">
        <h2>${navs.find((n) => n[0] === state.view)[2]} · ${state.year}</h2>
        <div style="display:flex;gap:0.5rem;align-items:center;">
          <button id="m-privacy-btn" class="btn btn-secondary btn-sm">${state.privacy ? "🙈" : "👁️"}</button>
        </div>
      </div>
      ${state.isDemo ? `<div class="alert alert-ok">🧪 <strong>Sandbox Demo 2.0:</strong> Datos sintéticos en memoria (2 pagadores, guardia con discrepancia y plan de pensiones).</div>` : ""}
      ${bodyHtml}
    </main>
    <nav class="bottom-nav">
      ${navs.map(([id, icon, lbl]) => `<button class="${state.view === id ? "active" : ""}" data-nav="${id}"><span>${icon}</span><span>${lbl}</span></button>`).join("")}
    </nav>
  </div>`;

  document.querySelectorAll("[data-nav]").forEach((el) => {
    el.onclick = async () => {
      state.view = el.getAttribute("data-nav");
      if (state.view === "admin") {
        state.adminData = null;
        render();
        try { state.adminData = await api("/api/v1/admin/overview"); } catch (e) { state.view = "dashboard"; }
      }
      render();
    };
  });
  const yearSel = document.getElementById("year-select");
  if (yearSel) {
    yearSel.onchange = async () => {
      state.year = Number(yearSel.value);
      await loadWorkspace();
      render();
    };
  }
  document.querySelectorAll("[data-del-user]").forEach((b) => {
    b.onclick = async () => {
      if (!confirm(state.lang === "es" ? "¿Eliminar esta cuenta y todos sus datos? (Art. 17 RGPD)" : "Delete this account and all its data? (GDPR Art. 17)")) return;
      await api(`/api/v1/admin/users/${b.getAttribute("data-del-user")}`, { method: "DELETE" });
      state.adminData = await api("/api/v1/admin/overview");
      render();
    };
  });
  document.getElementById("privacy-btn").onclick = togglePrivacy;
  document.getElementById("m-privacy-btn").onclick = togglePrivacy;
  document.getElementById("exit-btn").onclick = async () => {
    if (!state.isDemo) await api("/api/v1/auth/logout", { method: "POST" }).catch(() => {});
    state.isDemo = false; state.user = null; render();
  };

  const bulkForm = document.getElementById("bulk-pdf-form");
  if (bulkForm) {
    bulkForm.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData();
      for (const f of document.getElementById("pdf-files").files) fd.append("files", f);
      await api("/api/v1/payrolls/upload", { method: "POST", body: fd });
      await loadWorkspace(); render();
    };
  }
  const icsForm = document.getElementById("ics-form");
  if (icsForm) {
    icsForm.onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData();
      fd.append("file", document.getElementById("ics-file").files[0]);
      await api("/api/v1/oncall/import-ics", { method: "POST", body: fd });
      await loadWorkspace(); render();
    };
  }
  const penForm = document.getElementById("pen-form");
  if (penForm) {
    penForm.onsubmit = async (e) => {
      e.preventDefault();
      const ed = state.editingPension;
      const dateVal = document.getElementById("pen-date").value;
      try {
        await api(ed ? `/api/v1/pensions/${ed.id}` : "/api/v1/pensions", {
          method: ed ? "PUT" : "POST",
          body: JSON.stringify({
            fiscal_year: ed ? ed.fiscal_year : Number(dateVal.slice(0, 4)) || state.year,
            contribution_date: dateVal,
            plan_type: document.getElementById("pen-type").value,
            amount: document.getElementById("pen-amt").value,
            provider_name: document.getElementById("pen-prov").value,
            notes: ed ? ed.notes : "",
          }),
        });
      } catch (err) {
        alert(err.message);
        return;
      }
      state.editingPension = null;
      await loadWorkspace(); render();
    };
  }
  const penCancel = document.getElementById("pen-cancel-edit");
  if (penCancel) {
    penCancel.onclick = (e) => { e.preventDefault(); state.editingPension = null; render(); };
  }
  document.querySelectorAll("[data-edit-pen]").forEach((b) => {
    b.onclick = () => {
      state.editingPension = state.pensions.find((c) => c.id === b.getAttribute("data-edit-pen")) || null;
      render();
      window.scrollTo({ top: 0, behavior: "smooth" });
    };
  });
  document.querySelectorAll("[data-del-pen]").forEach((b) => {
    b.onclick = async () => {
      if (!confirm(state.lang === "es" ? "¿Eliminar esta aportación?" : "Delete this contribution?")) return;
      await api(`/api/v1/pensions/${b.getAttribute("data-del-pen")}`, { method: "DELETE" });
      if (state.editingPension && state.editingPension.id === b.getAttribute("data-del-pen")) state.editingPension = null;
      await loadWorkspace(); render();
    };
  });
  const s2fa = document.getElementById("setup-2fa-btn");
  if (s2fa) {
    s2fa.onclick = async () => {
      const data = await api("/api/v1/auth/2fa/setup", { method: "POST" });
      document.getElementById("totp-box").innerHTML = `
        <div style="background:#fff;padding:0.75rem;border-radius:12px;width:fit-content;margin-bottom:0.75rem;">${data.qr_svg}</div>
        <form id="confirm-2fa-form" style="display:flex;gap:0.5rem;">
          <input id="c2fa-code" placeholder="Código 6 dígitos" required/>
          <button class="btn btn-primary btn-sm" type="submit">Activar 2FA</button>
        </form>`;
      document.getElementById("confirm-2fa-form").onsubmit = async (ev) => {
        ev.preventDefault();
        const res = await api("/api/v1/auth/2fa/confirm", {
          method: "POST",
          body: JSON.stringify({ code: document.getElementById("c2fa-code").value }),
        });
        alert("Códigos de recuperación (guárdalos):\n" + res.recovery_codes.join("\n"));
        await loadWorkspace(); render();
      };
    };
  }
  const lall = document.getElementById("logout-all-btn");
  if (lall) {
    lall.onclick = async () => {
      await api("/api/v1/auth/logout-all", { method: "POST" });
      state.user = null; render();
    };
  }
}

function render() {
  if (!state.user) renderAuth();
  else renderApp();
}

(async () => {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  const qp = new URLSearchParams(location.search);
  const verifyToken = qp.get("verify_token");
  const resetToken = qp.get("reset_token");
  if (verifyToken || resetToken) history.replaceState(null, "", location.pathname);
  if (verifyToken) {
    const es = state.lang === "es";
    try {
      await api("/api/v1/auth/verify-email", { method: "POST", body: JSON.stringify({ token: verifyToken }) });
      state.msg = es ? "✅ Correo verificado. Ya puedes iniciar sesión." : "✅ Email verified. You can now sign in.";
      state.msgType = "ok";
    } catch (err) { state.msg = err.message; state.msgType = "err"; }
  }
  if (resetToken) { state.resetToken = resetToken; state.authTab = "reset"; }
  if (qp.get("demo") === "1") {
    state.isDemo = true;
    await loadWorkspace().catch(() => {});
  } else {
    await loadWorkspace().catch(() => { state.user = null; });
  }
  render();
})();
