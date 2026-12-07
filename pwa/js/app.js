const root = document.getElementById("root");

const REGIONS = [
  "Estatal (Referencia)",
  "Andalucía",
  "Aragón",
  "Asturias",
  "Canarias",
  "Cantabria",
  "Castilla-La Mancha",
  "Castilla y León",
  "Cataluña",
  "Ceuta",
  "Comunidad Valenciana",
  "Extremadura",
  "Galicia",
  "Islas Baleares",
  "La Rioja",
  "Madrid",
  "Melilla",
  "Navarra (Régimen Foral — ref.)",
  "País Vasco (Régimen Foral — ref.)",
  "Región de Murcia",
];

const MONTHS_ES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"];
const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const state = {
  lang: new URLSearchParams(location.search).get("lang") === "en" ? "en" : "es",
  privacy: false,
  isDemo: false,
  user: null,
  view: "dashboard",
  year: new Date().getFullYear(),
  oncallMonth: new Date().getMonth() + 1,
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
  adminSearch: "",
  adminAuditAction: "ALL",
  adminAuditFrom: "",
  adminAuditTo: "",
  editingPension: null,
  editingPayroll: null,
  viewingPayroll: null,
  simResult: null,
  offerResult: null,
  totpSetup: null,
  totpRecoveryCodes: null,
  deleteModalOpen: false,
  unverifiedEmail: null,
  resetToken: null,
  mfaToken: null,
  authTab: "login",
  msg: null,
  msgType: "ok",
  bulkUploadReport: [],
};

const NIF_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE";
function validateNif(raw) {
  const s = (raw || "").replace(/[\s.\-_/]+/g, "").toUpperCase();
  if (!/^(?:[0-9]{8}|[XYZ][0-9]{7})[A-Z]$/.test(s)) return false;
  const map = { X: "0", Y: "1", Z: "2" };
  const num = (map[s[0]] || s[0]) + s.slice(1, 8);
  return s[8] === NIF_LETTERS[parseInt(num, 10) % 23];
}

function esc(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function eur(v) {
  const n = Number(v || 0);
  return `${n.toLocaleString("es-ES", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    useGrouping: "always",
  })} €`;
}

function pct(v) {
  const n = Number(v || 0);
  return `${n.toLocaleString("es-ES", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    useGrouping: "always",
  })}%`;
}

function monthName(m, isExtra = false) {
  const names = state.lang === "es" ? MONTHS_ES : MONTHS_EN;
  return `${names[(m || 1) - 1] || m}${isExtra ? " ★" : ""}`;
}

function oncallStatusBadge(rawStatus, es) {
  const map = {
    MATCHED: ["badge-ok", es ? "Conciliado" : "Matched"],
    UNDERPAID: ["badge-err", es ? "Infra-remunerado" : "Underpaid"],
    OVERPAID: ["badge-warn", es ? "Sobre-remunerado" : "Overpaid"],
    NO_PAYROLL: ["badge-muted", es ? "Sin nómina asociada" : "No linked payslip"],
  };
  const [cls, label] = map[rawStatus] || ["badge-muted", esc(rawStatus || "—")];
  return `<span class="${cls}">${label}</span>`;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    credentials: "include",
    headers: opts.body instanceof FormData ? {} : { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    let detail = "Error";
    try {
      detail = (await res.json()).detail || detail;
    } catch {}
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
    state.yearlyHistory = d.yearly_history || [];
    state.oncallConfig = d.oncall_config || null;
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
    api(`/api/v1/oncall/audit?year=${state.year}&month=${state.oncallMonth}`),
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

function bindDropzone(zoneId, inputId, labelId, onFiles) {
  const zone = document.getElementById(zoneId);
  const input = document.getElementById(inputId);
  const label = document.getElementById(labelId);
  if (!zone || !input) return;

  zone.onclick = (e) => {
    if (e.target.tagName !== "BUTTON") input.click();
  };
  input.onchange = () => {
    const files = [...input.files];
    if (label && files.length) {
      label.textContent = files.map((f) => f.name).join(", ");
    }
    if (files.length && onFiles) onFiles(files);
  };
  zone.ondragover = (e) => {
    e.preventDefault();
    zone.classList.add("dragover");
  };
  zone.ondragleave = () => zone.classList.remove("dragover");
  zone.ondrop = (e) => {
    e.preventDefault();
    zone.classList.remove("dragover");
    if (e.dataTransfer && e.dataTransfer.files.length) {
      const dt = new DataTransfer();
      for (const f of e.dataTransfer.files) dt.items.add(f);
      input.files = dt.files;
      input.dispatchEvent(new Event("change"));
    }
  };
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
        <div class="mini-card"><h4>📊 ${es ? "Renta & Beckham" : "IRPF & Beckham"}</h4><p>${es ? "18 CCAA, 2.º pagador y Excel AEAT." : "Regimes, 24% flat & AEAT Excel."}</p></div>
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

      ${state.msg ? `<div class="alert alert-${state.msgType}">${esc(state.msg)}</div>` : ""}

      ${state.mfaToken ? `
        <form id="mfa-form">
          <div class="field"><label>${es ? "Código 2FA (6 dígitos o código de recuperación)" : "2FA Code (6 digits or backup code)"}</label><input id="mfa-code" required autocomplete="one-time-code" placeholder="123456"/></div>
          <button class="btn btn-primary" type="submit">${es ? "Verificar 2FA" : "Verify 2FA"}</button>
          <button id="mfa-cancel" type="button" class="btn btn-secondary" style="margin-top:0.5rem;">← ${es ? "Volver" : "Back"}</button>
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
          <div style="margin-top:0.65rem;font-size:0.84rem;display:flex;justify-content:space-between;gap:0.5rem;flex-wrap:wrap;">
            <a href="#" id="forgot-link" style="color:var(--emerald-bright);">${es ? "¿Olvidaste tu contraseña?" : "Forgot your password?"}</a>
            ${state.unverifiedEmail ? `<a href="#" id="resend-link" style="color:var(--amber);">${es ? "Reenviar correo de verificación" : "Resend verification email"}</a>` : ""}
          </div>
        ` : `
          <form id="reg-form">
            <div class="field"><label>${es ? "Nombre completo" : "Full name"}</label><input id="r-name" required placeholder="Ana García"/></div>
            <div class="field-row">
              <div class="field"><label>${es ? "Correo" : "Email"}</label><input id="r-email" type="email" required placeholder="ana@empresa.es"/></div>
              <div class="field"><label>NIF / NIE</label><input id="r-nif" required placeholder="12345678Z"/><div id="nif-hint" class="nif-hint"></div></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Contraseña (8+)" : "Password (8+)"}</label><input id="r-pwd" type="password" minlength="8" required/></div>
              <div class="field"><label>${es ? "Comunidad" : "Region"}</label><select id="r-region">${REGIONS.map((r) => `<option>${r}</option>`).join("")}</select></div>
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
    document.getElementById("mfa-cancel").onclick = () => {
      state.mfaToken = null; state.msg = null; render();
    };
    return;
  }

  document.getElementById("tab-login").onclick = () => { state.authTab = "login"; state.msg = null; render(); };
  document.getElementById("tab-reg").onclick = () => { state.authTab = "register"; state.msg = null; render(); };
  document.getElementById("demo-btn").onclick = async () => {
    state.isDemo = true; state.msg = null;
    await loadWorkspace(); render();
  };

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

  const lf = document.getElementById("login-form");
  if (lf) {
    lf.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ email: document.getElementById("l-email").value, password: document.getElementById("l-pwd").value }),
        });
        if (res.mfa_required) { state.mfaToken = res.mfa_token; state.msg = null; render(); return; }
        state.msg = null; state.unverifiedEmail = null; await loadWorkspace(); render();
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
      nifHint.textContent = ok
        ? (es ? "✓ NIF/NIE válido (Módulo 23)" : "✓ Valid NIF/NIE (Mod 23)")
        : (es ? "✗ Formato o letra de control incorrecta" : "✗ Invalid format or check letter");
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
          state.msg = es ? "Revisa tu correo electrónico para activar la cuenta." : "Check your email inbox to activate your account.";
          state.msgType = "ok"; state.authTab = "login"; render(); return;
        }
        state.msg = null; await loadWorkspace(); render();
      } catch (err) { state.msg = err.message; state.msgType = "err"; render(); }
    };
  }
}

function sortedPayrolls() {
  return [...state.payrolls].sort(
    (a, b) => a.year - b.year || a.month - b.month || Number(a.is_extra_pay) - Number(b.is_extra_pay),
  );
}

function shortEur(n) {
  return n >= 1000 ? `${(n / 1000).toFixed(1).replace(".", ",")}k` : String(Math.round(n));
}

function groupedBarChart(labels, series) {
  const W = 680, H = 250, L = 46, B = 32, T = 14, R = 8;
  const max = Math.max(1, ...series.flatMap((s) => s.values));
  const step = (W - L - R) / Math.max(labels.length, 1);
  const bw = Math.max(4, Math.min(24, (step * 0.8) / series.length));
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
      svg += `<rect x="${x0 + j * bw}" y="${y(v)}" width="${bw - 1}" height="${H - B - y(v)}" rx="2" fill="${s.color}"><title>${esc(s.name)}: ${eur(v)}</title></rect>`;
    });
    svg += `<text x="${L + i * step + step / 2}" y="${H - 12}" fill="#94A3B8" font-size="10" text-anchor="middle">${esc(lab)}</text>`;
  });
  svg += "</svg>";
  const legend = series
    .map((s) => `<span style="display:inline-flex;align-items:center;gap:0.35rem;margin-right:0.9rem;font-size:0.8rem;color:var(--muted);"><i style="width:10px;height:10px;border-radius:2px;background:${s.color};display:inline-block;"></i>${esc(s.name)}</span>`)
    .join("");
  return `<div class="sensitive">${svg}</div><div style="margin-top:0.4rem;">${legend}</div>`;
}

function donutChart(parts) {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1;
  const r = 70, c = 2 * Math.PI * r;
  let offset = 0;
  let svg = `<svg viewBox="0 0 200 200" role="img" style="width:100%;max-width:210px;height:auto;"><g transform="rotate(-90 100 100)">`;
  parts.forEach((p) => {
    const len = (p.value / total) * c;
    svg += `<circle cx="100" cy="100" r="${r}" fill="none" stroke="${p.color}" stroke-width="28" stroke-dasharray="${len} ${c - len}" stroke-dashoffset="${-offset}"><title>${esc(p.name)}: ${eur(p.value)}</title></circle>`;
    offset += len;
  });
  svg += "</g></svg>";
  const legend = parts
    .map((p) => `<div style="font-size:0.82rem;color:var(--muted);"><i style="width:10px;height:10px;border-radius:2px;background:${p.color};display:inline-block;margin-right:0.4rem;"></i>${esc(p.name)}: <strong class="sensitive" style="color:var(--text);">${pct((p.value / total) * 100)}</strong></div>`)
    .join("");
  return `<div style="display:flex;flex-direction:column;align-items:center;gap:0.6rem;"><div class="sensitive">${svg}</div>${legend}</div>`;
}

function renderDashboardView(es) {
  const s = state.summary;
  const pen = state.pensionSummary;
  const q4Margin = pen ? Number(pen.remaining_individual_margin || 0) : 0;
  const pays = sortedPayrolls();
  const num = (v) => Number(v || 0);
  const regPays = pays.filter((p) => !p.is_extra_pay);
  const avgDenom = regPays.length ? new Set(regPays.map((p) => p.month)).size : Math.max(1, s.months_covered || 1);
  const avgGross = regPays.length ? regPays.reduce((a, p) => a + num(p.gross_salary), 0) / avgDenom : num(s.total_gross) / avgDenom;
  const avgNet = regPays.length ? regPays.reduce((a, p) => a + num(p.net_salary), 0) / avgDenom : num(s.total_net) / avgDenom;
  const totalBurdenPct = num(s.total_gross) > 0 ? ((num(s.total_irpf) + num(s.total_ss)) / num(s.total_gross)) * 100 : 0;
  const rateGap = num(s.effective_irpf_rate) - num(s.projected_effective_rate_needed);
  const gapSign = rateGap >= 0 ? "+" : "";

  const tlCls = s.retention_status === "GREEN" ? "alert-ok" : s.retention_status === "AMBER" ? "alert-warn" : "alert-err";
  const tlIcon = s.retention_status === "GREEN" ? "🟢" : s.retention_status === "AMBER" ? "🟡" : "🔴";

  let chartsHtml = "";
  if (pays.length) {
    const labels = pays.map((p) => monthName(p.month, p.is_extra_pay));
    const C = { net: "#10B981", irpf: "#EF4444", ss: "#3B82F6", gross: "#F59E0B" };
    const tot = pays.reduce(
      (a, p) => ({
        gross: a.gross + num(p.gross_salary),
        net: a.net + num(p.net_salary),
        irpf: a.irpf + num(p.irpf_amount),
        ss: a.ss + num(p.ss_contribution),
      }),
      { gross: 0, net: 0, irpf: 0, ss: 0 },
    );
    const monthly = groupedBarChart(labels, [
      { name: es ? "Neto" : "Net", color: C.net, values: pays.map((p) => num(p.net_salary)) },
      { name: "IRPF", color: C.irpf, values: pays.map((p) => num(p.irpf_amount)) },
      { name: es ? "Seg. Social" : "Social Sec.", color: C.ss, values: pays.map((p) => num(p.ss_contribution)) },
    ]);
    const donut = donutChart([
      { name: es ? "Neto" : "Net", color: C.net, value: tot.net },
      { name: "IRPF", color: C.irpf, value: tot.irpf },
      { name: es ? "Seg. Social" : "Social Sec.", color: C.ss, value: tot.ss },
    ]);
    const rows = pays
      .map(
        (p, i) => `<tr><td>${labels[i]}</td><td class="sensitive">${esc(p.company_name)}</td><td class="sensitive">${eur(p.gross_salary)}</td><td class="sensitive">${eur(p.net_salary)}</td><td class="sensitive">${eur(p.irpf_amount)}</td><td class="sensitive">${pct(p.irpf_rate)}</td><td class="sensitive">${eur(p.ss_contribution)}</td></tr>`,
      )
      .join("");
    const table = `<div class="table-wrap"><table><thead><tr><th>${es ? "Mes" : "Month"}</th><th>${es ? "Empresa" : "Company"}</th><th>${es ? "Bruto" : "Gross"}</th><th>${es ? "Neto" : "Net"}</th><th>IRPF</th><th>${es ? "Tipo" : "Rate"}</th><th>SS</th></tr></thead><tbody>${rows}</tbody><tfoot><tr style="font-weight:700;"><td colspan="2">YTD</td><td class="sensitive">${eur(tot.gross)}</td><td class="sensitive">${eur(tot.net)}</td><td class="sensitive">${eur(tot.irpf)}</td><td class="sensitive">${pct(tot.gross ? (tot.irpf / tot.gross) * 100 : 0)}</td><td class="sensitive">${eur(tot.ss)}</td></tr></tfoot></table></div>`;
    const yoy = state.yearlyHistory.length > 1
      ? `<div class="panel"><h3>📈 ${es ? "Comparativa Interanual (Bruto · Neto · IRPF)" : "Year-over-Year (Gross · Net · IRPF)"}</h3>${groupedBarChart(
          state.yearlyHistory.map((h) => String(h.year)),
          [
            { name: es ? "Bruto" : "Gross", color: C.gross, values: state.yearlyHistory.map((h) => num(h.gross)) },
            { name: es ? "Neto" : "Net", color: C.net, values: state.yearlyHistory.map((h) => num(h.net)) },
            { name: "IRPF", color: C.irpf, values: state.yearlyHistory.map((h) => num(h.irpf)) },
          ],
        )}</div>`
      : "";
    chartsHtml = `
      <div class="grid-2">
        <div class="panel" style="margin-bottom:0;"><h3>📊 ${es ? "Desglose Mensual: Neto, IRPF y Seguridad Social" : "Monthly Breakdown: Net, IRPF & Social Security"}</h3>${monthly}</div>
        <div class="panel" style="margin-bottom:0;"><h3>🍩 ${es ? "Distribución Acumulada YTD" : "YTD Distribution"}</h3>${donut}</div>
      </div>
      ${yoy}
      <div class="panel"><h3>🗓️ ${es ? "Detalle Mes a Mes" : "Month-by-Month Detail"}</h3>${table}</div>`;
  }

  return `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">${es ? "Bruto YTD" : "Gross YTD"}</div><div class="kpi-val sensitive">${eur(s.total_gross)}</div><div class="kpi-sub">${s.payrolls_count} ${es ? "nóminas" : "payslips"} · ${s.distinct_payers} ${es ? "pagador(es)" : "payer(s)"}</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Neto YTD" : "Net YTD"}</div><div class="kpi-val sensitive">${eur(s.total_net)}</div><div class="kpi-sub">${es ? "Proy. anual:" : "Est. annual:"} <span class="sensitive">${eur(s.projected_annual_gross)}</span></div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "IRPF Retenido" : "IRPF Withheld"}</div><div class="kpi-val sensitive">${eur(s.total_irpf)}</div><div class="kpi-sub">${pct(s.effective_irpf_rate)}</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Renta Estimada" : "Est. Renta"}</div><div class="kpi-val sensitive">${eur(s.projected_renta_delta)}</div><div class="kpi-sub">${esc(s.retention_label)}</div></div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">${es ? "Media Bruto Mensual" : "Avg Monthly Gross"}</div><div class="kpi-val sensitive">${eur(avgGross)}</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Media Neto Mensual" : "Avg Monthly Net"}</div><div class="kpi-val sensitive">${eur(avgNet)}</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Carga Fiscal Total" : "Total Tax Burden"}</div><div class="kpi-val sensitive">${pct(totalBurdenPct)}</div><div class="kpi-sub">IRPF + SS</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Desviación Retención" : "Withholding Gap"}</div><div class="kpi-val sensitive">${pct(s.effective_irpf_rate)}</div><div class="kpi-sub">${gapSign}${rateGap.toFixed(2).replace(".", ",")} pp vs ${pct(s.projected_effective_rate_needed)}</div></div>
    </div>

    <div class="alert ${tlCls}">${tlIcon} <strong>${esc(s.retention_label)}:</strong> ${esc(s.retention_advice)}</div>
    ${s.recommended_remaining_irpf_rate != null && s.months_covered > 0 ? `<div class="alert alert-ok">🎯 <strong>${es ? "Ajuste Modelo 145" : "Modelo 145 Adjustment"}:</strong> ${es ? `IRPF recomendado para los meses restantes: <strong>${pct(s.recommended_remaining_irpf_rate)}</strong> · ${s.renta_filing_required ? "Obligado a presentar Renta" : "Por debajo del umbral obligatorio"}.` : `Recommended remaining IRPF rate: <strong>${pct(s.recommended_remaining_irpf_rate)}</strong>.`}</div>` : ""}
    ${s.multi_payer_alert ? `<div class="alert alert-warn">⚠️ ${esc(s.multi_payer_alert)}</div>` : ""}
    ${q4Margin > 0 ? `<div class="alert alert-ok">🎯 <strong>${es ? "Margen Plan de Pensiones:" : "Pension Margin:"}</strong> ${es ? "Te quedan" : "Remaining"} <span class="sensitive">${eur(q4Margin)}</span> (${es ? "ahorro fiscal actual:" : "current tax savings:"} <span class="sensitive">${eur(pen.estimated_tax_savings_eur)}</span>).</div>` : ""}

    ${chartsHtml}

    <div class="grid-2">
      <div class="panel" style="margin-bottom:0;">
        <h3>🔮 ${es ? "Simulador «Qué pasa si…»" : "What-If Fiscal Simulator"}</h3>
        <form id="sim-form" class="field-row">
          <div class="field"><label>${es ? "Subida / bajada salarial (%)" : "Salary change (%)"}</label><input id="sim-pct" type="number" step="any" value="5"/></div>
          <div class="field"><label>${es ? "Bonus extra (€)" : "Extra bonus (€)"}</label><input id="sim-bonus" type="number" step="any" value="0"/></div>
          <div class="field"><label>${es ? "IRPF personalizado (%)" : "Custom IRPF (%)"}</label><input id="sim-irpf" type="number" step="any" placeholder="${es ? "Auto" : "Auto"}"/></div>
          <button class="btn btn-primary btn-sm" type="submit">🧮 ${es ? "Simular" : "Simulate"}</button>
        </form>
        ${state.simResult ? `
          <div class="detail-grid" style="margin-top:0.85rem;">
            <div class="detail-item"><span>${es ? "Bruto simulado" : "Simulated Gross"}</span><strong class="sensitive">${eur(state.simResult.simulated_annual_gross)}</strong></div>
            <div class="detail-item"><span>${es ? "Cuota IRPF anual" : "Annual IRPF"}</span><strong class="sensitive">${eur(state.simResult.simulated_irpf_liability)}</strong></div>
            <div class="detail-item"><span>${es ? "Renta estimada" : "Renta Delta"}</span><strong class="sensitive">${eur(state.simResult.simulated_renta_delta)}</strong></div>
            <div class="detail-item"><span>${es ? "Delta Neto Anual" : "Annual Net Delta"}</span><strong class="sensitive">${eur(state.simResult.delta_annual_net)}</strong></div>
          </div>
        ` : ""}
      </div>

      <div class="panel" style="margin-bottom:0;">
        <h3>💼 ${es ? "Comparador de Nueva Oferta Salarial" : "Job Offer Net Comparator"}</h3>
        <form id="offer-form" class="field-row">
          <div class="field"><label>${es ? "Bruto actual (€)" : "Current gross (€)"}</label><input id="off-cur" type="number" step="any" min="0" required value="${Math.round(num(s.projected_annual_gross) || 40000)}"/></div>
          <div class="field"><label>${es ? "Nueva oferta (€)" : "Offer gross (€)"}</label><input id="off-new" type="number" step="any" min="0" required value="${Math.round((num(s.projected_annual_gross) || 40000) + 8000)}"/></div>
          <button class="btn btn-primary btn-sm" type="submit">⚖️ ${es ? "Comparar" : "Compare"}</button>
        </form>
        ${state.offerResult ? `
          <div class="detail-grid" style="margin-top:0.85rem;">
            <div class="detail-item"><span>${es ? "Neto mensual actual" : "Current monthly net"}</span><strong class="sensitive">${eur(state.offerResult.current_monthly_net)}</strong></div>
            <div class="detail-item"><span>${es ? "Neto mensual oferta" : "Offer monthly net"}</span><strong class="sensitive">${eur(state.offerResult.offer_monthly_net)}</strong></div>
            <div class="detail-item"><span>${es ? "Ganancia neta/mes" : "Monthly gain"}</span><strong class="sensitive" style="color:var(--emerald-bright);">+${eur(state.offerResult.monthly_net_delta)}</strong></div>
            <div class="detail-item"><span>${es ? "IRPF efectivo oferta" : "Offer effective IRPF"}</span><strong class="sensitive">${pct(state.offerResult.offer_effective_irpf_pct)}</strong></div>
          </div>
        ` : ""}
      </div>
    </div>

    <div class="panel">
      <h3>📑 ${es ? "Exportación Listo para la Renta (Casillas AEAT)" : "Tax-Ready Exports (AEAT Modelo 100)"}</h3>
      <div style="display:flex;gap:0.65rem;flex-wrap:wrap;">
        ${!state.isDemo ? `
          <a class="btn btn-primary btn-sm" href="/api/v1/fiscal/report.pdf?year=${state.year}">⬇️ PDF Modelo 100</a>
          <a class="btn btn-secondary btn-sm" href="/api/v1/fiscal/report.xlsx?year=${state.year}">⬇️ Excel (.xlsx)</a>
        ` : `<span style="color:var(--muted);font-size:0.86rem;">${es ? "Crea una cuenta para descargar PDF y Excel de tus datos reales." : "Sign up to download PDF and Excel for your real payslips."}</span>`}
      </div>
    </div>`;
}

function renderOncallView(es) {
  const aud = state.oncallAudit;
  const cfg = state.oncallConfig || {
    base_annual_salary: "40000.00",
    annual_convention_hours: "1768.00",
    overtime_weekday_multiplier: "1.75",
    overtime_saturday_multiplier: "1.75",
    overtime_holiday_multiplier: "2.50",
    standby_billing_mode: "hourly",
    standby_hourly_rate: "0.00",
    standby_weekday_rate: "3.66",
    standby_saturday_rate: "4.50",
    standby_sunday_holiday_rate: "4.50",
    standby_special_holiday_rate: "9.00",
    payroll_lag_months: 0,
  };
  const hourlyBase = Number(cfg.base_annual_salary || 40000) / Math.max(1, Number(cfg.annual_convention_hours || 1768));
  const extraWdRate = hourlyBase * Number(cfg.overtime_weekday_multiplier || 1.75);
  const extraSatRate = hourlyBase * Number(cfg.overtime_saturday_multiplier || 1.75);
  const extraHolRate = hourlyBase * Number(cfg.overtime_holiday_multiplier || 2.5);
  const unit = (cfg.standby_billing_mode || "daily") === "hourly" ? "€/h" : (es ? "€/día" : "€/day");
  const mNames = es ? MONTHS_ES : MONTHS_EN;
  const today = new Date().toISOString().slice(0, 10);

  return `
    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.8rem;">
        <h3 style="margin-bottom:0;">⏱️ ${es ? "Auditor de Guardias y Conciliación" : "On-Call & Overtime Reconciliation"}</h3>
        <select id="oc-month-sel" class="year-select" style="width:auto;min-width:160px;margin-top:0;">
          ${mNames.map((n, idx) => `<option value="${idx + 1}" ${idx + 1 === state.oncallMonth ? "selected" : ""}>${n} ${state.year}</option>`).join("")}
        </select>
      </div>
      ${aud ? `
        <div class="kpi-grid">
          <div class="kpi-card"><div class="kpi-label">${es ? "Días de Guardia" : "Standby Days"}</div><div class="kpi-val">${aud.standby_days}</div><div class="kpi-sub">${Number(aud.standby_hours || 0).toFixed(2).replace(".", ",")} h</div></div>
          <div class="kpi-card"><div class="kpi-label">${es ? "Horas Extra" : "Overtime Hours"}</div><div class="kpi-val">${Number(aud.overtime_hours || 0).toFixed(2).replace(".", ",")} h</div></div>
          <div class="kpi-card"><div class="kpi-label">${es ? "Devengo Teórico" : "Theoretical Accrual"}</div><div class="kpi-val sensitive">${eur(aud.theoretical_total_eur)}</div><div class="kpi-sub">${es ? "Guardias:" : "Standby:"} ${eur(aud.theoretical_standby_eur || 0)} · Extra: ${eur(aud.theoretical_overtime_eur || 0)}</div></div>
          <div class="kpi-card"><div class="kpi-label">${es ? "Diferencia Nómina" : "Payslip Difference"}</div><div class="kpi-val sensitive">${eur(aud.discrepancy_eur)}</div><div style="margin-top:0.3rem;">${oncallStatusBadge(aud.status, es)}</div></div>
        </div>
        ${aud.hr_claim_draft ? `<div class="alert alert-warn"><strong>${es ? "Borrador de Reclamación a RRHH:" : "HR Claim Draft:"}</strong><pre style="white-space:pre-wrap;margin-top:0.4rem;font-family:inherit;">${esc(aud.hr_claim_draft)}</pre></div>` : ""}
      ` : ""}
    </div>

    ${!state.isDemo ? `
      <div class="grid-2">
        <div class="panel" style="margin-bottom:0;">
          <h3>💶 ${es ? "Tarifas de Guardias y Horas Extra" : "Standby & Overtime Rates"}</h3>
          <p style="font-size:0.82rem;color:var(--muted);margin-bottom:0.8rem;">${es ? `Hora ordinaria: <strong>${eur(hourlyBase)}</strong> · Extra L-V: <strong>${eur(extraWdRate)}/h</strong> · Sábado: <strong>${eur(extraSatRate)}/h</strong> · Festivo y Dom: <strong>${eur(extraHolRate)}/h</strong>` : `Base hourly: <strong>${eur(hourlyBase)}</strong> · OT Mon-Fri: <strong>${eur(extraWdRate)}/h</strong> · Sat: <strong>${eur(extraSatRate)}/h</strong> · Sun & Hol: <strong>${eur(extraHolRate)}/h</strong>`}</p>
          <form id="oc-cfg-form">
            <div class="field-row">
              <div class="field"><label>${es ? "Modo cobro guardia" : "Standby billing mode"}</label><select id="cfg-mode"><option value="hourly" ${cfg.standby_billing_mode === "hourly" ? "selected" : ""}>${es ? "Por hora (€/h)" : "Hourly (€/h)"}</option><option value="daily" ${(cfg.standby_billing_mode || "daily") === "daily" ? "selected" : ""}>${es ? "Importe fijo por día (€/día)" : "Fixed per day (€/day)"}</option></select></div>
              <div class="field"><label>${es ? "Desfase pago en nómina" : "Payroll lag"}</label><select id="cfg-lag"><option value="0" ${cfg.payroll_lag_months === 0 ? "selected" : ""}>${es ? "Mismo mes" : "Same month"}</option><option value="1" ${cfg.payroll_lag_months === 1 ? "selected" : ""}>${es ? "Mes siguiente (M+1)" : "Next month (M+1)"}</option></select></div>
            </div>
            <div class="field-row">
              <div class="field"><label id="lbl-st-wd">${es ? `Guardia L-V (${unit})` : `Weekday (${unit})`}</label><input id="cfg-st-wd" type="number" step="0.01" min="0" value="${cfg.standby_weekday_rate}"/></div>
              <div class="field"><label id="lbl-st-sat">${es ? `Guardia Sábado (${unit})` : `Saturday (${unit})`}</label><input id="cfg-st-sat" type="number" step="0.01" min="0" value="${cfg.standby_saturday_rate}"/></div>
              <div class="field"><label id="lbl-st-hol">${es ? `Dom / Festivo (${unit})` : `Sun / Hol (${unit})`}</label><input id="cfg-st-hol" type="number" step="0.01" min="0" value="${cfg.standby_sunday_holiday_rate}"/></div>
              <div class="field"><label id="lbl-st-sp">${es ? `25-Dic / 1-Ene (${unit})` : `Dec 25 / Jan 1 (${unit})`}</label><input id="cfg-st-sp" type="number" step="0.01" min="0" value="${cfg.standby_special_holiday_rate}"/></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Salario base anual (€)" : "Base annual salary (€)"}</label><input id="cfg-base" type="number" step="0.01" min="1" value="${cfg.base_annual_salary}"/></div>
              <div class="field"><label>${es ? "Horas convenio/año" : "Annual hours"}</label><input id="cfg-hrs" type="number" step="0.01" min="1" value="${cfg.annual_convention_hours}"/></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Mult. extra L-V" : "OT mult. Mon-Fri"}</label><input id="cfg-m-wd" type="number" step="0.01" min="1" value="${cfg.overtime_weekday_multiplier}"/></div>
              <div class="field"><label>${es ? "Mult. extra Sábado" : "OT mult. Sat"}</label><input id="cfg-m-sat" type="number" step="0.01" min="1" value="${cfg.overtime_saturday_multiplier ?? cfg.overtime_weekday_multiplier}"/></div>
              <div class="field"><label>${es ? "Mult. extra Festivo y Domingo" : "OT mult. Sun & Holiday"}</label><input id="cfg-m-hol" type="number" step="0.01" min="1" value="${cfg.overtime_holiday_multiplier}"/></div>
            </div>
            <button class="btn btn-primary btn-sm" type="submit">💾 ${es ? "Guardar tarifas" : "Save rates"}</button>
          </form>
        </div>

        <div class="panel" style="margin-bottom:0;">
          <h3>📅 ${es ? "Importar .ics / Registrar Turno o Hora Extra" : "Import .ics / Log Shift or Overtime"}</h3>
          <form id="ics-form" style="margin-bottom:1.1rem;">
            <div class="dropzone" id="ics-drop">
              <input id="ics-file" type="file" accept=".ics"/>
              <div class="dropzone-title">📅 ${es ? "Arrastra aquí tu calendario .ics o pulsa para elegir" : "Drag & drop your .ics calendar or click to browse"}</div>
              <div class="dropzone-sub" id="ics-file-name">${es ? "Compatible con Google Calendar, Outlook e iCal (máx. 5 MB)" : "Google Calendar, Outlook & iCal compatible (max 5 MB)"}</div>
            </div>
            <button class="btn btn-secondary btn-sm" style="margin-top:0.65rem;" type="submit">📥 ${es ? "Importar rotaciones .ics" : "Import .ics shifts"}</button>
          </form>

          <form id="shift-form" class="field-row" style="margin-bottom:0.85rem;">
            <div class="field"><label>${es ? "Tipo turno" : "Shift type"}</label><select id="sh-type"><option value="standby">${es ? "Guardia disponibilidad" : "On-call standby"}</option><option value="scheduled_overtime">${es ? "Horas extra programadas" : "Scheduled overtime"}</option></select></div>
            <div class="field"><label>${es ? "Inicio" : "Start"}</label><input id="sh-start" type="datetime-local" required value="${today}T18:00"/></div>
            <div class="field"><label>${es ? "Fin" : "End"}</label><input id="sh-end" type="datetime-local" required value="${today}T22:00"/></div>
            <button class="btn btn-primary btn-sm" type="submit">➕ ${es ? "Añadir turno" : "Add shift"}</button>
          </form>

          <form id="co-form" class="field-row">
            <div class="field"><label>${es ? "Intervención / Hora Extra (Inicio)" : "Call-out / Overtime (Start)"}</label><input id="co-start" type="datetime-local" required value="${today}T02:00"/></div>
            <div class="field"><label>${es ? "Fin" : "End"}</label><input id="co-end" type="datetime-local" required value="${today}T04:00"/></div>
            <div class="field"><label>${es ? "Nota" : "Notes"}</label><input id="co-note" placeholder="${es ? "Incidencia producción" : "Incident fix"}"/></div>
            <button class="btn btn-secondary btn-sm" type="submit">⚡ ${es ? "Añadir hora extra" : "Add overtime"}</button>
          </form>
        </div>
      </div>

      <div class="panel" style="margin-top:1rem;">
        <h3>🗂️ ${es ? "Turnos e Intervenciones Registradas" : "Logged Shifts & Call-outs"}</h3>
        ${(state.oncallShifts.length || state.oncallCallouts.length) ? `
          <div class="table-wrap"><table><thead><tr><th>${es ? "Tipo" : "Type"}</th><th>${es ? "Inicio" : "Start"}</th><th>${es ? "Fin" : "End"}</th><th>${es ? "Nota" : "Note"}</th><th></th></tr></thead><tbody>
            ${state.oncallShifts.map((sh) => `<tr><td>${sh.shift_type === "standby" ? (es ? "Guardia" : "Standby") : (es ? "Horas Extra" : "Overtime")}</td><td>${esc(sh.starts_at.slice(0, 16).replace("T", " "))}</td><td>${esc(sh.ends_at.slice(0, 16).replace("T", " "))}</td><td>${esc(sh.notes || sh.source)}</td><td><button class="btn btn-danger btn-xs" data-del-sh="${sh.id}">🗑️</button></td></tr>`).join("")}
            ${state.oncallCallouts.map((co) => `<tr><td><span class="badge-warn">${es ? "Intervención" : "Call-out"}</span></td><td>${esc(co.starts_at.slice(0, 16).replace("T", " "))}</td><td>${esc(co.ends_at.slice(0, 16).replace("T", " "))}</td><td>${esc(co.resolution_notes || "—")}</td><td><button class="btn btn-danger btn-xs" data-del-co="${co.id}">🗑️</button></td></tr>`).join("")}
          </tbody></table></div>
        ` : `<p style="color:var(--muted);font-size:0.86rem;">${es ? "Todavía no hay turnos ni horas extra registradas." : "No shifts or overtime entries logged yet."}</p>`}
      </div>
    ` : ""}`;
}

function renderPensionsView(es) {
  const pen = state.pensionSummary;
  const ed = state.editingPension;
  const today = new Date().toISOString().slice(0, 10);
  return `
    <div class="panel">
      <h3>🏦 ${es ? "Plan de Pensiones" : "Pension Plan"} (${state.year})</h3>
      ${pen ? `<p style="margin-bottom:0.85rem;">${es ? "Aportado:" : "Contributed:"} <strong class="sensitive">${eur(pen.total_contributed || pen.individual_contributed)}</strong> · ${es ? "Margen restante individual:" : "Remaining margin:"} <strong class="sensitive">${eur(pen.remaining_individual_margin)}</strong> · ${es ? "Ahorro fiscal IRPF estimado:" : "Est. IRPF savings:"} <strong class="sensitive" style="color:var(--emerald-bright);">${eur(pen.estimated_tax_savings_eur)}</strong></p>` : ""}
      ${!state.isDemo ? `
        ${ed ? `<div class="alert alert-warn" style="margin-bottom:0.8rem;">✏️ ${es ? "Editando aportación" : "Editing contribution"} · <a href="#" id="pen-cancel-edit" style="color:var(--emerald-bright);">${es ? "Cancelar" : "Cancel"}</a></div>` : ""}
        <form id="pen-form" class="field-row">
          <div class="field"><label>${es ? "Importe (€)" : "Amount (€)"}</label><input id="pen-amt" type="number" step="0.01" min="0.01" required value="${ed ? ed.amount : ""}"/></div>
          <div class="field"><label>${es ? "Fecha" : "Date"}</label><input id="pen-date" type="date" required value="${ed ? ed.contribution_date : today}"/></div>
          <div class="field"><label>${es ? "Tipo" : "Type"}</label><select id="pen-type"><option value="individual" ${!ed || ed.plan_type === "individual" ? "selected" : ""}>${es ? "Individual" : "Individual"}</option><option value="employer_promoted" ${ed && ed.plan_type === "employer_promoted" ? "selected" : ""}>${es ? "Promovido por empresa" : "Employer-promoted"}</option></select></div>
          <div class="field"><label>${es ? "Entidad" : "Provider"}</label><input id="pen-prov" placeholder="Indexa / MyInvestor" value="${ed ? esc(ed.provider_name) : ""}"/></div>
          <button class="btn btn-primary btn-sm" type="submit">${ed ? (es ? "💾 Guardar cambios" : "💾 Save changes") : (es ? "➕ Registrar aportación" : "➕ Add contribution")}</button>
        </form>` : ""}
    </div>
    ${!state.isDemo ? `
    <div class="panel">
      <h3>📋 ${es ? "Aportaciones registradas" : "Registered contributions"} (${state.year})</h3>
      ${state.pensions.length ? `<div class="table-wrap"><table><thead><tr><th>${es ? "Fecha" : "Date"}</th><th>${es ? "Tipo" : "Type"}</th><th>${es ? "Entidad" : "Provider"}</th><th>${es ? "Importe" : "Amount"}</th><th></th></tr></thead><tbody>
        ${state.pensions.map((c) => `<tr><td>${c.contribution_date}</td><td>${c.plan_type === "individual" ? "Individual" : (es ? "Empresa" : "Employer")}</td><td class="sensitive">${esc(c.provider_name || "—")}</td><td class="sensitive">${eur(c.amount)}</td><td style="white-space:nowrap;"><button class="btn btn-secondary btn-xs" data-edit-pen="${c.id}" title="${es ? "Editar" : "Edit"}">✏️</button> <button class="btn btn-danger btn-xs" data-del-pen="${c.id}" title="${es ? "Eliminar" : "Delete"}">🗑️</button></td></tr>`).join("")}
      </tbody></table></div>` : `<p style="color:var(--muted);font-size:0.86rem;">${es ? "Aún no has registrado aportaciones este año." : "No contributions registered for this year yet."}</p>`}
    </div>` : ""}`;
}

function renderPayrollsView(es) {
  const ed = state.editingPayroll;
  const pays = sortedPayrolls();
  return `
    ${!state.isDemo ? `
      <div class="grid-2">
        <div class="panel" style="margin-bottom:0;">
          <h3>📄 ${es ? "Subida Masiva (Bulk PDF)" : "Bulk PDF Upload"}</h3>
          <form id="bulk-pdf-form">
            <div class="dropzone" id="pdf-drop">
              <input id="pdf-files" type="file" accept=".pdf" multiple/>
              <div class="dropzone-title">📤 ${es ? "Arrastra aquí tus nóminas en PDF o pulsa para seleccionar" : "Drag & drop PDF payslips or click to browse"}</div>
              <div class="dropzone-sub" id="pdf-file-names">${es ? "Puedes subir un año entero de golpe · Validación NIF Módulo 23" : "Multi-file upload · Automatic NIF ownership check"}</div>
            </div>
            <button class="btn btn-primary btn-sm" style="margin-top:0.75rem;" type="submit">📤 ${es ? "Procesar lote PDF" : "Process PDF batch"}</button>
          </form>
          ${state.bulkUploadReport.length ? `<div style="margin-top:0.75rem;">${state.bulkUploadReport.map((r) => `<div class="alert ${r.status === "saved" ? "alert-ok" : "alert-err"}" style="margin:0.35rem 0;padding:0.45rem 0.75rem;"><strong>${esc(r.file)}</strong>: ${r.status === "saved" ? (es ? "Guardada" : "Saved") : esc(r.detail)}</div>`).join("")}</div>` : ""}
        </div>

        <div class="panel" style="margin-bottom:0;">
          <h3>${ed ? `✏️ ${es ? "Editar Nómina" : "Edit Payslip"}` : `✍️ ${es ? "Registro Manual de Nómina" : "Manual Payslip Entry"}`}</h3>
          ${ed ? `<div class="alert alert-warn" style="margin-bottom:0.75rem;">✏️ ${es ? "Editando nómina" : "Editing payslip"} · <a href="#" id="pay-cancel-edit" style="color:var(--emerald-bright);">${es ? "Cancelar" : "Cancel"}</a></div>` : ""}
          <form id="manual-pay-form">
            <div class="field-row">
              <div class="field"><label>${es ? "Empresa" : "Company"}</label><input id="p-comp" required value="${ed ? esc(ed.company_name) : ""}" placeholder="Tech Iberia S.L."/></div>
              <div class="field"><label>CIF</label><input id="p-cif" value="${ed ? esc(ed.company_cif || "") : ""}" placeholder="B12345678"/></div>
              <div class="field"><label>${es ? "Año" : "Year"}</label><input id="p-year" type="number" required value="${ed ? ed.year : state.year}"/></div>
              <div class="field"><label>${es ? "Mes" : "Month"}</label><input id="p-month" type="number" min="1" max="12" required value="${ed ? ed.month : new Date().getMonth() + 1}"/></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Bruto (€)" : "Gross (€)"}</label><input id="p-gross" type="number" step="0.01" min="0" required value="${ed ? ed.gross_salary : ""}"/></div>
              <div class="field"><label>${es ? "Neto (€)" : "Net (€)"}</label><input id="p-net" type="number" step="0.01" min="0" required value="${ed ? ed.net_salary : ""}"/></div>
              <div class="field"><label>IRPF (€)</label><input id="p-irpf" type="number" step="0.01" min="0" required value="${ed ? ed.irpf_amount : ""}"/></div>
              <div class="field"><label>% IRPF</label><input id="p-rate" type="number" step="0.01" min="0" max="60" required value="${ed ? ed.irpf_rate : ""}"/></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Seg. Social (€)" : "Social Sec. (€)"}</label><input id="p-ss" type="number" step="0.01" min="0" required value="${ed ? ed.ss_contribution : ""}"/></div>
              <div class="field"><label>${es ? "Exento Art. 42 (€)" : "Exempt Flex (€)"}</label><input id="p-flex" type="number" step="0.01" min="0" value="${ed ? (ed.flexible_exempt_amount || 0) : 0}"/></div>
              <div class="field"><label>${es ? "Incluye Paga Extra" : "Includes Extra Pay"}</label><select id="p-extra"><option value="0" ${!ed || !ed.is_extra_pay ? "selected" : ""}>${es ? "No (Mensual)" : "No (Regular)"}</option><option value="1" ${ed && ed.is_extra_pay ? "selected" : ""}>${es ? "Sí (Paga Extra)" : "Yes (Extra Pay)"}</option></select></div>
              <button class="btn btn-primary btn-sm" type="submit">${ed ? (es ? "💾 Guardar" : "💾 Save") : (es ? "➕ Guardar nómina" : "➕ Save payslip")}</button>
            </div>
          </form>
        </div>
      </div>
    ` : `<div class="alert alert-ok">🧪 ${es ? "Modo demo de solo lectura. Pulsa en cualquier fila para auditar el desglose." : "Read-only demo mode. Click any row to inspect the breakdown."}</div>`}

    <div class="panel" style="margin-top:1rem;">
      <h3>📑 ${es ? "Historial de Nóminas" : "Payslip History"} <span style="font-size:0.78rem;color:var(--muted);font-weight:400;">(${es ? "pulsa una fila para ver el desglose completo" : "click a row to inspect full breakdown"})</span></h3>
      <div class="table-wrap"><table><thead><tr><th>${es ? "Periodo" : "Period"}</th><th>${es ? "Paga Extra" : "Extra Pay"}</th><th>${es ? "Empresa" : "Company"}</th><th>${es ? "Bruto" : "Gross"}</th><th>IRPF</th><th>${es ? "Neto" : "Net"}</th>${!state.isDemo ? "<th></th>" : ""}</tr></thead><tbody>
      ${pays.map((p) => `
        <tr class="clickable-row" data-view-pay="${p.id}">
          <td>${p.year}-${String(p.month).padStart(2, "0")}</td>
          <td>${!state.isDemo ? `<button class="pill-toggle ${p.is_extra_pay ? "on" : ""}" data-toggle-extra="${p.id}">${p.is_extra_pay ? (es ? "★ Paga Extra" : "★ Extra") : (es ? "Mensual" : "Regular")}</button>` : (p.is_extra_pay ? `<span class="badge-warn">★ Extra</span>` : (es ? "Mensual" : "Regular"))}</td>
          <td class="sensitive">${esc(p.company_name)}</td>
          <td class="sensitive">${eur(p.gross_salary)}</td>
          <td class="sensitive">${eur(p.irpf_amount)} <small style="color:var(--muted);">(${pct(p.irpf_rate)})</small></td>
          <td class="sensitive">${eur(p.net_salary)}</td>
          ${!state.isDemo ? `<td style="white-space:nowrap;"><button class="btn btn-secondary btn-xs" data-edit-pay="${p.id}" title="${es ? "Editar" : "Edit"}">✏️</button> <button class="btn btn-danger btn-xs" data-del-pay="${p.id}" title="${es ? "Eliminar" : "Delete"}">🗑️</button></td>` : ""}
        </tr>`).join("")}
      </tbody></table></div>
    </div>`;
}

function renderProfileView(es) {
  const u = state.user;
  return `
    <div class="grid-2">
      <div class="panel" style="margin-bottom:0;">
        <h3>👤 ${es ? "Perfil Fiscal y Preferencias" : "Tax Profile & Preferences"}</h3>
        <p style="margin-bottom:0.85rem;font-size:0.86rem;color:var(--muted);">NIF: <strong class="sensitive" style="color:var(--text);">${esc(u.nif)}</strong> · 2FA: <strong>${u.totp_enabled ? (es ? "✅ Activo" : "✅ Enabled") : (es ? "⏳ Inactivo" : "⏳ Off")}</strong></p>
        ${!state.isDemo ? `
          <form id="prof-form">
            <div class="field"><label>${es ? "Nombre completo" : "Full name"}</label><input id="pf-name" required value="${esc(u.full_name)}"/></div>
            <div class="field-row">
              <div class="field"><label>${es ? "Comunidad Autónoma" : "Autonomous Region"}</label><select id="pf-region">${REGIONS.map((r) => `<option ${r === u.autonomous_region ? "selected" : ""}>${r}</option>`).join("")}</select></div>
              <div class="field"><label>${es ? "Número de pagas" : "Annual payments"}</label><select id="pf-pays"><option value="12" ${u.annual_payments === 12 ? "selected" : ""}>12 ${es ? "pagas" : "payments"}</option><option value="14" ${u.annual_payments === 14 ? "selected" : ""}>14 ${es ? "pagas" : "payments"}</option></select></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Descendientes a cargo" : "Dependents"}</label><input id="pf-dep" type="number" min="0" max="10" value="${u.dependents_count || 0}"/></div>
              <div class="field"><label>${es ? "Régimen Ley Beckham (24%)" : "Beckham Regime (24%)"}</label><select id="pf-beck"><option value="0" ${!u.is_beckham_regime ? "selected" : ""}>No</option><option value="1" ${u.is_beckham_regime ? "selected" : ""}>Sí</option></select></div>
            </div>
            <button class="btn btn-primary btn-sm" type="submit">💾 ${es ? "Actualizar perfil" : "Save profile"}</button>
          </form>
        ` : ""}
      </div>

      ${!state.isDemo ? `
      <div class="panel" style="margin-bottom:0;">
        <h3>🔑 ${es ? "Cambiar Contraseña" : "Change Password"}</h3>
        <form id="pwd-form">
          <div class="field"><label>${es ? "Contraseña actual" : "Current password"}</label><input id="pw-cur" type="password" required/></div>
          <div class="field"><label>${es ? "Nueva contraseña (mín. 8 caracteres)" : "New password (min 8 chars)"}</label><input id="pw-new" type="password" minlength="8" required/></div>
          <div class="field"><label>${es ? "Confirmar nueva contraseña" : "Confirm new password"}</label><input id="pw-conf" type="password" minlength="8" required/></div>
          <button class="btn btn-secondary btn-sm" type="submit">🔐 ${es ? "Actualizar contraseña" : "Update password"}</button>
        </form>
      </div>` : ""}
    </div>

    ${!state.isDemo ? `
    <div class="panel" style="margin-top:1rem;">
      <h3>🛡️ ${es ? "Autenticación en 2 Pasos (2FA TOTP) y Sesiones" : "Two-Factor Authentication (2FA TOTP) & Sessions"}</h3>
      <div style="display:flex;gap:0.65rem;flex-wrap:wrap;margin-bottom:0.85rem;">
        ${!u.totp_enabled
          ? `<button id="setup-2fa-btn" class="btn btn-primary btn-sm">🔐 ${es ? "Configurar 2FA (TOTP)" : "Set up 2FA (TOTP)"}</button>`
          : `<form id="dis-2fa-form" style="display:flex;gap:0.5rem;flex-wrap:wrap;"><input id="dis-2fa-code" placeholder="${es ? "Código 2FA para desactivar" : "2FA code to disable"}" style="height:36px;padding:0 0.7rem;border-radius:9px;border:1px solid var(--border);background:#0F172A;color:var(--text);" required/><button class="btn btn-danger btn-sm" type="submit">🔓 ${es ? "Desactivar 2FA" : "Disable 2FA"}</button></form>`}
        <button id="logout-all-btn" class="btn btn-secondary btn-sm">🚪 ${es ? "Cerrar todas las sesiones activas" : "Sign out all sessions"}</button>
      </div>

      ${state.totpSetup ? `
        <div style="display:flex;gap:1.2rem;flex-wrap:wrap;align-items:center;padding:1rem;border-radius:12px;background:rgba(15,23,42,0.75);border:1px solid var(--border-accent);margin-bottom:0.9rem;">
          <div style="background:#fff;padding:0.75rem;border-radius:12px;width:fit-content;">${state.totpSetup.qr_svg}</div>
          <div style="flex:1;min-width:240px;">
            <p style="font-size:0.9rem;margin-bottom:0.6rem;"><strong>${es ? "Cómo activar tu 2FA:" : "How to activate 2FA:"}</strong><br/>${es ? "Escanea este código QR con tu aplicación autenticadora favorita (<strong>Microsoft Authenticator</strong>, <strong>Google Authenticator</strong>, Authy o 1Password) e introduce abajo el código de 6 dígitos generado para completar la activación." : "Scan this QR code with your authenticator app (<strong>Microsoft Authenticator</strong>, <strong>Google Authenticator</strong>, Authy or 1Password) and enter the 6-digit code below to finish setup."}</p>
            <p style="font-size:0.78rem;color:var(--muted);margin-bottom:0.6rem;">${es ? "Clave manual:" : "Manual key:"} <code style="color:var(--emerald-bright);">${esc(state.totpSetup.secret)}</code></p>
            <form id="confirm-2fa-form" style="display:flex;gap:0.5rem;flex-wrap:wrap;">
              <input id="t2fa-code" placeholder="123456" required style="height:36px;padding:0 0.75rem;border-radius:9px;border:1px solid var(--border);background:#0F172A;color:var(--text);width:130px;"/>
              <button class="btn btn-primary btn-sm" type="submit">✅ ${es ? "Activar 2FA" : "Enable 2FA"}</button>
            </form>
          </div>
        </div>
      ` : ""}

      ${state.totpRecoveryCodes ? `
        <div class="alert alert-ok"><strong>${es ? "2FA activado. Guarda estos 8 códigos de recuperación en un lugar seguro:" : "2FA enabled. Save these 8 backup codes safely:"}</strong><br/><code>${state.totpRecoveryCodes.map(esc).join(" · ")}</code></div>
      ` : ""}
    </div>

    <div class="panel">
      <h3>⚖️ ${es ? "Tus Derechos RGPD (Portabilidad y Derecho al Olvido)" : "Your GDPR Rights (Portability & Right to Erasure)"}</h3>
      <div style="display:grid;gap:1rem;">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap;">
          <div style="flex:1;min-width:240px;">
            <strong>📦 ${es ? "Portabilidad de Datos (Art. 20 RGPD)" : "Data Portability (GDPR Art. 20)"}</strong>
            <p style="font-size:0.84rem;color:var(--muted);margin-top:0.2rem;">${es ? "Descarga una copia estructurada en JSON de todos tus datos personales, nóminas, guardias, intervenciones y aportaciones a planes de pensiones." : "Download a structured JSON copy of your personal data, payslips, on-call shifts and pension contributions."}</p>
          </div>
          <a class="btn btn-secondary btn-sm" href="/api/v1/fiscal/export.json">📦 ${es ? "Exportar JSON (Art. 20 RGPD)" : "Export JSON (GDPR Art. 20)"}</a>
        </div>
        <hr style="border:none;border-top:1px solid var(--border);"/>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;flex-wrap:wrap;">
          <div style="flex:1;min-width:240px;">
            <strong style="color:#FCA5A5;">⚠️ ${es ? "Derecho al Olvido (Art. 17 RGPD)" : "Right to Erasure (GDPR Art. 17)"}</strong>
            <p style="font-size:0.84rem;color:var(--muted);margin-top:0.2rem;">${es ? "Elimina permanentemente tu cuenta, sesiones, nóminas, guardias y pensiones de nuestra base de datos. Esta acción no se puede deshacer." : "Permanently deletes your account, sessions, payslips, shifts and pensions. This action cannot be undone."}</p>
          </div>
          <button id="open-del-account" class="btn btn-danger btn-sm">🗑️ ${es ? "Eliminar cuenta y todos mis datos" : "Delete account and all my data"}</button>
        </div>
      </div>
    </div>` : ""}`;
}

function renderAdminView(es) {
  const ad = state.adminData;
  if (!ad) return `<div class="panel">${es ? "Cargando…" : "Loading…"}</div>`;
  const m = ad.metrics;
  const q = state.adminSearch.trim().toLowerCase();
  const filteredUsers = ad.users.filter(
    (u) => !q || u.email.toLowerCase().includes(q) || u.masked_nif.toLowerCase().includes(q) || u.role.toLowerCase().includes(q),
  );
  const actions = [...new Set(ad.audit_logs.map((l) => l.action))].sort();
  const filteredLogs = ad.audit_logs.filter((l) => {
    if (state.adminAuditAction !== "ALL" && l.action !== state.adminAuditAction) return false;
    const day = l.created_at.slice(0, 10);
    if (state.adminAuditFrom && day < state.adminAuditFrom) return false;
    if (state.adminAuditTo && day > state.adminAuditTo) return false;
    return true;
  });

  return `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">${es ? "Usuarios" : "Users"}</div><div class="kpi-val">${m.total_users}</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Verificados" : "Verified"}</div><div class="kpi-val">${m.verified_users}</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Sin verificar" : "Unverified"}</div><div class="kpi-val">${m.unverified_users}</div></div>
      <div class="kpi-card"><div class="kpi-label">${es ? "Nóminas" : "Payslips"}</div><div class="kpi-val">${m.total_payrolls_stored}</div></div>
    </div>

    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.85rem;">
        <h3 style="margin-bottom:0;">👥 ${es ? "Directorio minimizado (RGPD)" : "Minimized directory (GDPR)"}</h3>
        <div class="field" style="margin-bottom:0;min-width:220px;"><input id="adm-search" placeholder="🔍 ${es ? "Buscar por email, NIF o rol…" : "Search email, NIF or role…"}" value="${esc(state.adminSearch)}"/></div>
      </div>
      <div class="table-wrap"><table><thead><tr><th>Email</th><th>NIF</th><th>Rol</th><th>${es ? "Verificado" : "Verified"}</th><th>${es ? "Nóminas" : "Payslips"}</th><th></th></tr></thead><tbody>
      ${filteredUsers.map((u) => `<tr><td class="sensitive">${esc(u.email)}</td><td class="sensitive">${esc(u.masked_nif)}</td><td>${esc(u.role)}</td><td>${u.is_email_verified ? "✅" : "⏳"}</td><td>${u.payrolls_count}</td><td>${u.user_id === state.user.user_id ? "" : `<button class="btn btn-danger btn-xs" data-del-user="${u.user_id}">🗑️</button>`}</td></tr>`).join("")}
      </tbody></table></div>
    </div>

    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.85rem;">
        <h3 style="margin-bottom:0;">📜 ${es ? "Registro de auditoría (sin PII)" : "Audit log (no PII)"}</h3>
        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;align-items:center;">
          <select id="adm-action" class="year-select" style="width:auto;margin-top:0;"><option value="ALL">${es ? "Todos los eventos" : "All events"}</option>${actions.map((a) => `<option value="${esc(a)}" ${state.adminAuditAction === a ? "selected" : ""}>${esc(a)}</option>`).join("")}</select>
          <input id="adm-from" type="date" value="${state.adminAuditFrom}" style="height:36px;padding:0 0.6rem;border-radius:9px;border:1px solid var(--border);background:#0F172A;color:var(--text);"/>
          <input id="adm-to" type="date" value="${state.adminAuditTo}" style="height:36px;padding:0 0.6rem;border-radius:9px;border:1px solid var(--border);background:#0F172A;color:var(--text);"/>
        </div>
      </div>
      <div class="table-wrap"><table><thead><tr><th>${es ? "Fecha" : "Date"}</th><th>${es ? "Acción" : "Action"}</th><th>${es ? "Detalle" : "Details"}</th></tr></thead><tbody>
      ${filteredLogs.map((l) => `<tr><td>${new Date(l.created_at).toLocaleString(es ? "es-ES" : "en-GB")}</td><td><strong>${esc(l.action)}</strong></td><td>${esc(l.details)}</td></tr>`).join("")}
      </tbody></table></div>
    </div>`;
}

function renderModals(es) {
  let html = "";
  const vp = state.viewingPayroll;
  if (vp) {
    let vars = [];
    try {
      const parsed = JSON.parse(vp.variable_concepts_json || "[]");
      if (Array.isArray(parsed)) vars = parsed;
    } catch {}
    html += `
    <div class="modal-backdrop" id="pay-modal-bg">
      <div class="modal-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;margin-bottom:0.5rem;">
          <h3>📄 ${esc(vp.company_name)} · ${vp.year}-${String(vp.month).padStart(2, "0")}</h3>
          <button class="btn btn-secondary btn-xs" id="close-pay-modal">✕</button>
        </div>
        <p style="font-size:0.82rem;color:var(--muted);">CIF: <strong class="sensitive">${esc(vp.company_cif || "—")}</strong> · ${es ? "Archivo:" : "File:"} <strong>${esc(vp.source_filename || "Manual")}</strong> · ${vp.is_extra_pay ? "★ Paga Extra" : (es ? "Mensual" : "Regular")}</p>
        <div class="detail-grid">
          <div class="detail-item"><span>${es ? "Salario Bruto" : "Gross Salary"}</span><strong class="sensitive">${eur(vp.gross_salary)}</strong></div>
          <div class="detail-item"><span>${es ? "Salario Neto" : "Net Salary"}</span><strong class="sensitive" style="color:var(--emerald-bright);">${eur(vp.net_salary)}</strong></div>
          <div class="detail-item"><span>${es ? "Retención IRPF" : "IRPF Withheld"}</span><strong class="sensitive">${eur(vp.irpf_amount)} (${pct(vp.irpf_rate)})</strong></div>
          <div class="detail-item"><span>${es ? "Seguridad Social" : "Social Security"}</span><strong class="sensitive">${eur(vp.ss_contribution)}</strong></div>
          <div class="detail-item"><span>${es ? "Retribución Flexible Exenta (Art. 42)" : "Exempt Flex Pay"}</span><strong class="sensitive">${eur(vp.flexible_exempt_amount || 0)}</strong></div>
          <div class="detail-item"><span>NIF</span><strong class="sensitive">${esc(vp.employee_nif)}</strong></div>
        </div>
        ${vars.length ? `<h4 style="font-size:0.9rem;margin:0.75rem 0 0.4rem;">${es ? "Pluses / Conceptos Variables Extraídos" : "Extracted Variable Concepts"}</h4><div class="table-wrap"><table><tbody>${vars.map((v) => `<tr><td>${esc(v.label || v.code || "Concepto")}</td><td class="sensitive" style="text-align:right;font-weight:700;">${eur(v.amount || 0)}</td></tr>`).join("")}</tbody></table></div>` : ""}
        ${!state.isDemo ? `<div style="display:flex;gap:0.6rem;justify-content:flex-end;margin-top:1rem;"><button class="btn btn-secondary btn-sm" id="modal-edit-pay">✏️ ${es ? "Editar" : "Edit"}</button><button class="btn btn-danger btn-sm" id="modal-del-pay">🗑️ ${es ? "Eliminar" : "Delete"}</button></div>` : ""}
      </div>
    </div>`;
  }
  if (state.deleteModalOpen) {
    html += `
    <div class="modal-backdrop" id="del-modal-bg">
      <div class="modal-card">
        <h3 style="color:#FCA5A5;">⚠️ ${es ? "Confirmar Eliminación Permanente (Art. 17 RGPD)" : "Confirm Permanent Account Deletion"}</h3>
        <p style="font-size:0.88rem;color:var(--muted);margin:0.65rem 0;">${es ? "Se borrarán de forma irreversible tu cuenta, nóminas, guardias, pensiones y sesiones activas. Escribe <strong>ELIMINAR</strong> para confirmar." : "Your account, payslips, shifts, pensions and sessions will be permanently erased. Type <strong>ELIMINAR</strong> to confirm."}</p>
        <form id="del-account-form">
          <div class="field"><input id="del-confirm-txt" required placeholder="ELIMINAR"/></div>
          <div style="display:flex;gap:0.6rem;justify-content:flex-end;">
            <button type="button" class="btn btn-secondary btn-sm" id="cancel-del-modal">${es ? "Cancelar" : "Cancel"}</button>
            <button type="submit" class="btn btn-danger btn-sm">🗑️ ${es ? "Eliminar definitivamente" : "Delete permanently"}</button>
          </div>
        </form>
      </div>
    </div>`;
  }
  return html;
}

function renderApp() {
  const es = state.lang === "es";
  const navs = [
    ["dashboard", "📊", "Dashboard"],
    ["oncall", "⏱️", es ? "Guardias" : "On-Call"],
    ["pensions", "🏦", es ? "Pensiones" : "Pensions"],
    ["payrolls", "📄", es ? "Nóminas" : "Payslips"],
    ["profile", "🛡️", es ? "Seguridad" : "Security"],
  ];
  const isAdmin = !state.isDemo && state.user.role === "admin";
  if (isAdmin) navs.push(["admin", "⚙️", "Admin"]);
  if (!navs.some((n) => n[0] === state.view)) state.view = "dashboard";

  let bodyHtml = "";
  if (state.view === "dashboard" && state.summary) bodyHtml = renderDashboardView(es);
  else if (state.view === "oncall") bodyHtml = renderOncallView(es);
  else if (state.view === "pensions") bodyHtml = renderPensionsView(es);
  else if (state.view === "payrolls") bodyHtml = renderPayrollsView(es);
  else if (state.view === "admin" && isAdmin) bodyHtml = renderAdminView(es);
  else bodyHtml = renderProfileView(es);

  root.innerHTML = `
  <div class="app-shell">
    <aside class="sidebar">
      <div class="brand-row"><img src="/icon.svg" width="28" height="28" alt="FiscalTracker"/><strong>FiscalTracker</strong></div>
      <div class="panel" style="margin:0;padding:0.85rem;display:grid;gap:0.32rem;">
        <div style="display:flex;align-items:center;gap:0.4rem;flex-wrap:wrap;"><strong>${esc(state.user.full_name)}</strong>${isAdmin ? `<span class="badge-warn" style="font-size:0.68rem;">ADMIN</span>` : ""}</div>
        <div class="sensitive" style="font-size:0.8rem;color:var(--muted);word-break:break-all;">${esc(state.user.email)}</div>
        <div style="font-size:0.8rem;color:var(--muted);">${state.isDemo ? "🧪 DEMO" : `🔒 NIF <span class="sensitive">${esc(state.user.nif)}</span>`}</div>
        <div style="font-size:0.8rem;color:var(--muted);">${esc(state.user.autonomous_region)} · ${state.user.annual_payments} ${es ? "pagas" : "payments"}${state.user.is_beckham_regime ? " · Beckham 24%" : ""}</div>
        <select id="year-select" aria-label="${es ? "Ejercicio fiscal" : "Fiscal year"}" class="year-select">${[0, 1, 2, 3, 4].map((i) => { const y = new Date().getFullYear() - i; return `<option value="${y}" ${y === state.year ? "selected" : ""}>${es ? "Ejercicio" : "Fiscal year"} ${y}</option>`; }).join("")}</select>
      </div>
      ${navs.map(([id, icon, lbl]) => `<button class="nav-item ${state.view === id ? "active" : ""}" data-nav="${id}">${icon} ${lbl}</button>`).join("")}
      <div style="margin-top:auto;">
        <button id="exit-btn" class="btn btn-danger btn-sm" style="width:100%;">${state.isDemo ? (es ? "Salir de Demo" : "Exit Demo") : (es ? "Cerrar sesión" : "Sign out")}</button>
      </div>
    </aside>

    <main class="main-area">
      <div class="topbar">
        <h2>${navs.find((n) => n[0] === state.view)[2]} · ${state.year}</h2>
        <div style="display:flex;gap:0.5rem;align-items:center;">
          <select id="m-year-select" class="year-select mobile-only" style="width:auto;margin-top:0;height:34px;padding:0.2rem 1.7rem 0.2rem 0.65rem;" aria-label="${es ? "Ejercicio" : "Year"}">${[0, 1, 2, 3, 4].map((i) => { const y = new Date().getFullYear() - i; return `<option value="${y}" ${y === state.year ? "selected" : ""}>${y}</option>`; }).join("")}</select>
          <button id="m-lang-btn" class="btn btn-secondary btn-sm">${state.lang.toUpperCase()}</button>
          <button id="m-privacy-btn" class="btn btn-secondary btn-sm" title="${es ? "Modo Privacidad" : "Privacy Mode"}">${state.privacy ? "🙈" : "👁️"}</button>
        </div>
      </div>
      ${state.isDemo ? `<div class="alert alert-ok">🧪 <strong>Sandbox Demo 2.0:</strong> ${es ? "Datos sintéticos en memoria (2 pagadores, guardia con discrepancia, comparativa interanual y plan de pensiones)." : "In-memory synthetic data (2 payers, on-call discrepancy, YoY history & pension plan)."}</div>` : ""}
      ${bodyHtml}
    </main>

    <nav class="bottom-nav">
      ${navs.map(([id, icon, lbl]) => `<button class="${state.view === id ? "active" : ""}" data-nav="${id}"><span>${icon}</span><span>${lbl}</span></button>`).join("")}
    </nav>
  </div>
  ${renderModals(es)}`;

  document.querySelectorAll("[data-nav]").forEach((el) => {
    el.onclick = async () => {
      state.view = el.getAttribute("data-nav");
      if (state.view === "admin") {
        state.adminData = null;
        render();
        try { state.adminData = await api("/api/v1/admin/overview"); } catch { state.view = "dashboard"; }
      }
      render();
    };
  });

  document.getElementById("m-privacy-btn").onclick = togglePrivacy;
  document.getElementById("m-lang-btn").onclick = () => { state.lang = state.lang === "es" ? "en" : "es"; render(); };
  document.getElementById("exit-btn").onclick = async () => {
    if (!state.isDemo) await api("/api/v1/auth/logout", { method: "POST" }).catch(() => {});
    state.isDemo = false; state.user = null; render();
  };

  const yearSel = document.getElementById("year-select");
  if (yearSel) {
    yearSel.onchange = async () => {
      state.year = Number(yearSel.value);
      await loadWorkspace(); render();
    };
  }
  const mYearSel = document.getElementById("m-year-select");
  if (mYearSel) {
    mYearSel.onchange = async () => {
      state.year = Number(mYearSel.value);
      await loadWorkspace(); render();
    };
  }

  // Dashboard simulator & offer comparator
  const simForm = document.getElementById("sim-form");
  if (simForm) {
    simForm.onsubmit = async (e) => {
      e.preventDefault();
      const chg = Number(document.getElementById("sim-pct").value || 0);
      const bonus = Number(document.getElementById("sim-bonus").value || 0);
      const customIrpf = document.getElementById("sim-irpf").value;
      if (state.isDemo) {
        const baseGross = Number(state.summary.projected_annual_gross || 0);
        const simGross = baseGross * (1 + chg / 100) + bonus;
        const rate = customIrpf ? Number(customIrpf) / 100 : Number(state.summary.effective_irpf_rate || 20) / 100;
        const liab = simGross * rate;
        const deltaNet = (simGross - baseGross) * (1 - rate);
        state.simResult = {
          simulated_annual_gross: simGross.toFixed(2),
          simulated_irpf_liability: liab.toFixed(2),
          simulated_renta_delta: (Number(state.summary.projected_annual_irpf_withheld || 0) - liab).toFixed(2),
          delta_annual_net: deltaNet.toFixed(2),
        };
        render();
        return;
      }
      try {
        const res = await api("/api/v1/fiscal/simulate", {
          method: "POST",
          body: JSON.stringify({
            year: state.year,
            salary_change_pct: String(chg),
            extra_bonus_eur: String(bonus),
            custom_irpf_rate_pct: customIrpf || null,
          }),
        });
        state.simResult = res.simulation;
        render();
      } catch (err) { alert(err.message); }
    };
  }
  const offerForm = document.getElementById("offer-form");
  if (offerForm) {
    offerForm.onsubmit = async (e) => {
      e.preventDefault();
      const cur = document.getElementById("off-cur").value;
      const nw = document.getElementById("off-new").value;
      if (state.isDemo) {
        const cNet = Number(cur) * 0.72;
        const nNet = Number(nw) * 0.70;
        const pays = state.user.annual_payments || 12;
        state.offerResult = {
          current_monthly_net: (cNet / pays).toFixed(2),
          offer_monthly_net: (nNet / pays).toFixed(2),
          monthly_net_delta: ((nNet - cNet) / pays).toFixed(2),
          offer_effective_irpf_pct: "23.50",
        };
        render();
        return;
      }
      try {
        const res = await api("/api/v1/fiscal/compare-offer", {
          method: "POST",
          body: JSON.stringify({ current_annual_gross: cur, offer_annual_gross: nw }),
        });
        state.offerResult = res.comparison;
        render();
      } catch (err) { alert(err.message); }
    };
  }

  // On-Call handlers
  const ocMonthSel = document.getElementById("oc-month-sel");
  if (ocMonthSel) {
    ocMonthSel.onchange = async () => {
      state.oncallMonth = Number(ocMonthSel.value);
      if (!state.isDemo) {
        const r = await api(`/api/v1/oncall/audit?year=${state.year}&month=${state.oncallMonth}`);
        state.oncallAudit = r.audit;
      }
      render();
    };
  }
  const cfgModeSel = document.getElementById("cfg-mode");
  if (cfgModeSel) {
    cfgModeSel.onchange = () => {
      const u = cfgModeSel.value === "hourly" ? "€/h" : (es ? "€/día" : "€/day");
      document.getElementById("lbl-st-wd").textContent = `${es ? "Guardia L-V" : "Weekday"} (${u})`;
      document.getElementById("lbl-st-sat").textContent = `${es ? "Guardia Sábado" : "Saturday"} (${u})`;
      document.getElementById("lbl-st-hol").textContent = `${es ? "Dom / Festivo" : "Sun / Hol"} (${u})`;
      document.getElementById("lbl-st-sp").textContent = `${es ? "25-Dic / 1-Ene" : "Dec 25 / Jan 1"} (${u})`;
    };
  }
  const ocCfgForm = document.getElementById("oc-cfg-form");
  if (ocCfgForm) {
    ocCfgForm.onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/v1/oncall/config", {
          method: "PUT",
          body: JSON.stringify({
            base_annual_salary: document.getElementById("cfg-base").value,
            annual_convention_hours: document.getElementById("cfg-hrs").value,
            overtime_weekday_multiplier: document.getElementById("cfg-m-wd").value,
            overtime_saturday_multiplier: document.getElementById("cfg-m-sat").value,
            overtime_holiday_multiplier: document.getElementById("cfg-m-hol").value,
            standby_billing_mode: document.getElementById("cfg-mode").value,
            standby_hourly_rate: "0.00",
            standby_weekday_rate: document.getElementById("cfg-st-wd").value,
            standby_saturday_rate: document.getElementById("cfg-st-sat").value,
            standby_sunday_holiday_rate: document.getElementById("cfg-st-hol").value,
            standby_special_holiday_rate: document.getElementById("cfg-st-sp").value,
            payroll_lag_months: Number(document.getElementById("cfg-lag").value),
          }),
        });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  bindDropzone("ics-drop", "ics-file", "ics-file-name");
  const icsForm = document.getElementById("ics-form");
  if (icsForm) {
    icsForm.onsubmit = async (e) => {
      e.preventDefault();
      const files = document.getElementById("ics-file").files;
      if (!files.length) return alert(es ? "Selecciona un archivo .ics." : "Select an .ics file.");
      const fd = new FormData();
      fd.append("file", files[0]);
      try {
        await api("/api/v1/oncall/import-ics", { method: "POST", body: fd });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  const shForm = document.getElementById("shift-form");
  if (shForm) {
    shForm.onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/v1/oncall/shifts", {
          method: "POST",
          body: JSON.stringify({
            shift_type: document.getElementById("sh-type").value,
            starts_at: new Date(document.getElementById("sh-start").value).toISOString(),
            ends_at: new Date(document.getElementById("sh-end").value).toISOString(),
            source: "manual",
          }),
        });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  const coForm = document.getElementById("co-form");
  if (coForm) {
    coForm.onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/v1/oncall/callouts", {
          method: "POST",
          body: JSON.stringify({
            starts_at: new Date(document.getElementById("co-start").value).toISOString(),
            ends_at: new Date(document.getElementById("co-end").value).toISOString(),
            is_billable_overtime: true,
            resolution_notes: document.getElementById("co-note").value,
          }),
        });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  document.querySelectorAll("[data-del-sh]").forEach((b) => {
    b.onclick = async () => {
      try {
        await api(`/api/v1/oncall/shifts/${b.getAttribute("data-del-sh")}`, { method: "DELETE" });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  });
  document.querySelectorAll("[data-del-co]").forEach((b) => {
    b.onclick = async () => {
      try {
        await api(`/api/v1/oncall/callouts/${b.getAttribute("data-del-co")}`, { method: "DELETE" });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  });

  // Pensions handlers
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
      } catch (err) { alert(err.message); return; }
      state.editingPension = null;
      await loadWorkspace(); render();
    };
  }
  const penCancel = document.getElementById("pen-cancel-edit");
  if (penCancel) penCancel.onclick = (e) => { e.preventDefault(); state.editingPension = null; render(); };
  document.querySelectorAll("[data-edit-pen]").forEach((b) => {
    b.onclick = () => {
      state.editingPension = state.pensions.find((c) => c.id === b.getAttribute("data-edit-pen")) || null;
      render(); window.scrollTo({ top: 0, behavior: "smooth" });
    };
  });
  document.querySelectorAll("[data-del-pen]").forEach((b) => {
    b.onclick = async () => {
      if (!confirm(es ? "¿Eliminar esta aportación?" : "Delete this contribution?")) return;
      await api(`/api/v1/pensions/${b.getAttribute("data-del-pen")}`, { method: "DELETE" });
      if (state.editingPension && state.editingPension.id === b.getAttribute("data-del-pen")) state.editingPension = null;
      await loadWorkspace(); render();
    };
  });

  // Payroll handlers
  bindDropzone("pdf-drop", "pdf-files", "pdf-file-names");
  const bulkForm = document.getElementById("bulk-pdf-form");
  if (bulkForm) {
    bulkForm.onsubmit = async (e) => {
      e.preventDefault();
      const files = document.getElementById("pdf-files").files;
      if (!files.length) return alert(es ? "Selecciona uno o más PDFs." : "Select one or more PDF files.");
      const fd = new FormData();
      for (const f of files) fd.append("files", f);
      try {
        const res = await api("/api/v1/payrolls/upload", { method: "POST", body: fd });
        state.bulkUploadReport = res.results || [];
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  const manPayForm = document.getElementById("manual-pay-form");
  if (manPayForm) {
    manPayForm.onsubmit = async (e) => {
      e.preventDefault();
      const ed = state.editingPayroll;
      const body = {
        company_name: document.getElementById("p-comp").value,
        company_cif: document.getElementById("p-cif").value,
        year: Number(document.getElementById("p-year").value),
        month: Number(document.getElementById("p-month").value),
        gross_salary: document.getElementById("p-gross").value,
        net_salary: document.getElementById("p-net").value,
        irpf_amount: document.getElementById("p-irpf").value,
        irpf_rate: document.getElementById("p-rate").value,
        ss_contribution: document.getElementById("p-ss").value,
        flexible_exempt_amount: document.getElementById("p-flex").value || "0.00",
        is_extra_pay: document.getElementById("p-extra").value === "1",
      };
      if (!ed) body.employee_nif = state.user.nif;
      try {
        await api(ed ? `/api/v1/payrolls/${ed.id}` : "/api/v1/payrolls", {
          method: ed ? "PATCH" : "POST",
          body: JSON.stringify(body),
        });
        state.editingPayroll = null;
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  const payCancel = document.getElementById("pay-cancel-edit");
  if (payCancel) payCancel.onclick = (e) => { e.preventDefault(); state.editingPayroll = null; render(); };

  document.querySelectorAll("[data-view-pay]").forEach((row) => {
    row.onclick = (e) => {
      if (e.target.closest("button")) return;
      state.viewingPayroll = state.payrolls.find((p) => p.id === row.getAttribute("data-view-pay")) || null;
      render();
    };
  });
  document.querySelectorAll("[data-toggle-extra]").forEach((b) => {
    b.onclick = async (e) => {
      e.stopPropagation();
      const id = b.getAttribute("data-toggle-extra");
      const p = state.payrolls.find((x) => x.id === id);
      if (!p) return;
      try {
        await api(`/api/v1/payrolls/${id}`, { method: "PATCH", body: JSON.stringify({ is_extra_pay: !p.is_extra_pay }) });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  });
  document.querySelectorAll("[data-edit-pay]").forEach((b) => {
    b.onclick = (e) => {
      e.stopPropagation();
      state.editingPayroll = state.payrolls.find((p) => p.id === b.getAttribute("data-edit-pay")) || null;
      render(); window.scrollTo({ top: 0, behavior: "smooth" });
    };
  });
  document.querySelectorAll("[data-del-pay]").forEach((b) => {
    b.onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(es ? "¿Eliminar esta nómina?" : "Delete this payslip?")) return;
      try {
        await api(`/api/v1/payrolls/${b.getAttribute("data-del-pay")}`, { method: "DELETE" });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  });

  // Modal handlers
  const closePayModal = document.getElementById("close-pay-modal");
  if (closePayModal) closePayModal.onclick = () => { state.viewingPayroll = null; render(); };
  const payModalBg = document.getElementById("pay-modal-bg");
  if (payModalBg) payModalBg.onclick = (e) => { if (e.target === payModalBg) { state.viewingPayroll = null; render(); } };
  const mEditPay = document.getElementById("modal-edit-pay");
  if (mEditPay) {
    mEditPay.onclick = () => { state.editingPayroll = state.viewingPayroll; state.viewingPayroll = null; render(); };
  }
  const mDelPay = document.getElementById("modal-del-pay");
  if (mDelPay) {
    mDelPay.onclick = async () => {
      if (!confirm(es ? "¿Eliminar esta nómina?" : "Delete this payslip?")) return;
      await api(`/api/v1/payrolls/${state.viewingPayroll.id}`, { method: "DELETE" });
      state.viewingPayroll = null; await loadWorkspace(); render();
    };
  }

  // Profile, Password, 2FA, Sessions & GDPR Delete
  const profForm = document.getElementById("prof-form");
  if (profForm) {
    profForm.onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/v1/auth/profile", {
          method: "PATCH",
          body: JSON.stringify({
            full_name: document.getElementById("pf-name").value,
            autonomous_region: document.getElementById("pf-region").value,
            annual_payments: Number(document.getElementById("pf-pays").value),
            dependents_count: Number(document.getElementById("pf-dep").value),
            is_beckham_regime: document.getElementById("pf-beck").value === "1",
          }),
        });
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  const pwdForm = document.getElementById("pwd-form");
  if (pwdForm) {
    pwdForm.onsubmit = async (e) => {
      e.preventDefault();
      const nw = document.getElementById("pw-new").value;
      if (nw !== document.getElementById("pw-conf").value) {
        return alert(es ? "Las contraseñas nuevas no coinciden." : "New passwords do not match.");
      }
      try {
        await api("/api/v1/auth/change-password", {
          method: "POST",
          body: JSON.stringify({ current_password: document.getElementById("pw-cur").value, new_password: nw }),
        });
        alert(es ? "Contraseña actualizada correctamente." : "Password updated successfully.");
        pwdForm.reset();
      } catch (err) { alert(err.message); }
    };
  }
  const s2fa = document.getElementById("setup-2fa-btn");
  if (s2fa) {
    s2fa.onclick = async () => {
      state.totpSetup = await api("/api/v1/auth/2fa/setup", { method: "POST" });
      state.totpRecoveryCodes = null;
      render();
    };
  }
  const c2fa = document.getElementById("confirm-2fa-form");
  if (c2fa) {
    c2fa.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/v1/auth/2fa/confirm", {
          method: "POST",
          body: JSON.stringify({ code: document.getElementById("t2fa-code").value }),
        });
        state.totpSetup = null;
        state.totpRecoveryCodes = res.recovery_codes;
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  const d2fa = document.getElementById("dis-2fa-form");
  if (d2fa) {
    d2fa.onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/v1/auth/2fa/disable", {
          method: "POST",
          body: JSON.stringify({ code: document.getElementById("dis-2fa-code").value }),
        });
        state.totpRecoveryCodes = null;
        await loadWorkspace(); render();
      } catch (err) { alert(err.message); }
    };
  }
  const lall = document.getElementById("logout-all-btn");
  if (lall) {
    lall.onclick = async () => {
      await api("/api/v1/auth/logout-all", { method: "POST" });
      state.user = null; render();
    };
  }
  const openDel = document.getElementById("open-del-account");
  if (openDel) openDel.onclick = () => { state.deleteModalOpen = true; render(); };
  const cancelDel = document.getElementById("cancel-del-modal");
  if (cancelDel) cancelDel.onclick = () => { state.deleteModalOpen = false; render(); };
  const delForm = document.getElementById("del-account-form");
  if (delForm) {
    delForm.onsubmit = async (e) => {
      e.preventDefault();
      if (document.getElementById("del-confirm-txt").value.trim().toUpperCase() !== "ELIMINAR") {
        return alert(es ? "Escribe exactamente ELIMINAR." : "Type ELIMINAR to confirm.");
      }
      try {
        await api("/api/v1/auth/me", { method: "DELETE" });
        state.deleteModalOpen = false; state.user = null; render();
      } catch (err) { alert(err.message); }
    };
  }

  // Admin search & audit filters
  const admSearch = document.getElementById("adm-search");
  if (admSearch) {
    admSearch.oninput = () => {
      state.adminSearch = admSearch.value;
      render();
      const el = document.getElementById("adm-search");
      if (el) { el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
    };
  }
  const admAct = document.getElementById("adm-action");
  if (admAct) admAct.onchange = () => { state.adminAuditAction = admAct.value; render(); };
  const admFrom = document.getElementById("adm-from");
  if (admFrom) admFrom.onchange = () => { state.adminAuditFrom = admFrom.value; render(); };
  const admTo = document.getElementById("adm-to");
  if (admTo) admTo.onchange = () => { state.adminAuditTo = admTo.value; render(); };
  document.querySelectorAll("[data-del-user]").forEach((b) => {
    b.onclick = async () => {
      if (!confirm(es ? "¿Eliminar esta cuenta y todos sus datos? (Art. 17 RGPD)" : "Delete this account and all its data? (GDPR Art. 17)")) return;
      try {
        await api(`/api/v1/admin/users/${b.getAttribute("data-del-user")}`, { method: "DELETE" });
        state.adminData = await api("/api/v1/admin/overview"); render();
      } catch (err) { alert(err.message); }
    };
  });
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
