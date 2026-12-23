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

const GOOGLE_G_SVG = `<svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.4h6.5c-.3 1.5-1.1 2.8-2.4 3.6v3h3.9c2.3-2.1 3.5-5.2 3.5-8.7z"/><path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.2 0-5.9-2.1-6.8-5H1.2v3.1C3.2 21.3 7.3 24 12 24z"/><path fill="#FBBC05" d="M5.2 14.3c-.2-.7-.4-1.5-.4-2.3s.1-1.6.4-2.3V6.6H1.2C.4 8.2 0 10 0 12s.4 3.8 1.2 5.4l4-3.1z"/><path fill="#EA4335" d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4C18 1.2 15.2 0 12 0 7.3 0 3.2 2.7 1.2 6.6l4 3.1c.9-2.9 3.6-4.9 6.8-4.9z"/></svg>`;

const state = {
  lang: new URLSearchParams(location.search).get("lang") === "en" ? "en" : "es",
  privacy: localStorage.getItem("ft_privacy") === "1",
  isDemo: false,
  providers: { google_enabled: false, google_client_id: "", google_drive_enabled: false, google_api_key: "" },
  installPrompt: null,
  user: null,
  view: "dashboard",
  year: new Date().getFullYear(),
  oncallMonth: new Date().getMonth() + 1,
  summary: null,
  pensionSummary: null,
  payrolls: [],
  pensions: [],
  oncallConfig: null,
  reviewingDraft: null,
  aiExplanation: null,
  oncallShifts: [],
  oncallCallouts: [],
  oncallAudit: null,
  calendarData: null,
  calendarLocal: [],
  calendarYear: new Date().getFullYear(),
  demoCalendarRegion: "Madrid",
  deductions: null,
  deductionsBreakdown: null,
  deductionsCatalog: null,
  demoDeductionsRegion: "Madrid",
  jointCompareResult: null,
  jointCompareInput: { gross: "22000", ss: "" },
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
  simInput: { pct: "5", bonus: "0", irpf: "" },
  offerResult: null,
  offerInput: { cur: null, nw: null },
  totpSetup: null,
  totpRecoveryCodes: null,
  deleteModalOpen: false,
  confirmModal: null,
  tourStep: null,
  unverifiedEmail: null,
  resetToken: null,
  mfaToken: null,
  authTab: "login",
  msg: null,
  msgType: "ok",
  bulkUploadReport: [],
};

// Apply persisted privacy blur before first paint so F5 never exposes figures
if (state.privacy) document.body.classList.add("privacy-mode");

// Global keyboard shortcut: press "P" (outside inputs) to toggle Privacy Mode
document.addEventListener("keydown", (e) => {
  if (!state.user || e.ctrlKey || e.metaKey || e.altKey) return;
  const tag = (e.target && e.target.tagName) || "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
  if (e.key === "p" || e.key === "P") {
    e.preventDefault();
    togglePrivacy();
  }
});

// Capture PWA install prompt
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  state.installPrompt = e;
  if (state.user) render();
});

// Toast helper (dark FinTech glass, replaces browser alert)
function toast(message, type = "ok") {
  let stack = document.getElementById("ft-toast-stack");
  if (!stack) {
    stack = document.createElement("div");
    stack.id = "ft-toast-stack";
    stack.className = "toast-stack";
    document.body.appendChild(stack);
  }
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.25s";
    setTimeout(() => el.remove(), 260);
  }, 3600);
}

// Confirmation modal helper (replaces browser confirm)
function askConfirm(title, body, onConfirm) {
  state.confirmModal = { title, body, onConfirm };
  render();
}

// Loading button helper (blocks double-click during API calls)
async function withBusy(btn, busyLabel, fn) {
  const prev = btn ? btn.innerHTML : "";
  if (btn) {
    btn.disabled = true;
    btn.textContent = busyLabel;
  }
  try {
    return await fn();
  } finally {
    if (btn && btn.isConnected) {
      btn.disabled = false;
      btn.innerHTML = prev;
    }
  }
}

async function copyText(text, okMsg) {
  try {
    await navigator.clipboard.writeText(text);
    toast(okMsg, "ok");
  } catch {
    toast(state.lang === "es" ? "No se pudo copiar al portapapeles." : "Unable to copy.", "err");
  }
}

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
  localStorage.setItem("ft_privacy", state.privacy ? "1" : "0");
  document.body.classList.toggle("privacy-mode", state.privacy);
  render();
}

async function loadCalendar() {
  const url = state.isDemo
    ? `/api/v1/demo/holidays?year=${state.calendarYear}&region=${encodeURIComponent(state.demoCalendarRegion)}`
    : `/api/v1/calendar/holidays?year=${state.calendarYear}`;
  const res = await api(url);
  state.calendarData = res.calendar || null;
  state.calendarLocal = res.local_holidays || [];
}

async function loadWorkspace() {
  if (state.isDemo) {
    const [d] = await Promise.all([
      api(`/api/v1/demo?year=${state.year}`),
      loadCalendar().catch(() => {}),
    ]);
    state.user = d.user;
    state.payrolls = d.payrolls;
    state.summary = d.summary;
    state.pensionSummary = d.pension_summary;
    state.yearlyHistory = d.yearly_history || [];
    state.oncallConfig = d.oncall_config || null;
    state.oncallAudit = d.oncall_audit;
    state.deductions = d.deductions || null;
    state.deductionsBreakdown = d.deductions_breakdown || null;
    state.deductionsCatalog = d.deductions_catalog || null;
    state.demoDeductionsRegion = (d.deductions_catalog && d.deductions_catalog.region) || "Madrid";
    return;
  }
  const me = await api("/api/v1/auth/me");
  const [sum, pays, pens, ocCfg, ocSh, ocAud] = await Promise.all([
    api(`/api/v1/fiscal/summary?year=${state.year}`),
    api(`/api/v1/payrolls?year=${state.year}`),
    api(`/api/v1/pensions?year=${state.year}`),
    api("/api/v1/oncall/config"),
    api("/api/v1/oncall/shifts"),
    api(`/api/v1/oncall/audit?year=${state.year}&month=${state.oncallMonth}`),
    loadCalendar().catch(() => {}),
  ]);
  state.user = me.user;
  state.summary = sum.summary;
  state.pensionSummary = sum.pension_summary;
  state.yearlyHistory = sum.yearly_history || [];
  state.deductions = sum.deductions || null;
  state.deductionsBreakdown = sum.deductions_breakdown || null;
  state.deductionsCatalog = sum.deductions_catalog || null;
  state.payrolls = pays.items;
  state.pensions = pens.items;
  state.oncallConfig = ocCfg.config;
  state.oncallShifts = ocSh.shifts;
  state.oncallCallouts = ocSh.callouts;
  state.oncallAudit = ocAud.audit;

  if (
    !state.user.nif.startsWith("TMP") &&
    state.payrolls.length === 0 &&
    !localStorage.getItem("ft_tour_done") &&
    state.tourStep === null
  ) {
    state.tourStep = 0;
  }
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

// On-demand Google Drive Picker loader (scope drive.file only)
function loadScript(src) {
  return new Promise((resolve, reject) => {
    const existing = document.querySelector(`script[src="${src}"]`);
    if (existing) {
      if (existing.dataset.loaded === "1") return resolve();
      existing.remove();
    }
    const s = document.createElement("script");
    s.src = src;
    s.async = true;
    s.defer = true;
    s.onload = () => {
      s.dataset.loaded = "1";
      resolve();
    };
    s.onerror = () => {
      s.remove();
      reject(new Error("No se pudo cargar Google Picker (comprueba bloqueadores de anuncios)."));
    };
    document.head.appendChild(s);
  });
}

async function openGoogleDrivePicker(es) {
  try {
    await Promise.all([
      loadScript("https://apis.google.com/js/api.js"),
      loadScript("https://accounts.google.com/gsi/client"),
    ]);
    if (!window.gapi || typeof window.gapi.load !== "function") {
      throw new Error(
        es
          ? "No se pudo inicializar Google API (revisa si tienes un bloqueador activo)."
          : "Could not initialize Google API (check ad/tracker blockers)."
      );
    }
    await new Promise((res, rej) =>
      window.gapi.load("picker", { callback: res, onerror: () => rej(new Error("Error cargando Google Picker.")) })
    );
    const appId = (state.providers.google_client_id || "").split("-")[0];
    const tokenClient = window.google.accounts.oauth2.initTokenClient({
      client_id: state.providers.google_client_id,
      scope: "https://www.googleapis.com/auth/drive.file",
      callback: async (tokenResp) => {
        if (!tokenResp || !tokenResp.access_token) return;
        const oauthToken = tokenResp.access_token;
        const view = new window.google.picker.DocsView(window.google.picker.ViewId.DOCS);
        view.setMimeTypes("application/pdf");
        const picker = new window.google.picker.PickerBuilder()
          .enableFeature(window.google.picker.Feature.MULTISELECT_ENABLED)
          .setAppId(appId)
          .setOAuthToken(oauthToken)
          .setDeveloperKey(state.providers.google_api_key)
          .addView(view)
          .setCallback(async (data) => {
            if (data.action !== window.google.picker.Action.PICKED) return;
            const docs = data.docs || [];
            if (!docs.length) return;
            toast(es ? `Descargando ${docs.length} PDF(s) de Drive…` : `Fetching ${docs.length} PDF(s) from Drive…`, "ok");
            const fd = new FormData();
            for (const doc of docs) {
              const r = await fetch(`https://www.googleapis.com/drive/v3/files/${doc.id}?alt=media`, {
                headers: { Authorization: `Bearer ${oauthToken}` },
              });
              if (!r.ok) continue;
              const blob = await r.blob();
              fd.append("files", new File([blob], doc.name || "nomina.pdf", { type: "application/pdf" }));
            }
            const res = await api("/api/v1/payrolls/upload", { method: "POST", body: fd });
            state.bulkUploadReport = res.results || [];
            await loadWorkspace();
            render();
            toast(es ? "Lote de Google Drive procesado." : "Google Drive batch processed.", "ok");
          })
          .build();
        picker.setVisible(true);
      },
    });
    tokenClient.requestAccessToken({ prompt: "" });
  } catch (err) {
    toast(err.message, "err");
  }
}

function renderAuth() {
  const es = state.lang === "es";
  const privUrl = es ? "https://fiscaltracker.es/privacidad.html" : "https://fiscaltracker.es/en/privacy.html";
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
        <div class="mini-card"><h4>📊 ${es ? "Renta & Beckham" : "IRPF & Beckham"}</h4><p>${es ? "19 CCAA, 2.º pagador y Excel AEAT." : "19 regions, 24% flat & AEAT Excel."}</p></div>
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
        <div style="display:grid;gap:0.5rem;margin-bottom:0.85rem;">
          <button id="demo-btn" class="btn btn-secondary">👀 ${es ? "Probar Demo Interactiva (1 clic)" : "Try 1-Click Interactive Demo"}</button>
          ${state.providers.google_enabled ? `<a class="btn btn-google" href="/api/v1/auth/google/login">${GOOGLE_G_SVG} ${es ? "Continuar con Google" : "Continue with Google"}</a>` : ""}
        </div>
        <div class="tabs">
          <button id="tab-login" class="${state.authTab === "login" ? "active" : ""}">${es ? "Iniciar Sesión" : "Sign In"}</button>
          <button id="tab-reg" class="${state.authTab === "register" ? "active" : ""}">${es ? "Crear Cuenta" : "Sign Up"}</button>
        </div>
        ${state.authTab === "forgot" ? `
          <form id="forgot-form">
            <p style="font-size:0.86rem;color:var(--muted);margin-bottom:0.8rem;">${es ? "Te enviaremos un enlace de un solo uso para restablecer tu contraseña." : "We will email you a single-use link to reset your password."}</p>
            <div class="field"><label>${es ? "Correo electrónico" : "Email"}</label><input id="f-email" type="email" required/></div>
            <button class="btn btn-primary" type="submit">${es ? "Enviar enlace" : "Send link"}</button>
            <a href="#" id="back-login" style="display:block;margin-top:0.7rem;font-size:0.84rem;color:var(--emerald-bright);">← ${es ? "Volver" : "Back"}</a>
          </form>
        ` : state.authTab === "magic" ? `
          <form id="magic-form">
            <p style="font-size:0.86rem;color:var(--muted);margin-bottom:0.8rem;">${es ? "Recibe un enlace mágico de 15 minutos en tu correo para entrar sin contraseña." : "Receive a 15-minute magic link in your inbox to sign in without a password."}</p>
            <div class="field"><label>${es ? "Correo electrónico" : "Email"}</label><input id="m-email" type="email" required placeholder="tu@correo.es"/></div>
            <button class="btn btn-primary" type="submit">✨ ${es ? "Enviar enlace mágico" : "Send magic link"}</button>
            <a href="#" id="back-login" style="display:block;margin-top:0.7rem;font-size:0.84rem;color:var(--emerald-bright);">← ${es ? "Volver" : "Back"}</a>
          </form>
        ` : state.authTab === "reset" ? `
          <form id="reset-form">
            <div class="field"><label>${es ? "Nueva contraseña (8+)" : "New password (8+)"}</label><input id="rp-pwd" type="password" minlength="8" required autocomplete="new-password"/></div>
            <button class="btn btn-primary" type="submit">${es ? "Cambiar contraseña" : "Change password"}</button>
          </form>
        ` : state.authTab === "login" ? `
          <form id="login-form">
            <div class="field"><label>${es ? "Correo electrónico" : "Email"}</label><input id="l-email" type="email" required placeholder="tu@correo.es"/></div>
            <div class="field"><label>${es ? "Contraseña" : "Password"}</label><input id="l-pwd" type="password" required placeholder="••••••••"/></div>
            <button class="btn btn-primary" type="submit">${es ? "Entrar en mi espacio seguro" : "Sign in securely"}</button>
          </form>
          <div style="margin-top:0.65rem;font-size:0.82rem;display:flex;justify-content:space-between;gap:0.5rem;flex-wrap:wrap;">
            <a href="#" id="magic-link-tab" style="color:var(--emerald-bright);">✨ ${es ? "Entrar sin contraseña" : "Magic link"}</a>
            <a href="#" id="forgot-link" style="color:var(--muted);">${es ? "¿Olvidaste tu contraseña?" : "Forgot password?"}</a>
            ${state.unverifiedEmail ? `<a href="#" id="resend-link" style="color:var(--amber);">${es ? "Reenviar verificación" : "Resend verification"}</a>` : ""}
          </div>
        ` : `
          <form id="reg-form">
            <div class="field"><label>${es ? "Nombre completo" : "Full name"}</label><input id="r-name" required placeholder="Ana García"/></div>
            <div class="field-row">
              <div class="field"><label>${es ? "Correo" : "Email"}</label><input id="r-email" type="email" required placeholder="ana@correo.es"/></div>
              <div class="field"><label>NIF / NIE</label><input id="r-nif" required placeholder="12345678Z"/><div id="nif-hint" class="nif-hint"></div></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Contraseña (8+)" : "Password (8+)"}</label><input id="r-pwd" type="password" minlength="8" required/></div>
              <div class="field"><label>${es ? "Comunidad" : "Region"}</label><select id="r-region">${REGIONS.map((r) => `<option>${r}</option>`).join("")}</select></div>
            </div>
            <label class="check-row">
              <input id="r-rgpd" type="checkbox" required/>
              <span>${es ? `He leído y acepto la <a href="${privUrl}" target="_blank" rel="noopener">Política de Privacidad (RGPD)</a>.` : `I accept the <a href="${privUrl}" target="_blank" rel="noopener">Privacy Policy (GDPR)</a>.`}</span>
            </label>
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
      await withBusy(e.submitter, es ? "Verificando…" : "Verifying…", async () => {
        try {
          await api("/api/v1/auth/2fa/verify-login", {
            method: "POST",
            body: JSON.stringify({ mfa_token: state.mfaToken, code: document.getElementById("mfa-code").value }),
          });
          state.mfaToken = null; state.msg = null;
          await loadWorkspace(); render();
        } catch (err) { state.msg = err.message; state.msgType = "err"; render(); }
      });
    };
    document.getElementById("mfa-cancel").onclick = () => { state.mfaToken = null; state.msg = null; render(); };
    return;
  }

  document.getElementById("tab-login").onclick = () => { state.authTab = "login"; state.msg = null; render(); };
  document.getElementById("tab-reg").onclick = () => { state.authTab = "register"; state.msg = null; render(); };
  document.getElementById("demo-btn").onclick = async (e) => {
    await withBusy(e.currentTarget, es ? "Cargando Demo…" : "Loading Demo…", async () => {
      state.isDemo = true; state.msg = null;
      await loadWorkspace(); render();
    });
  };

  const mlTab = document.getElementById("magic-link-tab");
  if (mlTab) mlTab.onclick = (e) => { e.preventDefault(); state.authTab = "magic"; state.msg = null; render(); };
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
  const mf = document.getElementById("magic-form");
  if (mf) {
    mf.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Enviando…" : "Sending…", async () => {
        try {
          await api("/api/v1/auth/magic-link", { method: "POST", body: JSON.stringify({ email: document.getElementById("m-email").value }) });
          state.msg = es ? "Si tu correo está registrado, recibirás un enlace mágico en segundos." : "If your email is registered, you will receive a magic link shortly.";
          state.msgType = "ok"; state.authTab = "login"; render();
        } catch (err) { state.msg = err.message; state.msgType = "err"; render(); }
      });
    };
  }
  const ff = document.getElementById("forgot-form");
  if (ff) {
    ff.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Enviando…" : "Sending…", async () => {
        await api("/api/v1/auth/forgot-password", { method: "POST", body: JSON.stringify({ email: document.getElementById("f-email").value }) }).catch(() => {});
        state.msg = es ? "Si el correo existe, recibirás un enlace para restablecer la contraseña." : "If the email exists, you will receive a reset link.";
        state.msgType = "ok"; state.authTab = "login"; render();
      });
    };
  }
  const rsf = document.getElementById("reset-form");
  if (rsf) {
    rsf.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
        try {
          await api("/api/v1/auth/reset-password", { method: "POST", body: JSON.stringify({ token: state.resetToken, new_password: document.getElementById("rp-pwd").value }) });
          state.resetToken = null;
          state.msg = es ? "Contraseña actualizada. Ya puedes iniciar sesión." : "Password updated. You can now sign in.";
          state.msgType = "ok"; state.authTab = "login"; render();
        } catch (err) { state.msg = err.message; state.msgType = "err"; render(); }
      });
    };
  }

  const lf = document.getElementById("login-form");
  if (lf) {
    lf.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Entrando…" : "Signing in…", async () => {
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
      });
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
      await withBusy(e.submitter, es ? "Creando cuenta…" : "Creating account…", async () => {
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
      });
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

  if (!pays.length && !state.isDemo) {
    return `
      <div class="panel" style="border-color:var(--border-accent);padding:1.6rem;">
        <h3>👋 ${es ? `¡Bienvenido/a, ${esc(state.user.full_name)}! Empieza en 30 segundos` : `Welcome, ${esc(state.user.full_name)}! Start in 30 seconds`}</h3>
        <p style="color:var(--muted);font-size:0.9rem;margin-bottom:1rem;">${es ? "Aún no tienes nóminas registradas en " + state.year + ". Sube tus PDFs reales (se procesan en memoria y nunca se almacenan) o genera una nómina PDF de muestra con tu NIF para probar el motor al instante." : "You have no payslips for " + state.year + " yet. Upload your PDFs (processed in memory and discarded immediately) or generate a sample PDF with your tax ID."}</p>
        <div style="display:flex;gap:0.65rem;flex-wrap:wrap;">
          <button id="empty-go-pay" class="btn btn-primary btn-sm">📤 ${es ? "Subir mi primera nómina" : "Upload my first payslip"}</button>
          <button id="empty-sample-pdf" class="btn btn-secondary btn-sm">🧪 ${es ? "Generar nómina PDF de muestra con mi NIF" : "Generate sample PDF with my NIF"}</button>
          <button id="empty-open-tour" class="btn btn-secondary btn-sm">🧭 ${es ? "Ver visita guiada" : "Take guided tour"}</button>
        </div>
      </div>`;
  }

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

  const firstName = (state.user?.full_name || "").trim().split(/\s+/)[0] || (es ? "de nuevo" : "back");
  return `
    <div class="dash-hero">
      <div>
        <h2 class="dash-hero-title">${es ? `Hola, ${esc(firstName)}` : `Welcome back, ${esc(firstName)}`}</h2>
        <p class="dash-hero-sub">${es ? `Resumen fiscal ${state.year} · ${esc(state.user?.autonomous_region || "España")} · ${state.user?.annual_payments || 12} pagas` : `Tax summary ${state.year} · ${esc(state.user?.autonomous_region || "Spain")} · ${state.user?.annual_payments || 12} payments`}</p>
      </div>
      <div class="dash-hero-actions">
        <button type="button" class="btn btn-primary btn-sm" data-nav="payrolls">＋ ${es ? "Subir nómina" : "Upload payslip"}</button>
        <button id="dash-share-summary" type="button" class="btn btn-sm" title="${es ? "Copia un resumen sin tu sueldo ni datos personales" : "Copy a summary without salary or personal data"}">🔗 ${es ? "Compartir (sin PII)" : "Share (Zero-PII)"}</button>
        ${!state.isDemo ? `<a class="btn btn-sm" href="/api/v1/fiscal/report.pdf?year=${state.year}">⬇️ ${es ? "Informe PDF" : "PDF Report"}</a>` : ""}
      </div>
    </div>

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

    <div class="alert ${tlCls}" style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;">
      <span>${tlIcon} <strong>${esc(s.retention_label)}:</strong> ${esc(s.retention_advice)}</span>
      <button id="dash-explain-ai" type="button" class="btn btn-primary btn-xs">✨ ${es ? "Explicar mi Renta con IA" : "Explain my Renta (AI)"}</button>
    </div>
    ${state.aiExplanation ? `
      <div class="panel ai-explain-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;margin-bottom:0.55rem;">
          <strong style="font-size:0.96rem;">✨ ${esc(state.aiExplanation.headline)}</strong>
          <div style="display:flex;gap:0.4rem;align-items:center;">
            <span class="${state.aiExplanation.engine === "gemini_ai" ? "badge-ok" : "badge-info"}">${state.aiExplanation.engine === "gemini_ai" ? (state.aiExplanation.cached ? "🤖 Gemini Zero-PII (caché)" : "🤖 Gemini Zero-PII") : state.aiExplanation.engine === "demo_preset" ? "🧪 Demo" : "⚡ Diagnóstico local"}</span>
            <button id="copy-ai-explain-btn" type="button" class="btn btn-secondary btn-xs">📋 ${es ? "Copiar" : "Copy"}</button>
          </div>
        </div>
        <p style="font-size:0.88rem;color:#CBD5E1;margin-bottom:0.65rem;">${esc(state.aiExplanation.summary)}</p>
        <div class="grid-2" style="margin-bottom:0;">
          <div>
            <div style="font-size:0.76rem;font-weight:700;color:var(--muted);margin-bottom:0.35rem;text-transform:uppercase;">${es ? "Factores clave" : "Key drivers"}</div>
            <ul class="ai-list">${(state.aiExplanation.key_drivers || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
          </div>
          <div>
            <div style="font-size:0.76rem;font-weight:700;color:var(--emerald-bright);margin-bottom:0.35rem;text-transform:uppercase;">${es ? "Acciones recomendadas" : "Recommended actions"}</div>
            <ul class="ai-list">${(state.aiExplanation.recommended_actions || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
          </div>
        </div>
      </div>
    ` : ""}
    ${s.recommended_remaining_irpf_rate != null && s.months_covered > 0 ? `<div class="alert alert-ok">🎯 <strong>${es ? "Ajuste Modelo 145" : "Modelo 145 Adjustment"}:</strong> ${es ? `IRPF recomendado para los meses restantes: <strong>${pct(s.recommended_remaining_irpf_rate)}</strong> · ${s.renta_filing_required ? "Obligado a presentar Renta" : "Por debajo del umbral obligatorio"}.` : `Recommended remaining IRPF rate: <strong>${pct(s.recommended_remaining_irpf_rate)}</strong>.`}</div>` : ""}
    ${s.multi_payer_alert ? `<div class="alert alert-warn">⚠️ ${esc(s.multi_payer_alert)}</div>` : ""}
    ${(s.payroll_audit_alerts || []).length ? `<div class="alert alert-warn"><strong>🔎 ${es ? "Auditor Automático de Nóminas:" : "Automated Payslip Auditor:"}</strong><ul class="ai-list" style="margin-top:0.35rem;">${s.payroll_audit_alerts.map((a) => `<li>${esc(a)}</li>`).join("")}</ul></div>` : ""}
    ${q4Margin > 0 ? `<div class="alert alert-ok">🎯 <strong>${es ? "Margen Plan de Pensiones:" : "Pension Margin:"}</strong> ${es ? "Te quedan" : "Remaining"} <span class="sensitive">${eur(q4Margin)}</span> (${es ? "ahorro fiscal actual:" : "current tax savings:"} <span class="sensitive">${eur(pen.estimated_tax_savings_eur)}</span>).</div>` : ""}
    <div class="alert ${num(s.deductions_savings_eur) > 0 ? "alert-ok" : "alert-warn"}" style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;">
      <span>${num(s.deductions_savings_eur) > 0
        ? `🧾 <strong>${es ? "Ayudas Renta aplicadas:" : "Applied Renta Tax Aids:"}</strong> ${es ? "Ahorras" : "Saving"} <span class="sensitive"><strong>${eur(s.deductions_savings_eur)}</strong></span> ${es ? "en tu declaración estimada." : "on your estimated tax bill."}`
        : `🧾 <strong>${es ? "Optimiza tu Renta:" : "Optimize your Renta:"}</strong> ${es ? "Añade alquiler, hipoteca pre-2013, guardería, donativos, gimnasio o vehículo eléctrico para calcular tu devolución exacta." : "Add rent, pre-2013 mortgage, daycare, donations, gym or EV deductions for an exact Renta forecast."}`
      }</span>
      <button id="dash-go-deductions" class="btn btn-secondary btn-xs">🧾 ${num(s.deductions_savings_eur) > 0 ? (es ? "Ajustar ayudas" : "Edit aids") : (es ? "Calcular ayudas" : "Calculate aids")}</button>
    </div>

    ${chartsHtml}

    <div class="grid-2">
      <div class="panel" style="margin-bottom:0;">
        <h3>🔮 ${es ? "Simulador «Qué pasa si…»" : "What-If Fiscal Simulator"}</h3>
        <form id="sim-form" class="field-row">
          <div class="field"><label>${es ? "Subida / bajada salarial (%)" : "Salary change (%)"}</label><input id="sim-pct" type="number" step="any" value="${esc(state.simInput.pct)}"/></div>
          <div class="field"><label>${es ? "Bonus extra (€)" : "Extra bonus (€)"}</label><input id="sim-bonus" type="number" step="any" value="${esc(state.simInput.bonus)}"/></div>
          <div class="field"><label>${es ? "IRPF personalizado (%)" : "Custom IRPF (%)"}</label><input id="sim-irpf" type="number" step="any" value="${esc(state.simInput.irpf)}" placeholder="${es ? "Auto" : "Auto"}"/></div>
          <button class="btn btn-primary btn-sm" type="submit">🧮 ${es ? "Simular" : "Simulate"}</button>
        </form>
        ${state.simResult ? `
          <div class="detail-grid" style="margin-top:0.85rem;">
            <div class="detail-item"><span>${es ? "Bruto simulado" : "Simulated Gross"}</span><strong class="sensitive">${eur(state.simResult.simulated_annual_gross)}</strong></div>
            <div class="detail-item"><span>${es ? "Cuota IRPF anual" : "Annual IRPF"}</span><strong class="sensitive">${eur(state.simResult.simulated_irpf_liability)}</strong></div>
            <div class="detail-item"><span>${es ? "Renta estimada" : "Renta Delta"}</span><strong class="sensitive">${eur(state.simResult.simulated_renta_delta)}</strong></div>
            <div class="detail-item"><span>${es ? "Neto anual simulado" : "Simulated Annual Net"}</span><strong class="sensitive" style="color:var(--emerald-bright);">${eur(state.simResult.simulated_annual_net)}</strong></div>
          </div>
          <button id="copy-sim-btn" class="btn btn-secondary btn-xs" style="margin-top:0.35rem;">📋 ${es ? "Copiar resumen" : "Copy summary"}</button>
        ` : ""}
      </div>

      <div class="panel" style="margin-bottom:0;">
        <h3>💼 ${es ? "Comparador de Nueva Oferta Salarial" : "Job Offer Net Comparator"}</h3>
        <form id="offer-form" class="field-row">
          <div class="field"><label>${es ? "Bruto actual (€)" : "Current gross (€)"}</label><input id="off-cur" type="number" step="any" min="0" required value="${esc(state.offerInput.cur ?? Math.round(num(s.projected_annual_gross) || 40000))}"/></div>
          <div class="field"><label>${es ? "Nueva oferta (€)" : "Offer gross (€)"}</label><input id="off-new" type="number" step="any" min="0" required value="${esc(state.offerInput.nw ?? Math.round((num(s.projected_annual_gross) || 40000) + 8000))}"/></div>
          <button class="btn btn-primary btn-sm" type="submit">⚖️ ${es ? "Comparar" : "Compare"}</button>
        </form>
        ${state.offerResult ? `
          <div class="detail-grid" style="margin-top:0.85rem;">
            <div class="detail-item"><span>${es ? "Neto mensual actual" : "Current monthly net"}</span><strong class="sensitive">${eur(state.offerResult.current_monthly_net)}</strong></div>
            <div class="detail-item"><span>${es ? "Neto mensual oferta" : "Offer monthly net"}</span><strong class="sensitive">${eur(state.offerResult.offer_monthly_net)}</strong></div>
            <div class="detail-item"><span>${es ? "Ganancia neta/mes" : "Monthly gain"}</span><strong class="sensitive" style="color:${num(state.offerResult.monthly_net_delta) >= 0 ? "var(--emerald-bright)" : "#F87171"};">${num(state.offerResult.monthly_net_delta) >= 0 ? "+" : ""}${eur(state.offerResult.monthly_net_delta)}</strong></div>
            <div class="detail-item"><span>${es ? "IRPF efectivo oferta" : "Offer effective IRPF"}</span><strong class="sensitive">${pct(state.offerResult.offer_effective_rate)}</strong></div>
          </div>
          <button id="copy-offer-btn" class="btn btn-secondary btn-xs" style="margin-top:0.35rem;">📋 ${es ? "Copiar resumen" : "Copy summary"}</button>
        ` : ""}
      </div>
    </div>

    <div class="grid-2">
      <div class="panel" style="margin-bottom:0;">
        <h3>📑 ${es ? "Exportación Listo para la Renta (Casillas AEAT)" : "Tax-Ready Exports (AEAT Modelo 100)"}</h3>
        <div style="display:flex;gap:0.65rem;flex-wrap:wrap;">
          ${!state.isDemo ? `
            <a class="btn btn-primary btn-sm" href="/api/v1/fiscal/report.pdf?year=${state.year}">⬇️ PDF Modelo 100</a>
            <a class="btn btn-secondary btn-sm" href="/api/v1/fiscal/report.xlsx?year=${state.year}">⬇️ Excel (.xlsx)</a>
          ` : `<span style="color:var(--muted);font-size:0.86rem;">${es ? "Crea una cuenta para descargar PDF y Excel de tus datos reales." : "Sign up to download PDF and Excel for your real payslips."}</span>`}
        </div>
      </div>

      <div class="panel" style="margin-bottom:0;">
        <h3>🏠 ${es ? "Capacidad Hipotecaria (Tracker Suite)" : "Mortgage Affordability (Tracker Suite)"}</h3>
        <p style="font-size:0.83rem;color:var(--muted);margin-bottom:0.75rem;">${es ? `Con tu neto mensual medio (<strong class="sensitive" style="color:var(--text);">${eur(avgNet)}</strong>), el Banco de España recomienda una cuota máxima entre <strong class="sensitive" style="color:var(--emerald-bright);">${eur(avgNet * 0.30)}</strong> (30 %) y <strong class="sensitive" style="color:var(--text);">${eur(avgNet * 0.35)}</strong> (35 %).` : `With your average monthly net (<strong class="sensitive" style="color:var(--text);">${eur(avgNet)}</strong>), the recommended 30%–35% mortgage ceiling is <strong class="sensitive" style="color:var(--emerald-bright);">${eur(avgNet * 0.30)}</strong> – <strong class="sensitive" style="color:var(--text);">${eur(avgNet * 0.35)}</strong>.`}</p>
        <a class="btn btn-sm" href="${es ? "https://app.hometracker.es" : "https://hometracker.es/en/"}" target="_blank" rel="noopener noreferrer">🏠 ${es ? "Simular hipoteca en HomeTracker ↗" : "Simulate mortgage in HomeTracker ↗"}</a>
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
  const breakdown = (aud && aud.daily_breakdown) || [];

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
        ${aud.hr_claim_draft ? `<div class="alert alert-warn"><div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;flex-wrap:wrap;"><strong>${es ? "Borrador de Reclamación a RRHH:" : "HR Claim Draft:"}</strong><button id="copy-hr-btn" class="btn btn-secondary btn-xs">📋 ${es ? "Copiar borrador RRHH" : "Copy HR draft"}</button></div><pre style="white-space:pre-wrap;margin-top:0.5rem;font-family:inherit;">${esc(aud.hr_claim_draft)}</pre></div>` : ""}
      ` : ""}
    </div>

    ${breakdown.length ? `
    <div class="panel">
      <h3>📆 ${es ? "Desglose Día a Día" : "Day-by-Day Breakdown"} (${mNames[state.oncallMonth - 1]} ${state.year})</h3>
      <div class="table-wrap"><table><thead><tr><th>${es ? "Fecha" : "Date"}</th><th>${es ? "Tipo día" : "Day type"}</th><th>${es ? "Horas Guardia" : "Standby h"}</th><th>${es ? "Importe Guardia" : "Standby €"}</th><th>${es ? "Horas Extra" : "OT h"}</th><th>${es ? "Importe Extra" : "OT €"}</th></tr></thead><tbody>
        ${breakdown.map((d) => `<tr><td>${esc(d.date)}</td><td><span class="${d.day_type.includes("Especial") ? "badge-err" : d.day_type.startsWith("Festivo") || d.day_type.includes("Dom") || d.day_type.includes("Sáb") ? "badge-warn" : "badge-muted"}">${esc(d.day_type)}</span></td><td>${Number(d.standby_hours).toFixed(2).replace(".", ",")} h</td><td class="sensitive">${eur(d.standby_eur)}</td><td>${Number(d.overtime_hours).toFixed(2).replace(".", ",")} h</td><td class="sensitive">${eur(d.overtime_eur)}</td></tr>`).join("")}
      </tbody></table></div>
    </div>` : ""}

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
          <form id="ics-form" style="margin-bottom:1rem;">
            <div class="dropzone" id="ics-drop">
              <input id="ics-file" type="file" accept=".ics"/>
              <div class="dropzone-title">📅 ${es ? "Arrastra aquí tu calendario .ics o pulsa para elegir" : "Drag & drop your .ics calendar or click to browse"}</div>
              <div class="dropzone-sub" id="ics-file-name">${es ? "Compatible con Google Calendar, Outlook e iCal (máx. 5 MB)" : "Google Calendar, Outlook & iCal compatible (max 5 MB)"}</div>
            </div>
            <button class="btn btn-secondary btn-sm" style="margin-top:0.65rem;" type="submit">📥 ${es ? "Importar rotaciones .ics" : "Import .ics shifts"}</button>
          </form>

          <form id="week-shift-form" class="field-row" style="margin-bottom:0.85rem;padding:0.75rem;border-radius:12px;background:rgba(16,185,129,0.06);border:1px solid var(--border-accent);">
            <div class="field" style="margin-bottom:0;"><label>⚡ ${es ? "Inicio semana completa (7 días)" : "Full 7-day week start"}</label><input id="wk-start-date" type="date" required value="${today}"/></div>
            <div class="field" style="margin-bottom:0;"><label>🕒 ${es ? "Hora de inicio" : "Start time"}</label><input id="wk-start-time" type="time" required value="00:00"/></div>
            <button class="btn btn-primary btn-sm" type="submit">📅 ${es ? "Añadir semana (7 días)" : "Add full week (7d)"}</button>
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

function renderCalendarView(es) {
  const cal = state.calendarData;
  if (!cal) {
    return `<div class="panel"><p style="color:var(--muted);">${es ? "Cargando calendario laboral…" : "Loading labor calendar…"}</p></div>`;
  }
  const mNames = es ? MONTHS_ES : MONTHS_EN;
  const icsUrl = state.isDemo
    ? `/api/v1/demo/holidays.ics?year=${cal.year}&region=${encodeURIComponent(cal.region)}`
    : `/api/v1/calendar/holidays.ics?year=${cal.year}`;
  const next = cal.next_holiday;
  const loc1 = state.calendarLocal[0] || { holiday_date: "", name: "" };
  const loc2 = state.calendarLocal[1] || { holiday_date: "", name: "" };
  const scopeBadge = (sc) => {
    if (sc === "national") return `<span class="badge-ok">${es ? "Nacional" : "National"}</span>`;
    if (sc === "regional") return `<span class="badge-info">${es ? "Autonómico" : "Regional"}</span>`;
    return `<span class="badge-warn">${es ? "Local" : "Local"}</span>`;
  };
  const bridgeBadge = (bt) => {
    if (bt === "long_weekend") return `<span class="badge-ok">${es ? "Fin de sem. largo" : "Long weekend"}</span>`;
    if (bt === "bridge") return `<span class="badge-info">${es ? "Posible puente" : "Bridge option"}</span>`;
    return `<span style="color:var(--muted);font-size:0.8rem;">—</span>`;
  };

  return `
    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;margin-bottom:0.9rem;">
        <div style="display:flex;align-items:center;gap:0.6rem;flex-wrap:wrap;">
          <h3 style="margin-bottom:0;">📅 ${es ? "Calendario Laboral" : "Labor Calendar"} · ${esc(cal.region)} (${cal.year})</h3>
          <span class="badge-muted">${esc(cal.boe_reference)}</span>
        </div>
        <div style="display:flex;gap:0.5rem;align-items:center;flex-wrap:wrap;">
          ${state.isDemo ? `
            <select id="cal-region-sel" class="year-select" style="width:auto;min-width:170px;margin-top:0;" aria-label="${es ? "Comunidad Autónoma" : "Autonomous Region"}">
              ${REGIONS.map((r) => `<option value="${esc(r)}" ${r === state.demoCalendarRegion ? "selected" : ""}>${esc(r)}</option>`).join("")}
            </select>
          ` : ""}
          <select id="cal-year-sel" class="year-select" style="width:auto;min-width:96px;margin-top:0;" aria-label="${es ? "Año calendario" : "Calendar year"}">
            ${[2025, 2026, 2027].map((y) => `<option value="${y}" ${y === state.calendarYear ? "selected" : ""}>${y}</option>`).join("")}
          </select>
          <a class="btn btn-secondary btn-sm" href="${icsUrl}">⬇️ ${es ? "Descargar .ics" : "Download .ics"}</a>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">${es ? "Próximo festivo" : "Next Holiday"}</div>
          <div class="kpi-val" style="font-size:1.1rem;">${next ? esc(next.name) : (es ? "Sin pendientes" : "None left")}</div>
          <div class="kpi-sub">${next ? `${next.date} · ${next.days_until === 0 ? (es ? "¡Hoy!" : "Today!") : (es ? `En ${next.days_until} días` : `In ${next.days_until} days`)}` : (es ? "Ejercicio completado" : "Year completed")}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">${es ? "Festivos BOE / Total" : "Holidays Total"}</div>
          <div class="kpi-val">${cal.total_holidays}</div>
          <div class="kpi-sub">${cal.remaining_holidays} ${es ? "restantes en" : "remaining in"} ${cal.year}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">${es ? `Días laborables (${mNames[(cal.active_month || 1) - 1]})` : `Working days (${mNames[(cal.active_month || 1) - 1]})`}</div>
          <div class="kpi-val">${cal.working_days_current_month}</div>
          <div class="kpi-sub">${cal.working_days_year} ${es ? "laborables en" : "business days in"} ${cal.year}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">${es ? "Puentes y fines largos" : "Long Weekends & Bridges"}</div>
          <div class="kpi-val">${cal.bridges_count}</div>
          <div class="kpi-sub">${es ? "Conectados al Auditor de Guardias" : "Synced with On-Call Auditor"}</div>
        </div>
      </div>

      ${cal.is_canarias_insular_note ? `<div class="alert alert-ok" style="margin-top:0.85rem;margin-bottom:0;">🏝️ ${es ? "En Canarias, el 12.º festivo corresponde a la festividad propia de cada isla: puedes añadirla aquí como festivo local para que cuente en tus guardias." : "In the Canary Islands, the 12th official holiday depends on your specific island: add it below as a local holiday to sync it with your on-call rates."}</div>` : ""}
    </div>

    <div class="grid-2">
      <div class="panel" style="margin-bottom:0;">
        <h3>🗓️ ${es ? "Relación de Festivos Oficiales" : "Official Public Holidays"} (${cal.year})</h3>
        <div class="table-wrap"><table><thead><tr><th>${es ? "Fecha" : "Date"}</th><th>${es ? "Día" : "Day"}</th><th>${es ? "Festivo" : "Holiday"}</th><th>${es ? "Ámbito" : "Scope"}</th><th>${es ? "Descanso" : "Break"}</th></tr></thead><tbody>
          ${(cal.holidays || []).map((h) => `<tr><td><strong>${esc(h.date)}</strong></td><td>${esc(es ? h.weekday_label_es : h.weekday_label_en)}</td><td>${esc(h.name)}</td><td>${scopeBadge(h.scope)}</td><td>${bridgeBadge(h.bridge_type)}</td></tr>`).join("")}
        </tbody></table></div>
      </div>

      <div class="panel" style="margin-bottom:0;">
        <h3>🏙️ ${es ? "Tus 2 Festivos Locales (Opcionales)" : "Your 2 Local Holidays (Optional)"}</h3>
        <div class="alert alert-ok" style="font-size:0.85rem;line-height:1.5;margin-bottom:1rem;">
          ${es
            ? "En España, el <strong>Estatuto de los Trabajadores (Art. 37.2)</strong> fija <strong>14 festivos laborales al año</strong>: <strong>12</strong> los establece el BOE a nivel nacional y autonómico (ya cargados automáticamente según tu CCAA) y los <strong>2 restantes son festivos locales</strong> fijados por cada Ayuntamiento. Como existen más de 8.100 municipios, puedes añadir aquí tus 2 festivos locales para que tu calendario y el <strong>Auditor de Guardias</strong> los tarifen automáticamente como festivo."
            : "Under Spanish labor law (<strong>Estatuto de los Trabajadores, Art. 37.2</strong>), employees get <strong>14 public holidays per year</strong>: <strong>12</strong> are set at national &amp; regional (CCAA) level by the BOE (loaded automatically above), and the remaining <strong>2 are local holidays</strong> set by each municipality (>8,100 in Spain). Add your 2 optional local holidays here so both this calendar and the <strong>On-Call Auditor</strong> apply holiday rates automatically."}
        </div>
        ${!state.isDemo ? `
          <form id="local-holidays-form">
            <div class="field-row">
              <div class="field"><label>${es ? "Festivo local 1 · Fecha" : "Local holiday 1 · Date"}</label><input id="loc1-date" type="date" min="${state.calendarYear}-01-01" max="${state.calendarYear}-12-31" value="${esc(loc1.holiday_date || "")}"/></div>
              <div class="field"><label>${es ? "Nombre (ej. San Isidro)" : "Name (e.g. Patron Saint)"}</label><input id="loc1-name" maxlength="120" placeholder="${es ? "Ej. San Isidro / Fiesta local" : "e.g. Local holiday"}" value="${esc(loc1.name || "")}"/></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Festivo local 2 · Fecha" : "Local holiday 2 · Date"}</label><input id="loc2-date" type="date" min="${state.calendarYear}-01-01" max="${state.calendarYear}-12-31" value="${esc(loc2.holiday_date || "")}"/></div>
              <div class="field"><label>${es ? "Nombre (ej. La Almudena)" : "Name (e.g. City Day)"}</label><input id="loc2-name" maxlength="120" placeholder="${es ? "Ej. La Almudena / Fiesta local" : "e.g. City holiday"}" value="${esc(loc2.name || "")}"/></div>
            </div>
            <button class="btn btn-primary btn-sm" type="submit">💾 ${es ? "Guardar festivos locales" : "Save local holidays"}</button>
          </form>
        ` : `<p style="color:var(--muted);font-size:0.86rem;">${es ? "Inicia sesión para guardar tus 2 festivos locales en tu perfil y sincronizarlos con el Auditor de Guardias." : "Sign in to save your 2 municipal holidays and sync them with the On-Call Auditor."}</p>`}
      </div>
    </div>`;
}

function renderPensionsView(es) {
  const pen = state.pensionSummary;
  const ed = state.editingPension;
  const today = new Date().toISOString().slice(0, 10);
  return `
    <div class="grid-2">
      <div class="panel" style="margin-bottom:0;">
        <h3>🏦 ${es ? "Plan de Pensiones" : "Pension Plan"} (${state.year})</h3>
        ${pen ? `<p style="margin-bottom:0.85rem;">${es ? "Aportado:" : "Contributed:"} <strong class="sensitive">${eur(pen.total_contributed || pen.individual_contributed)}</strong> · ${es ? "Margen restante:" : "Remaining margin:"} <strong class="sensitive">${eur(pen.remaining_individual_margin)}</strong> · ${es ? "Ahorro IRPF:" : "Est. IRPF savings:"} <strong class="sensitive" style="color:var(--emerald-bright);">${eur(pen.estimated_tax_savings_eur)}</strong></p>` : ""}
        ${!state.isDemo ? `
          ${ed ? `<div class="alert alert-warn" style="margin-bottom:0.8rem;">✏️ ${es ? "Editando aportación" : "Editing contribution"} · <a href="#" id="pen-cancel-edit" style="color:var(--emerald-bright);">${es ? "Cancelar" : "Cancel"}</a></div>` : ""}
          <form id="pen-form" class="field-row">
            <div class="field"><label>${es ? "Importe (€)" : "Amount (€)"}</label><input id="pen-amt" type="number" step="0.01" min="0.01" required value="${ed ? ed.amount : ""}"/></div>
            <div class="field"><label>${es ? "Fecha" : "Date"}</label><input id="pen-date" type="date" required value="${ed ? ed.contribution_date : today}"/></div>
            <div class="field"><label>${es ? "Tipo" : "Type"}</label><select id="pen-type"><option value="individual" ${!ed || ed.plan_type === "individual" ? "selected" : ""}>Individual</option><option value="employer_promoted" ${ed && ed.plan_type === "employer_promoted" ? "selected" : ""}>${es ? "Promovido por empresa" : "Employer-promoted"}</option></select></div>
            <div class="field"><label>${es ? "Entidad" : "Provider"}</label><input id="pen-prov" placeholder="${es ? "Entidad gestora" : "Pension provider"}" value="${ed ? esc(ed.provider_name) : ""}"/></div>
            <button class="btn btn-primary btn-sm" type="submit">${ed ? (es ? "💾 Guardar cambios" : "💾 Save changes") : (es ? "➕ Registrar aportación" : "➕ Add contribution")}</button>
          </form>` : ""}
      </div>

      ${!state.isDemo ? `
      <div class="panel" style="margin-bottom:0;">
        <h3>📥 ${es ? "Importar Aportaciones desde CSV" : "Import Contributions from CSV"}</h3>
        <form id="pen-csv-form">
          <div class="dropzone" id="pen-csv-drop">
            <input id="pen-csv-file" type="file" accept=".csv,text/csv"/>
            <div class="dropzone-title">📊 ${es ? "Arrastra aquí tu CSV de Indexa, MyInvestor o formato fecha,importe,entidad" : "Drag & drop your CSV (date,amount,provider)"}</div>
            <div class="dropzone-sub" id="pen-csv-name">${es ? "Soporta separador por coma o punto y coma (máx. 2 MB)" : "Comma or semicolon separated (max 2 MB)"}</div>
          </div>
          <button class="btn btn-secondary btn-sm" style="margin-top:0.7rem;" type="submit">📥 ${es ? "Importar CSV" : "Import CSV"}</button>
        </form>
      </div>` : ""}
    </div>

    ${!state.isDemo ? `
    <div class="panel" style="margin-top:1rem;">
      <h3>📋 ${es ? "Aportaciones registradas" : "Registered contributions"} (${state.year})</h3>
      ${state.pensions.length ? `<div class="table-wrap"><table><thead><tr><th>${es ? "Fecha" : "Date"}</th><th>${es ? "Tipo" : "Type"}</th><th>${es ? "Entidad" : "Provider"}</th><th>${es ? "Importe" : "Amount"}</th><th></th></tr></thead><tbody>
        ${state.pensions.map((c) => `<tr><td>${c.contribution_date}</td><td>${c.plan_type === "individual" ? "Individual" : (es ? "Empresa" : "Employer")}</td><td class="sensitive">${esc(c.provider_name || "—")}</td><td class="sensitive">${eur(c.amount)}</td><td style="white-space:nowrap;"><button class="btn btn-secondary btn-xs" data-edit-pen="${c.id}" title="${es ? "Editar" : "Edit"}">✏️</button> <button class="btn btn-danger btn-xs" data-del-pen="${c.id}" title="${es ? "Eliminar" : "Delete"}">🗑️</button></td></tr>`).join("")}
      </tbody></table></div>` : `<p style="color:var(--muted);font-size:0.86rem;">${es ? "Aún no has registrado aportaciones este año." : "No contributions registered for this year yet."}</p>`}
    </div>` : ""}`;
}

function defaultDeductionsPayload() {
  return {
    union_dues_eur: "0.00",
    professional_college_eur: "0.00",
    legal_defense_eur: "0.00",
    geographic_mobility: false,
    active_worker_disability: "none",
    spouse_pension_eur: "0.00",
    joint_filing_mode: "individual",
    compensatory_pension_eur: "0.00",
    taxpayer_age: 30,
    children_under_3_count: 0,
    ascendants_65_count: 0,
    ascendants_75_count: 0,
    taxpayer_disability: "none",
    taxpayer_disability_assistance: false,
    dependents_disability_33_count: 0,
    dependents_disability_65_count: 0,
    dependents_disability_assistance_count: 0,
    mortgage_pre_2013_eur: "0.00",
    rent_pre_2015_eur: "0.00",
    donations_ngo_eur: "0.00",
    donations_ngo_recurrent: false,
    political_party_dues_eur: "0.00",
    energy_efficiency_20_eur: "0.00",
    energy_efficiency_40_eur: "0.00",
    energy_efficiency_60_eur: "0.00",
    ev_purchase_eur: "0.00",
    ev_charger_eur: "0.00",
    startup_investment_eur: "0.00",
    ceuta_melilla_resident: false,
    child_alimony_eur: "0.00",
    maternity_children_count: 0,
    maternity_daycare_eur: "0.00",
    maternity_already_received_advance: false,
    large_family_category: "none",
    large_family_extra_children: 0,
    large_family_already_received_advance: false,
    disability_care_dependents_count: 0,
    disability_care_already_received_advance: false,
    single_parent_2_children: false,
    single_parent_already_received_advance: false,
    regional_items: {},
    other_autonomic_deduction_eur: "0.00",
    savings_interest_dividends_eur: "0.00",
    savings_capital_gains_eur: "0.00",
    savings_capital_losses_eur: "0.00",
    savings_withholdings_eur: "0.00",
  };
}

function renderDeductionsView(es) {
  const s = state.summary || {};
  const d = state.deductions || defaultDeductionsPayload();
  const bd = state.deductionsBreakdown;
  const cat = state.deductionsCatalog || { region: state.user.autonomous_region, is_foral: false, rules: [] };
  const activeRegion = state.isDemo ? state.demoDeductionsRegion : (cat.region || state.user.autonomous_region);
  const num = (v) => Number(v || 0);

  const baseLiab = bd ? num(bd.baseline_irpf_liability) : num(s.estimated_annual_irpf_liability);
  const finalLiab = bd ? num(bd.final_irpf_liability) : num(s.estimated_annual_irpf_liability);
  const savings = bd ? num(bd.total_tax_savings_eur) : num(s.deductions_savings_eur);
  const projWithheld = num(s.projected_annual_irpf_withheld);
  const rentaDelta = bd ? (projWithheld - finalLiab) : num(s.projected_renta_delta);

  const regStatusList = (bd && bd.regional_items_status && bd.regional_items_status.length)
    ? bd.regional_items_status
    : (cat.rules || []).map((r) => ({ ...r, eligible: true, ineligible_reason: "", entered_value: (d.regional_items && d.regional_items[r.id]) || "0.00", computed_deduction: "0.00" }));

  const nField = (id, label, val, hint, opts = {}) => `
    <div class="field" style="margin-bottom:0;">
      <label for="${id}">${label}</label>
      <input id="${id}" type="number" min="${opts.min ?? 0}" ${opts.max != null ? `max="${opts.max}"` : ""} step="${opts.step ?? "0.01"}" value="${esc(val ?? 0)}"/>
      ${hint ? `<span class="ded-hint">${hint}</span>` : ""}
    </div>`;

  const chkField = (id, label, checked, hint) => `
    <div>
      <label class="check-row" style="margin:0.2rem 0 0;"><input id="${id}" type="checkbox" ${checked ? "checked" : ""}/><span><strong>${label}</strong></span></label>
      ${hint ? `<span class="ded-hint">${hint}</span>` : ""}
    </div>`;

  return `
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">${es ? "Cuota IRPF sin ayudas" : "IRPF Without Aids"}</div>
        <div class="kpi-val sensitive">${eur(baseLiab)}</div>
        <div class="kpi-sub" style="color:var(--muted);">${esc(activeRegion)} · ${es ? "Retenido:" : "Withheld:"} <span class="sensitive">${eur(projWithheld)}</span></div>
      </div>
      <div class="kpi-card" style="border-color:var(--border-accent);">
        <div class="kpi-label">${es ? "Ahorro total en ayudas" : "Total Tax Savings"}</div>
        <div class="kpi-val sensitive" style="color:var(--emerald-bright);">+${eur(savings)}</div>
        <div class="kpi-sub">${bd && bd.applied_items ? `${bd.applied_items.length} ${es ? "concepto(s) aplicado(s)" : "item(s) applied"}` : (es ? "Completa los bloques" : "Fill sections below")}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">${es ? "Resultado Renta Estimado" : "Projected Renta Result"}</div>
        <div class="kpi-val sensitive" style="color:${rentaDelta >= 0 ? "var(--emerald-bright)" : "#FCA5A5"};">${rentaDelta >= 0 ? "+" : ""}${eur(rentaDelta)}</div>
        <div class="kpi-sub" style="color:${rentaDelta >= 0 ? "var(--emerald-bright)" : "#FCA5A5"};">${rentaDelta >= 0 ? (es ? "A devolver por Hacienda" : "Tax refund") : (es ? "A ingresar a Hacienda" : "Tax due")}</div>
      </div>
    </div>

    ${bd && bd.warnings && bd.warnings.length ? bd.warnings.map((w) => `<div class="alert alert-warn">⚠️ ${esc(w)}</div>`).join("") : ""}
    ${state.user.is_beckham_regime ? `<div class="alert alert-warn">⚖️ <strong>Ley Beckham (24%):</strong> ${es ? "Con este régimen especial no aplican reducciones ni deducciones del régimen general LIRPF." : "Special 24% expat regime does not apply general LIRPF deductions."}</div>` : ""}

    ${bd && bd.brackets_breakdown && bd.brackets_breakdown.length ? `
    <details class="ded-section" open>
      <summary>📈 ${es ? `Tramos IRPF en ${esc(activeRegion)}: Tipo Medio (${pct(bd.effective_rate_pct)}) vs. Tipo Marginal (${pct(bd.marginal_rate_pct)})` : `IRPF Brackets in ${esc(activeRegion)}: Effective (${pct(bd.effective_rate_pct)}) vs. Marginal (${pct(bd.marginal_rate_pct)})`}</summary>
      <div class="ded-section-body">
        <div class="alert alert-ok" style="margin:0;">
          🧠 <strong>${es ? "Mito desmontado:" : "Myth buster:"}</strong> ${es ? `El IRPF es progresivo por tramos. Solo tributas al <strong>${pct(bd.marginal_rate_pct)}</strong> por el último euro de tu base: de tus próximos <strong>1.000 €</strong> de subida salarial te quedarás aprox. <strong class="sensitive">${eur(bd.next_1000_eur_net_gain)}</strong> netos (IRPF marginal).` : `IRPF is progressive per slice. You only pay <strong>${pct(bd.marginal_rate_pct)}</strong> on your top euros: out of a <strong>1,000 €</strong> raise, you keep ~<strong class="sensitive">${eur(bd.next_1000_eur_net_gain)}</strong> after marginal IRPF.`}
        </div>
        <div class="bracket-list">
          ${bd.brackets_breakdown.map((b) => {
            const rangeTxt = b.to_eur == null ? `> ${eur(b.from_eur)}` : `${eur(b.from_eur)} – ${eur(b.to_eur)}`;
            return `
              <div class="bracket-row ${b.is_current_marginal ? "current" : ""}">
                <div class="bracket-head">
                  <span><strong>${rangeTxt}</strong> ${b.is_current_marginal ? `<span class="badge-ok">← ${es ? "Tu tramo marginal" : "Current marginal"}</span>` : ""}</span>
                  <span><strong>${pct(b.combined_rate_pct)}</strong> <span style="color:var(--muted);font-size:0.74rem;">(${pct(b.state_rate_pct)} + ${pct(b.autonomic_rate_pct)})</span></span>
                </div>
                <div class="bracket-bar-track"><div class="bracket-bar-fill" style="width:${Math.min(100, Math.max(0, Number(b.fill_pct)))}%;"></div></div>
                <div style="display:flex;justify-content:space-between;font-size:0.75rem;color:var(--muted);">
                  <span>${es ? "Base en tramo:" : "Taxable in slice:"} <strong class="sensitive" style="color:var(--text);">${eur(b.amount_in_bracket)}</strong></span>
                  <span>${es ? "Cuota:" : "Tax:"} <strong class="sensitive" style="color:var(--text);">${eur(b.tax_in_bracket)}</strong></span>
                </div>
              </div>`;
          }).join("")}
        </div>
      </div>
    </details>` : ""}

    ${bd && bd.optimization_tips && bd.optimization_tips.length ? `
    <details class="ded-section" open>
      <summary>💡 ${es ? `Asistente de Optimización Pre-Cierre (${bd.optimization_tips.length} oportunidades detectadas)` : `Year-End Tax Optimizer (${bd.optimization_tips.length} opportunities)`}</summary>
      <div class="ded-section-body">
        <div class="opt-tips-grid">
          ${bd.optimization_tips.map((t) => `
            <div class="opt-tip-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:0.4rem;">
                <span class="badge-info">${esc(t.category)}</span>
                <span class="badge-ok">+${eur(t.estimated_savings_eur)} ${es ? "ahorro est." : "est. save"}</span>
              </div>
              <strong style="font-size:0.9rem;">${esc(t.title)}</strong>
              <p style="font-size:0.77rem;color:var(--muted);margin:0;line-height:1.4;">${esc(t.description)}</p>
            </div>
          `).join("")}
        </div>
      </div>
    </details>` : ""}

    <details class="ded-section" ${state.jointCompareResult ? "open" : ""}>
      <summary>👫 ${es ? "Comparador en 1 clic: Declaración Individual vs. Conjunta (Art. 84)" : "1-Click Comparator: Individual vs. Joint Filing (Art. 84)"}</summary>
      <div class="ded-section-body">
        <p style="font-size:0.82rem;color:var(--muted);margin:0;">${es ? "Introduce los ingresos brutos anuales de tu cónyuge para comprobar al instante si os conviene más presentar 2 declaraciones individuales o 1 conjunta (+3.400 € de reducción en base)." : "Enter your spouse's annual gross salary to see whether 2 individual returns or 1 joint return (+3,400 € base reduction) saves more IRPF."}</p>
        <form id="joint-compare-form" class="field-row" style="align-items:end;">
          <div class="field" style="margin-bottom:0;">
            <label for="jc-gross">${es ? "Bruto anual cónyuge (€)" : "Spouse annual gross (€)"}</label>
            <input id="jc-gross" type="number" min="0" step="0.01" required value="${esc(state.jointCompareInput.gross)}"/>
          </div>
          <div class="field" style="margin-bottom:0;">
            <label for="jc-ss">${es ? "SS anual cónyuge (€ · opcional)" : "Spouse annual SS (€ · optional)"}</label>
            <input id="jc-ss" type="number" min="0" step="0.01" placeholder="${es ? "Auto ~6,45%" : "Auto ~6.45%"}" value="${esc(state.jointCompareInput.ss)}"/>
          </div>
          <button class="btn btn-primary btn-sm" type="submit">⚖️ ${es ? "Comparar ahora" : "Compare now"}</button>
        </form>
        ${state.jointCompareResult ? `
          <div class="joint-verdict">
            <div style="font-size:0.95rem;font-weight:700;color:var(--emerald-bright);margin-bottom:0.55rem;">
              ✅ ${esc(es ? state.jointCompareResult.verdict_es : state.jointCompareResult.verdict_en)}
            </div>
            <div class="detail-grid" style="margin:0;">
              <div class="detail-item"><span>${es ? "Tu cuota individual" : "Your individual tax"}</span><strong class="sensitive">${eur(state.jointCompareResult.taxpayer_individual_irpf)}</strong></div>
              <div class="detail-item"><span>${es ? "Cuota cónyuge individual" : "Spouse individual tax"}</span><strong class="sensitive">${eur(state.jointCompareResult.spouse_individual_irpf)}</strong></div>
              <div class="detail-item"><span>${es ? "Total 2× Individuales" : "Total 2× Individual"}</span><strong class="sensitive">${eur(state.jointCompareResult.individual_total_irpf)}</strong></div>
              <div class="detail-item" style="border-color:var(--border-accent);"><span>${es ? "Total Declaración Conjunta" : "Total Joint Filing"}</span><strong class="sensitive">${eur(state.jointCompareResult.joint_total_irpf)}</strong></div>
            </div>
          </div>
        ` : ""}
      </div>
    </details>

    <form id="ded-form">
      <div class="panel" style="display:flex;justify-content:space-between;align-items:center;gap:0.75rem;flex-wrap:wrap;">
        <div>
          <h3 style="margin-bottom:0.2rem;">🧾 ${es ? "Calculadora Completa de Ayudas para la Renta (LIRPF + CCAA)" : "Complete Spanish Renta Reliefs & Deductions"}</h3>
          <p style="font-size:0.83rem;color:var(--muted);margin:0;">${es ? "Selecciona solo lo que aplique a tu caso. El motor aplica los topes legales, el límite de renta de tu CCAA y la cascada oficial de la AEAT." : "Fill only what applies to you. Legal caps, regional income limits, and the official AEAT cascade are computed automatically."}</p>
        </div>
        <div style="display:flex;gap:0.5rem;flex-wrap:wrap;align-items:center;">
          <button id="ded-reset-btn" type="button" class="btn btn-secondary btn-sm">🧹 ${es ? "Limpiar todo" : "Reset all"}</button>
          <button type="submit" class="btn btn-primary btn-sm">${state.isDemo ? (es ? "🧮 Simular en Demo" : "🧮 Preview in Demo") : (es ? "💾 Calcular y guardar" : "💾 Calculate & save")}</button>
        </div>
      </div>

      <details class="ded-section" open>
        <summary>👤 ${es ? "1. Situación personal, familiar y tributación (Arts. 57–60, 84 y 51.7)" : "1. Personal, Family & Joint Filing (Arts. 57–60, 84)"}</summary>
        <div class="ded-section-body">
          <div class="ded-grid">
            ${nField("ded-age", es ? "Edad del contribuyente" : "Taxpayer age", d.taxpayer_age, es ? "Necesaria para ayudas jóvenes de tu CCAA e incrementos ≥65 (+1.150 €) / ≥75 (+2.550 €)." : "Used for regional youth limits and ≥65/≥75 allowances.", { min: 16, max: 120, step: "1" })}
            ${nField("ded-u3", es ? "Hijos menores de 3 años" : "Children under 3 years old", d.children_under_3_count, es ? "Añade +2.800 € al mínimo familiar por cada hijo <3 años (Art. 58.2). Recuerda tener el total de hijos en Perfil 🛡️." : "Adds +2,800 € allowance per child <3 (Art. 58.2).", { min: 0, max: 10, step: "1" })}
            <div class="field" style="margin-bottom:0;">
              <label for="ded-joint">${es ? "Modalidad de declaración" : "Filing mode"}</label>
              <select id="ded-joint">
                <option value="individual" ${d.joint_filing_mode === "individual" ? "selected" : ""}>Individual (0 €)</option>
                <option value="biparental" ${d.joint_filing_mode === "biparental" ? "selected" : ""}>${es ? "Conjunta matrimonio (+3.400 € base)" : "Joint married (+3,400 €)"}</option>
                <option value="monoparental" ${d.joint_filing_mode === "monoparental" ? "selected" : ""}>${es ? "Conjunta monoparental (+2.150 € base)" : "Joint single-parent (+2,150 €)"}</option>
              </select>
              <span class="ded-hint">${es ? "Reducción Art. 84 LIRPF en base imponible." : "Art. 84 LIRPF base reduction."}</span>
            </div>
            ${nField("ded-spouse-pen", es ? "Plan pensiones del cónyuge (€)" : "Spouse pension plan (€)", d.spouse_pension_eur, es ? "Hasta 1.000 €/año si tu cónyuge gana < 8.000 € (Art. 51.7)." : "Up to 1,000 €/yr (Art. 51.7).")}
            ${nField("ded-asc65", es ? "Ascendientes ≥65 a cargo" : "Ascendants ≥65 at charge", d.ascendants_65_count, es ? "+1.150 € de mínimo por cada ascendiente que conviva ≥65 años." : "+1,150 € per ascendant ≥65.", { min: 0, max: 4, step: "1" })}
            ${nField("ded-asc75", es ? "Ascendientes ≥75 a cargo" : "Ascendants ≥75 at charge", d.ascendants_75_count, es ? "+2.550 € de mínimo por cada ascendiente ≥75 años." : "+2,550 € per ascendant ≥75.", { min: 0, max: 4, step: "1" })}
            <div class="field" style="margin-bottom:0;">
              <label for="ded-tdis">${es ? "Discapacidad del contribuyente" : "Taxpayer disability"}</label>
              <select id="ded-tdis">
                <option value="none" ${d.taxpayer_disability === "none" ? "selected" : ""}>${es ? "Sin discapacidad" : "None"}</option>
                <option value="33_64" ${d.taxpayer_disability === "33_64" ? "selected" : ""}>33% – 64% (+3.000 €)</option>
                <option value="65_plus" ${d.taxpayer_disability === "65_plus" ? "selected" : ""}>≥ 65% (+9.000 €)</option>
              </select>
            </div>
            ${nField("ded-ddis33", es ? "Familiares discapacidad 33–64%" : "Dependents disability 33–64%", d.dependents_disability_33_count, "+3.000 €/persona (Art. 60).", { min: 0, max: 10, step: "1" })}
            ${nField("ded-ddis65", es ? "Familiares discapacidad ≥65%" : "Dependents disability ≥65%", d.dependents_disability_65_count, "+9.000 €/persona (Art. 60).", { min: 0, max: 10, step: "1" })}
            ${nField("ded-ddis-as", es ? "Familiares con movilidad reducida/ayuda" : "Dependents assistance needs", d.dependents_disability_assistance_count, "+3.000 €/persona adicional.", { min: 0, max: 10, step: "1" })}
            ${nField("ded-comp-pen", es ? "Pensión compensatoria cónyuge (€)" : "Spousal compensatory alimony (€)", d.compensatory_pension_eur, es ? "Fijada por sentencia judicial (Art. 55)." : "Court-ordered (Art. 55).")}
            ${nField("ded-child-al", es ? "Anualidades alimentos a hijos (€)" : "Child alimony paid (€)", d.child_alimony_eur, es ? "Aplica escala separada +1.980 € mínimo (Arts. 64 y 75)." : "Separate scale (Arts. 64 & 75).")}
          </div>
          ${chkField("ded-tdis-as", es ? "Contribuyente con movilidad reducida o necesidad de 3.ª persona (+3.000 €)" : "Taxpayer reduced mobility / assistance (+3,000 €)", d.taxpayer_disability_assistance)}
        </div>
      </details>

      <details class="ded-section">
        <summary>💼 ${es ? "2. Gastos laborales deducibles (Art. 19 LIRPF)" : "2. Work-Related Deductible Expenses (Art. 19)"}</summary>
        <div class="ded-section-body">
          <div class="ded-grid">
            ${nField("ded-union", es ? "Cuotas sindicales (€/año)" : "Union dues (€/yr)", d.union_dues_eur, es ? "100% deducible sin límite (Art. 19.2.d)." : "100% deductible (Art. 19.2.d).")}
            ${nField("ded-college", es ? "Colegio profesional obligatorio (€)" : "Mandatory professional bar (€)", d.professional_college_eur, es ? "Deducible hasta 500 €/año si colegiación obligatoria." : "Capped at 500 €/yr.")}
            ${nField("ded-legal", es ? "Defensa jurídica laboral (€)" : "Labor legal defense (€)", d.legal_defense_eur, es ? "Litigios frente al empleador, hasta 300 €/año (Art. 19.2.e)." : "Capped at 300 €/yr.")}
            <div class="field" style="margin-bottom:0;">
              <label for="ded-adis">${es ? "Trabajador activo con discapacidad" : "Active worker with disability"}</label>
              <select id="ded-adis">
                <option value="none" ${d.active_worker_disability === "none" ? "selected" : ""}>${es ? "No aplica" : "None"}</option>
                <option value="33_64" ${d.active_worker_disability === "33_64" ? "selected" : ""}>33% – 64% (+3.500 € gasto trabajo)</option>
                <option value="65_plus" ${d.active_worker_disability === "65_plus" ? "selected" : ""}>≥ 65% (+7.750 € gasto trabajo)</option>
              </select>
            </div>
          </div>
          ${chkField("ded-geo", es ? "Movilidad geográfica (+2.000 € adicionales — Art. 19.2.f)" : "Geographic mobility (+2,000 € — Art. 19.2.f)", d.geographic_mobility, es ? "Si estabas inscrito como demandante de empleo y aceptaste un trabajo que exigió traslado de residencia a otro municipio." : "Unemployed registered jobseeker accepting employment requiring municipal relocation.")}
        </div>
      </details>

      <details class="ded-section">
        <summary>🏠 ${es ? "3. Vivienda y eficiencia energética (DT 18.ª, DT 15.ª y DA 50.ª)" : "3. Housing & Energy Efficiency (DT 18, DT 15, DA 50)"}</summary>
        <div class="ded-section-body">
          <div class="ded-grid">
            ${nField("ded-mort", es ? "Hipoteca habitual compra pre-2013 (€ pagado)" : "Pre-2013 mortgage paid (€)", d.mortgage_pre_2013_eur, es ? "15% sobre hasta 9.040 €/año (máx. 1.356 € de ahorro)." : "15% up to 9,040 €/yr (max 1,356 €).")}
            ${nField("ded-rent15", es ? "Alquiler contrato pre-2015 (€ pagado)" : "Pre-2015 lease rent paid (€)", d.rent_pre_2015_eur, es ? "10,05% estatal si BI < 24.107,20 € (con fórmula decreciente)." : "10.05% if BI < 24,107.20 €.")}
            ${nField("ded-ee20", es ? "Obras eficiencia energética ≥7% (€)" : "Energy efficiency works ≥7% (€)", d.energy_efficiency_20_eur, es ? "20% sobre hasta 5.000 € (máx. 1.000 €) con CEE." : "20% up to 5,000 €.")}
            ${nField("ded-ee40", es ? "Obras ahorro ≥30% o letra A/B (€)" : "Energy works ≥30% or A/B (€)", d.energy_efficiency_40_eur, es ? "40% sobre hasta 7.500 € (máx. 3.000 €)." : "40% up to 7,500 €.")}
            ${nField("ded-ee60", es ? "Rehabilitación energética edificio (€)" : "Building energy rehab (€)", d.energy_efficiency_60_eur, es ? "60% sobre hasta 5.000 €/año (máx. 3.000 €)." : "60% up to 5,000 €/yr.")}
          </div>
        </div>
      </details>

      <details class="ded-section">
        <summary>🌱 ${es ? "4. Vehículo eléctrico, donativos e inversión (Ley 49/2002 y DA 58.ª)" : "4. EV, Donations & Startups (Law 49/2002, DA 58)"}</summary>
        <div class="ded-section-body">
          <div class="ded-grid">
            ${nField("ded-ngo", es ? "Donativos a ONGs / Fundaciones (€)" : "NGO donations (€)", d.donations_ngo_eur, es ? "80% de los primeros 250 € + 40% del resto (45% si recurrente). Tope 10% base." : "80% first 250 € + 40%/45% rest.")}
            ${nField("ded-ev", es ? "Compra vehículo eléctrico enchufable (€)" : "Electric vehicle purchase (€)", d.ev_purchase_eur, es ? "15% sobre base máx. 20.000 € → hasta 3.000 € (DA 58.ª)." : "15% up to 20,000 € → max 3,000 €.")}
            ${nField("ded-chg", es ? "Instalación punto de recarga VE (€)" : "EV charger installation (€)", d.ev_charger_eur, es ? "15% sobre base máx. 4.000 € → hasta 600 € (DA 58.ª)." : "15% up to 4,000 € → max 600 €.")}
            ${nField("ded-startup", es ? "Inversión en Startups (Art. 68.1) (€)" : "Startup investment (€)", d.startup_investment_eur, es ? "50% sobre hasta 100.000 € en empresas de nueva creación." : "50% up to 100,000 €.")}
            ${nField("ded-pol", es ? "Cuotas a partidos políticos (€)" : "Political party dues (€)", d.political_party_dues_eur, es ? "20% sobre hasta 600 € → máx. 120 € (Art. 68.3.c)." : "20% up to 600 € → max 120 €.")}
          </div>
          <div style="display:flex;gap:1.2rem;flex-wrap:wrap;">
            ${chkField("ded-ngo-rec", es ? "Donativo recurrente ≥3 años misma ONG (45% en vez de 40%)" : "Recurring ≥3 yrs NGO donation (45%)", d.donations_ngo_recurrent)}
            ${chkField("ded-ceuta", es ? "Residente habitual en Ceuta o Melilla (bonificación 60% en cuota)" : "Ceuta/Melilla resident (60% tax credit)", d.ceuta_melilla_resident)}
          </div>
        </div>
      </details>

      <details class="ded-section">
        <summary>👶 ${es ? "5. Deducciones negativas / Cheques familiares (Arts. 81 y 81 bis)" : "5. Negative Tax Credits / Family Checks (Arts. 81 & 81 bis)"}</summary>
        <div class="ded-section-body">
          <div class="ded-grid">
            <div class="ded-rule-card">
              ${nField("ded-mat-ch", es ? "Hijos <3 años con Maternidad (1.200 €/año)" : "Maternity children <3 (1,200 €/yr)", d.maternity_children_count, es ? "Art. 81 LIRPF (100 €/mes por hijo)." : "Art. 81 LIRPF.", { min: 0, max: 10, step: "1" })}
              ${nField("ded-mat-dc", es ? "Gastos guardería autorizada (€/año)" : "Authorized daycare expenses (€)", d.maternity_daycare_eur, es ? "Incremento adicional hasta 1.000 €/año por hijo (no se anticipa)." : "Up to 1,000 €/child extra.")}
              ${chkField("ded-mat-adv", es ? "¿Ya cobras los 100 €/mes por anticipado?" : "Already receiving 100 €/mo advance?", d.maternity_already_received_advance)}
            </div>
            <div class="ded-rule-card">
              <div class="field" style="margin-bottom:0;">
                <label for="ded-lf-cat">${es ? "Título de Familia Numerosa" : "Large family category"}</label>
                <select id="ded-lf-cat">
                  <option value="none" ${d.large_family_category === "none" ? "selected" : ""}>${es ? "No aplica" : "None"}</option>
                  <option value="general" ${d.large_family_category === "general" ? "selected" : ""}>General (1.200 €/año)</option>
                  <option value="especial" ${d.large_family_category === "especial" ? "selected" : ""}>Especial (2.400 €/año)</option>
                </select>
              </div>
              ${nField("ded-lf-ext", es ? "Hijos que exceden del mínimo (600 €/hijo)" : "Extra children (+600 €/each)", d.large_family_extra_children, "", { min: 0, max: 15, step: "1" })}
              ${chkField("ded-lf-adv", es ? "¿Ya cobras el abono anticipado?" : "Already receiving advance?", d.large_family_already_received_advance)}
            </div>
            <div class="ded-rule-card">
              ${nField("ded-dc-cnt", es ? "Personas discapacidad a cargo (1.200 €/u)" : "Disabled dependents at charge (1,200 €)", d.disability_care_dependents_count, es ? "Descendientes, ascendientes o cónyuge con ≥33%." : "Art. 81 bis.", { min: 0, max: 10, step: "1" })}
              ${chkField("ded-dc-adv", es ? "¿Ya cobras el abono anticipado?" : "Already receiving advance?", d.disability_care_already_received_advance)}
            </div>
            <div class="ded-rule-card">
              ${chkField("ded-sp2", es ? "Familia monoparental con 2 hijos (1.200 €)" : "Single parent with 2 children (1,200 €)", d.single_parent_2_children, es ? "Sin derecho a percibir anualidades por alimentos." : "Art. 81 bis.1.d.")}
              ${chkField("ded-sp2-adv", es ? "¿Ya cobras el abono anticipado?" : "Already receiving advance?", d.single_parent_already_received_advance)}
            </div>
          </div>
        </div>
      </details>

      <details class="ded-section" open>
        <summary>🗺️ ${es ? `6. Deducciones autonómicas (${esc(activeRegion)})` : `6. Regional Deductions (${esc(activeRegion)})`}</summary>
        <div class="ded-section-body">
          ${state.isDemo ? `
            <div class="field-row" style="max-width:380px;">
              <div class="field" style="margin-bottom:0;">
                <label for="ded-demo-region">${es ? "Probar comunidad autónoma en Demo" : "Preview CCAA in Demo"}</label>
                <select id="ded-demo-region" class="year-select" style="margin-top:0;">${REGIONS.map((r) => `<option value="${r}" ${r === activeRegion ? "selected" : ""}>${r}</option>`).join("")}</select>
              </div>
            </div>` : ""}
          ${cat.is_foral ? `<div class="alert alert-warn">ℹ️ ${es ? "Navarra y País Vasco tienen Hacienda Foral propia; las deducciones comunes aquí son orientativas." : "Foral regions apply their own regional tax code; figures shown are indicative."}</div>` : ""}
          ${regStatusList.length ? `
            <div class="ded-grid">
              ${regStatusList.map((r) => `
                <div class="ded-rule-card ${r.eligible ? "" : "ineligible"}">
                  <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;">
                    <span class="badge-info">${esc(r.category)}</span>
                    <span class="${r.eligible ? "badge-ok" : "badge-warn"}">${r.eligible ? (es ? "✅ Elegible" : "✅ Eligible") : (es ? "⚠️ Límite superado" : "⚠️ Over limit")}</span>
                  </div>
                  <strong style="font-size:0.9rem;">${esc(r.title)}</strong>
                  <p style="font-size:0.76rem;color:var(--muted);margin:0;line-height:1.4;">${esc(r.description)}</p>
                  <div class="field" style="margin-bottom:0;">
                    <label for="reg-${esc(r.id)}">${esc(r.unit_label)}</label>
                    <input id="reg-${esc(r.id)}" data-reg-rule="${esc(r.id)}" type="number" min="0" step="${r.input_type === "count_fixed" ? "1" : "0.01"}" value="${esc(r.entered_value || "0.00")}"/>
                  </div>
                  <div style="display:flex;justify-content:space-between;font-size:0.75rem;color:var(--muted);">
                    <span>${esc(r.legal_ref)}</span>
                    ${num(r.computed_deduction) > 0 ? `<strong style="color:var(--emerald-bright);">−${eur(r.computed_deduction)}</strong>` : ""}
                  </div>
                  ${!r.eligible && r.ineligible_reason ? `<span class="ded-hint" style="color:#FCD34D;">${esc(r.ineligible_reason)}</span>` : ""}
                </div>
              `).join("")}
            </div>` : `<p style="color:var(--muted);font-size:0.86rem;">${es ? "No hay reglas autonómicas específicas precargadas para esta región; puedes usar el campo de otras deducciones." : "No preset regional rules for this selection; use the custom regional deduction field below."}</p>`}
          <div style="max-width:340px;">
            ${nField("ded-other-auto", es ? "Otras deducciones autonómicas directas (€)" : "Other direct regional deductions (€)", d.other_autonomic_deduction_eur, es ? "Si aplicas una deducción autonómica específica adicional no listada arriba." : "Any extra regional quota deduction.")}
          </div>
        </div>
      </details>

      <details class="ded-section" ${num(d.savings_interest_dividends_eur) + num(d.savings_capital_gains_eur) + num(d.savings_capital_losses_eur) + num(d.savings_withholdings_eur) > 0 ? "open" : ""}>
        <summary>💹 ${es ? "7. Base del Ahorro: Intereses, Dividendos, Acciones y Fondos (19%–30%)" : "7. Savings Income Base: Interest, Dividends, Stocks & Funds (19%–30%)"}</summary>
        <div class="ded-section-body">
          <div class="ded-grid">
            ${nField("ded-sav-int", es ? "Intereses y dividendos brutos (€)" : "Gross interest & dividends (€)", d.savings_interest_dividends_eur, es ? "Cuentas remuneradas, depósitos, letras y dividendos (Art. 25)." : "Savings accounts, bonds & dividends.")}
            ${nField("ded-sav-gain", es ? "Ganancias patrimoniales (€)" : "Capital gains (€)", d.savings_capital_gains_eur, es ? "Plusvalías por venta de acciones, ETFs, fondos o cripto." : "Realized gains from stocks, funds, crypto.")}
            ${nField("ded-sav-loss", es ? "Pérdidas patrimoniales compensables (€)" : "Capital losses (€)", d.savings_capital_losses_eur, es ? "Compensan ganancias y hasta el 25% de rendimientos mobiliarios (Art. 49)." : "Offset gains and up to 25% of yields.")}
            ${nField("ded-sav-ret", es ? "Retenciones ya practicadas sobre ahorro (€)" : "Savings withholdings already paid (€)", d.savings_withholdings_eur, es ? "Normalmente el 19% retenido por tu banco o bróker español." : "Usually 19% withheld by Spanish banks/brokers.")}
          </div>
          <p class="ded-hint" style="margin:0;">${es ? "Escala oficial Base del Ahorro: 19% hasta 6.000 € · 21% hasta 50.000 € · 23% hasta 200.000 € · 27% hasta 300.000 € · 30% exceso." : "Official Savings Scale: 19% up to €6k · 21% up to €50k · 23% up to €200k · 27% up to €300k · 30% excess."}</p>
        </div>
      </details>
    </form>

    ${bd ? `
    <details class="ded-section">
      <summary>🧮 ${es ? "Desglose completo paso a paso (Cascada Oficial AEAT)" : "Step-by-Step AEAT Tax Waterfall Breakdown"}</summary>
      <div class="ded-section-body">
        <div class="grid-2" style="margin-bottom:0;">
          <div class="panel" style="margin-bottom:0;">
            <h4 style="margin-bottom:0.65rem;">${es ? "Liquidación IRPF" : "IRPF Settlement"}</h4>
            <div class="ded-cascade-row"><span>${es ? "Bruto anual sujeto a IRPF" : "Taxable annual gross"}</span><strong class="sensitive">${eur(bd.taxable_gross)}</strong></div>
            <div class="ded-cascade-row"><span>(−) ${es ? "Seguridad Social" : "Social Security"}</span><strong class="sensitive">−${eur(bd.annual_ss)}</strong></div>
            <div class="ded-cascade-row"><span>(−) ${es ? "Gastos deducibles trabajo (Art. 19)" : "Work expenses (Art. 19)"}</span><strong class="sensitive">−${eur(bd.work_expenses_total)}</strong></div>
            <div class="ded-cascade-row"><span>(−) ${es ? "Reducción rendimientos trabajo (Art. 20)" : "Art. 20 reduction"}</span><strong class="sensitive">−${eur(bd.art20_reduction)}</strong></div>
            <div class="ded-cascade-row highlight"><span>= ${es ? "Base Imponible General" : "General Taxable Income"}</span><strong class="sensitive">${eur(bd.general_taxable_income)}</strong></div>
            <div class="ded-cascade-row"><span>(−) ${es ? "Reducciones base (pensiones, conjunta…)" : "Base reductions"}</span><strong class="sensitive">−${eur(bd.base_reductions_total)}</strong></div>
            <div class="ded-cascade-row highlight"><span>= ${es ? "Base Liquidable General" : "Liquidable Base"}</span><strong class="sensitive">${eur(bd.liquidable_base)}</strong></div>
            <div class="ded-cascade-row"><span>${es ? "Mínimo Personal y Familiar" : "Personal & Family Minimum"}</span><strong class="sensitive">${eur(bd.personal_family_minimum)}</strong></div>
            <div class="ded-cascade-row"><span>${es ? "Cuota Íntegra (Estatal + Autonómica)" : "Gross Quota (State + Regional)"}</span><strong class="sensitive">${eur(num(bd.state_gross_quota) + num(bd.autonomic_gross_quota))}</strong></div>
            <div class="ded-cascade-row"><span>(−) ${es ? "Deducciones en cuota + Ceuta/Melilla" : "Quota deductions"}</span><strong class="sensitive" style="color:var(--emerald-bright);">−${eur(num(bd.state_quota_deductions) + num(bd.autonomic_quota_deductions) + num(bd.ceuta_melilla_bonus))}</strong></div>
            <div class="ded-cascade-row"><span>(−) ${es ? "Deducciones negativas (Arts. 81/81 bis)" : "Negative tax credits"}</span><strong class="sensitive" style="color:var(--emerald-bright);">−${eur(bd.negative_deductions_total)}</strong></div>
            ${num(bd.savings_taxable_base) > 0 || num(bd.savings_withholdings_applied) > 0 ? `
              <div class="ded-cascade-row"><span>(+) ${es ? "Cuota Base del Ahorro (19%–30%)" : "Savings Base Tax (19%–30%)"}</span><strong class="sensitive">+${eur(bd.savings_base_tax)}</strong></div>
              <div class="ded-cascade-row"><span>(−) ${es ? "Retenciones ahorro aplicadas" : "Savings withholdings applied"}</span><strong class="sensitive" style="color:var(--emerald-bright);">−${eur(bd.savings_withholdings_applied)}</strong></div>
            ` : ""}
            <div class="ded-cascade-row highlight"><span>= ${es ? "Cuota IRPF Final Estimada" : "Final IRPF Liability"}</span><strong class="sensitive">${eur(bd.final_irpf_liability)}</strong></div>
          </div>

          <div class="panel" style="margin-bottom:0;">
            <h4 style="margin-bottom:0.65rem;">${es ? "Ayudas y deducciones aplicadas" : "Applied Reliefs & Deductions"}</h4>
            ${bd.applied_items && bd.applied_items.length ? `
              <div class="table-wrap"><table><thead><tr><th>${es ? "Concepto" : "Item"}</th><th>${es ? "Ref." : "Ref."}</th><th>${es ? "Importe" : "Amount"}</th></tr></thead><tbody>
                ${bd.applied_items.map((it) => `<tr><td><strong>${esc(it.label)}</strong><br/><span style="font-size:0.72rem;color:var(--muted);">${esc(it.level)}</span></td><td style="font-size:0.75rem;color:var(--muted);">${esc(it.legal_ref)}</td><td class="sensitive" style="font-weight:700;color:var(--emerald-bright);">${eur(it.deducted_base_or_quota)}</td></tr>`).join("")}
              </tbody></table></div>
            ` : `<p style="color:var(--muted);font-size:0.86rem;">${es ? "Aún no has activado ayudas adicionales sobre el cálculo base LIRPF." : "No extra reliefs active beyond baseline LIRPF yet."}</p>`}
          </div>
        </div>
        <p style="font-size:0.76rem;color:var(--muted);margin:0.4rem 0 0;">⚖️ ${es ? "Estimación orientativa basada en LIRPF y normativa autonómica general vigente. Verifica siempre los requisitos específicos de tu caso y certificados en Renta Web (AEAT)." : "Indicative LIRPF estimate. Always verify final eligibility and official certificates in Renta Web (AEAT)."}</p>
      </div>
    </details>` : ""}`;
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
              <div class="dropzone-sub" id="pdf-file-names">${es ? "🔒 Solo PDFs digitales: se procesan en memoria y se descartan al instante (nunca imágenes). Si un formato falla localmente, usamos IA solo sobre texto anonimizado." : "🔒 Digital PDFs only: parsed in memory & discarded immediately (no images). Unknown layouts use AI only on anonymized text."}</div>
            </div>
            <div style="display:flex;gap:0.55rem;flex-wrap:wrap;margin-top:0.75rem;">
              <button class="btn btn-primary btn-sm" type="submit">📤 ${es ? "Procesar lote PDF" : "Process PDF batch"}</button>
              ${state.providers.google_drive_enabled ? `<button type="button" id="drive-picker-btn" class="btn btn-google btn-sm">${GOOGLE_G_SVG} ${es ? "Importar desde Google Drive" : "Import from Google Drive"}</button>` : ""}
              <button type="button" id="pay-sample-btn" class="btn btn-secondary btn-sm">🧪 ${es ? "Nómina PDF de prueba" : "Sample PDF"}</button>
            </div>
          </form>
          ${state.bulkUploadReport.length ? `<div style="margin-top:0.75rem;">
            ${state.bulkUploadReport.length > 1 ? `<div style="display:flex;justify-content:flex-end;margin-bottom:0.35rem;"><button type="button" id="clear-upload-report" class="btn btn-xs">${es ? "Limpiar avisos" : "Clear notices"}</button></div>` : ""}
            ${state.bulkUploadReport.map((r, idx) => {
            const cls = r.status === "saved" ? "alert-ok" : r.status === "needs_review" ? "alert-warn" : "alert-err";
            const msgTxt = r.status === "saved" ? (es ? "Guardada automáticamente" : "Saved automatically") : esc(r.detail);
            const btnHtml = r.status === "needs_review"
              ? `<button type="button" class="btn btn-primary btn-xs" data-review-draft="${idx}">✏️ ${es ? "Revisar y guardar" : "Review & save"}</button>`
              : r.status !== "saved"
                ? `<button type="button" class="btn btn-secondary btn-xs" data-focus-manual="1">✍️ ${es ? "Rellenar manual" : "Fill manually"}</button>`
                : "";
            return `<div class="alert ${cls}" style="margin:0.35rem 0;padding:0.55rem 0.75rem;display:flex;justify-content:space-between;align-items:flex-start;gap:0.6rem;">
              <div style="flex:1;min-width:0;display:grid;gap:0.45rem;">
                <span><strong>${esc(r.file)}</strong>: ${msgTxt}</span>
                ${btnHtml ? `<div>${btnHtml}</div>` : ""}
              </div>
              <button type="button" class="btn btn-xs" data-dismiss-upload="${idx}" aria-label="${es ? "Cerrar aviso" : "Dismiss notice"}" title="${es ? "Cerrar aviso" : "Dismiss"}">✕</button>
            </div>`;
          }).join("")}</div>` : ""}
        </div>

        <div class="panel" style="margin-bottom:0;" id="manual-pay-panel">
          <h3>${ed ? `✏️ ${es ? "Editar Nómina" : "Edit Payslip"}` : `✍️ ${es ? "Registro Manual de Nómina" : "Manual Payslip Entry"}`}</h3>
          ${state.reviewingDraft ? `<div class="alert alert-warn" style="margin-bottom:0.75rem;">🤖 <strong>${es ? "Revisión antes de guardar:" : "Review before saving:"}</strong> ${esc(state.reviewingDraft.file)} — ${es ? "verifica los importes extraídos y pulsa Guardar." : "verify extracted amounts and click Save."}</div>` : ""}
          ${ed ? `<div class="alert alert-warn" style="margin-bottom:0.75rem;">✏️ ${es ? "Editando nómina" : "Editing payslip"} · <a href="#" id="pay-cancel-edit" style="color:var(--emerald-bright);">${es ? "Cancelar" : "Cancel"}</a></div>` : ""}
          <form id="manual-pay-form">
            <div class="field-row">
              <div class="field"><label>${es ? "Empresa" : "Company"}</label><input id="p-comp" required value="${ed ? esc(ed.company_name) : ""}" placeholder="${es ? "Mi Empresa S.L." : "My Company Ltd."}"/></div>
              <div class="field"><label>CIF</label><input id="p-cif" value="${ed ? esc(ed.company_cif || "") : ""}" placeholder="B00000000"/></div>
              <div class="field"><label>${es ? "Año" : "Year"}</label><input id="p-year" type="number" required value="${ed ? ed.year : state.year}"/></div>
              <div class="field"><label>${es ? "Mes" : "Month"}</label><input id="p-month" type="number" min="1" max="12" required value="${ed ? ed.month : new Date().getMonth() + 1}"/></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Bruto (€)" : "Gross (€)"}</label><input id="p-gross" type="number" step="0.01" min="0" required value="${ed ? ed.gross_salary : ""}"/></div>
              <div class="field"><label>${es ? "Seg. Social (€)" : "Social Sec. (€)"}</label><input id="p-ss" type="number" step="0.01" min="0" required value="${ed ? ed.ss_contribution : ""}"/></div>
              <div class="field"><label>IRPF (€)</label><input id="p-irpf" type="number" step="0.01" min="0" required value="${ed ? ed.irpf_amount : ""}"/></div>
              <div class="field"><label>% IRPF</label><input id="p-rate" type="number" step="0.01" min="0" max="60" required value="${ed ? ed.irpf_rate : ""}"/></div>
            </div>
            <div class="field-row">
              <div class="field"><label>${es ? "Neto (€)" : "Net (€)"}</label><input id="p-net" type="number" step="0.01" min="0" required value="${ed ? ed.net_salary : ""}"/></div>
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
  const isAdmin = !state.isDemo && u.role === "admin";
  return `
    <div class="sec-grid">
      <div class="panel" style="margin-bottom:0;">
        <div class="panel-header">
          <div>
            <h3 class="panel-title">👤 ${es ? "Perfil y Preferencias" : "Profile & Preferences"}</h3>
            <p class="panel-sub"><span class="sensitive">${esc(u.email)}</span> · NIF <strong class="sensitive" style="color:var(--text);">${esc(u.nif)}</strong> · 2FA: <strong>${u.totp_enabled ? (es ? "✅ Activo" : "✅ Enabled") : (es ? "⏳ Inactivo" : "⏳ Off")}</strong></p>
          </div>
          <span class="badge-green">${isAdmin ? "ADMIN · RLS" : "RLS · AES-256"}</span>
        </div>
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
            <div style="display:flex;gap:0.55rem;flex-wrap:wrap;margin-top:0.25rem;">
              <button class="btn btn-primary btn-sm" type="submit">💾 ${es ? "Actualizar perfil" : "Save profile"}</button>
              <button id="replay-tour-btn" type="button" class="btn btn-sm">🧭 ${es ? "Ver visita guiada" : "Replay tour"}</button>
            </div>
          </form>
        ` : ""}
      </div>

      ${!state.isDemo ? `
      <div class="panel" style="margin-bottom:0;">
        <div class="panel-header">
          <div>
            <h3 class="panel-title">🔑 ${es ? "Cambiar Contraseña" : "Change Password"}</h3>
            <p class="panel-sub">${es ? "Cifrado seguro con Argon2 / bcrypt y rotación automática de sesión." : "Secure password hashing with automatic session rotation."}</p>
          </div>
        </div>
        <form id="pwd-form">
          <div class="field"><label>${es ? "Contraseña actual" : "Current password"}</label><input id="pw-cur" type="password" placeholder="${es ? "Tu contraseña actual" : "Current password"}" required/></div>
          <div class="field"><label>${es ? "Nueva contraseña (mín. 8 caracteres)" : "New password (min 8 chars)"}</label><input id="pw-new" type="password" minlength="8" required/></div>
          <div class="field"><label>${es ? "Confirmar nueva contraseña" : "Confirm new password"}</label><input id="pw-conf" type="password" minlength="8" required/></div>
          <button class="btn btn-sm" type="submit">🔐 ${es ? "Actualizar contraseña" : "Update password"}</button>
        </form>
      </div>` : ""}
    </div>

    ${!state.isDemo ? `
    <div class="panel">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">🛡️ ${es ? "Sesiones Activas, 2FA y Privacidad Zero-PII" : "Active Sessions, 2FA & Zero-PII Privacy"}</h3>
          <p class="panel-sub">${es ? "Aislamiento por fila en PostgreSQL (RLS), cookies HttpOnly SameSite=Lax y lectura de nóminas 100 % en RAM." : "PostgreSQL Row-Level Security (RLS), HttpOnly SameSite=Lax cookies and 100% in-RAM PDF parsing."}</p>
        </div>
      </div>
      <div style="display:flex;gap:0.6rem;flex-wrap:wrap;margin-bottom:0.85rem;">
        <button id="sec-logout-btn" type="button" class="btn btn-sm">🚪 ${es ? "Cerrar sesión actual" : "Sign out current session"}</button>
        <button id="logout-all-btn" type="button" class="btn btn-sm">🔒 ${es ? "Cerrar todas las sesiones activas" : "Sign out all sessions"}</button>
        ${!u.totp_enabled
          ? `<button id="setup-2fa-btn" type="button" class="btn btn-primary btn-sm">🔐 ${es ? "Configurar 2FA (TOTP)" : "Set up 2FA (TOTP)"}</button>`
          : `<form id="dis-2fa-form" style="display:flex;gap:0.5rem;flex-wrap:wrap;"><input id="dis-2fa-code" placeholder="${es ? "Código 2FA para desactivar" : "2FA code to disable"}" style="min-height:36px;padding:0 0.7rem;border-radius:10px;border:1px solid var(--border);background:rgba(15,23,42,0.9);color:var(--text);" required/><button class="btn btn-danger btn-sm" type="submit">🔓 ${es ? "Desactivar 2FA" : "Disable 2FA"}</button></form>`}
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
      <div class="panel-header">
        <h3 class="panel-title">⚖️ ${es ? "Tus Derechos RGPD (Portabilidad y Derecho al Olvido)" : "Your GDPR Rights (Portability & Right to Erasure)"}</h3>
      </div>
      <div class="gdpr-row">
        <div>
          <h4>📦 ${es ? "Portabilidad de Datos (Art. 20 RGPD)" : "Data Portability (GDPR Art. 20)"}</h4>
          <p>${es ? "Descarga una copia estructurada en JSON de todos tus datos personales, nóminas, guardias, intervenciones y aportaciones a planes de pensiones." : "Download a structured JSON copy of your personal data, payslips, on-call shifts and pension contributions."}</p>
        </div>
        <a class="btn btn-sm" href="/api/v1/fiscal/export.json">📦 ${es ? "Exportar JSON (Art. 20 RGPD)" : "Export JSON (GDPR Art. 20)"}</a>
      </div>
      <div class="gdpr-row">
        <div>
          <h4 style="color:#FCA5A5;">⚠️ ${es ? "Derecho al Olvido (Art. 17 RGPD)" : "Right to Erasure (GDPR Art. 17)"}</h4>
          <p>${es ? "Elimina permanentemente tu cuenta, sesiones, nóminas, guardias y pensiones de nuestra base de datos. Esta acción no se puede deshacer." : "Permanently deletes your account, sessions, payslips, shifts and pensions. This action cannot be undone."}</p>
        </div>
        <button id="open-del-account" class="btn btn-danger btn-sm">🗑️ ${es ? "Eliminar cuenta y todos mis datos" : "Delete account and all my data"}</button>
      </div>
      <div class="gdpr-row">
        <div>
          <h4>💼 ${es ? "Tracker FinTech Suite" : "Tracker FinTech Suite"}</h4>
          <p>${es ? "Simula hipotecas, gastos de compra en las 19 CCAA, amortización anticipada y alquiler con nuestra app hermana HomeTracker." : "Simulate Spanish mortgages, regional buying costs, early repayment and rentals with our sibling app HomeTracker."}</p>
        </div>
        <a class="btn btn-sm" href="${es ? "https://hometracker.es" : "https://hometracker.es/en/"}" target="_blank" rel="noopener noreferrer">HomeTracker ↗</a>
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

  // 1-Step Onboarding Modal for new Google OAuth users missing a Spanish NIF
  if (!state.isDemo && state.user && state.user.nif && state.user.nif.startsWith("TMP")) {
    html += `
    <div class="modal-backdrop">
      <div class="modal-card">
        <h3>✨ ${es ? "Completa tu perfil fiscal (1 paso)" : "Complete your tax profile (1 step)"}</h3>
        <p style="font-size:0.86rem;color:var(--muted);margin:0.5rem 0 0.9rem;">${es ? "Has entrado con Google. Necesitamos tu NIF/NIE (validado con Módulo 23 y cifrado en reposo) y tu Comunidad Autónoma para verificar tus nóminas y calcular tu IRPF real." : "You signed in with Google. We need your Spanish NIF/NIE (encrypted at rest) and Autonomous Region to verify your payslips and compute exact IRPF."}</p>
        <form id="onboard-nif-form">
          <div class="field"><label>NIF / NIE</label><input id="ob-nif" required placeholder="12345678Z"/><div id="ob-nif-hint" class="nif-hint"></div></div>
          <div class="field"><label>${es ? "Comunidad Autónoma" : "Autonomous Region"}</label><select id="ob-region">${REGIONS.map((r) => `<option ${r === "Madrid" ? "selected" : ""}>${r}</option>`).join("")}</select></div>
          <button class="btn btn-primary" type="submit">✅ ${es ? "Guardar y entrar" : "Save & continue"}</button>
        </form>
      </div>
    </div>`;
    return html;
  }

  // Interactive 5-step Onboarding Tour Modal
  if (state.tourStep !== null) {
    const steps = es ? [
      ["👋 Bienvenido a FiscalTracker", "Tu centro de control salarial y fiscal en España. Recuerda que arriba a la derecha tienes el botón <strong>👁️ Modo Privacidad</strong> (o la tecla <code>P</code>) para difuminar importes y NIF al instante."],
      ["📄 Nóminas PDF y Paga Extra", "En <strong>Nóminas</strong> puedes arrastrar un año entero de PDFs (o importar desde Google Drive). Se procesan en memoria y se descartan al instante. Además puedes activar el interruptor <strong>★ Paga Extra</strong> sin distorsionar tu proyección anual."],
      ["📊 Dashboard, Semáforo y Simulador", "En <strong>Dashboard</strong> verás tus gráficos mensuales, Semáforo IRPF, ajuste del Modelo 145, comparador de nuevas ofertas salariales y exportación directa a <strong>PDF Modelo 100</strong> y <strong>Excel</strong>."],
      ["⏱️ Guardias y 🏦 Plan de Pensiones", "Audita tus guardias (por hora o por día, festivos españoles y `.ics`) con desglose día a día y borrador RRHH, y calcula el ahorro real de IRPF de tus aportaciones a planes de pensiones (con importación CSV)."],
      ["🛡️ Seguridad de Grado Bancario", "En <strong>Seguridad</strong> puedes activar 2FA (Microsoft/Google Authenticator), editar tu perfil fiscal, exportar todos tus datos en JSON (Art. 20 RGPD) o eliminar tu cuenta permanentemente (Art. 17)."],
    ] : [
      ["👋 Welcome to FiscalTracker", "Your Spanish payroll & IRPF command center. Click <strong>👁️ Privacy Mode</strong> (top-right, or press <code>P</code>) anytime to blur amounts and tax IDs instantly."],
      ["📄 PDF Payslips & Extra Pay", "In <strong>Payslips</strong>, drag & drop an entire year of PDFs (or pick from Google Drive). Files are parsed in memory and discarded immediately. Toggle <strong>★ Extra Pay</strong> per payslip without distorting annual projections."],
      ["📊 Dashboard, Traffic Light & Simulator", "Track monthly breakdowns, IRPF retention status, Modelo 145 tips, job offer comparisons, and one-click <strong>AEAT PDF</strong> and <strong>Excel</strong> exports."],
      ["⏱️ On-Call & 🏦 Pension Plan", "Audit standby/overtime shifts (hourly or daily, Spanish holidays & `.ics`) with day-by-day tables, and calculate real IRPF savings from pension contributions (with CSV import)."],
      ["🛡️ Bank-Grade Security & GDPR", "Enable 2FA TOTP, edit your tax profile, export all data as JSON (GDPR Art. 20), or erase your account permanently (Art. 17) under <strong>Security</strong>."],
    ];
    const idx = Math.max(0, Math.min(steps.length - 1, state.tourStep));
    const [title, desc] = steps[idx];
    html += `
    <div class="modal-backdrop" id="tour-modal-bg">
      <div class="modal-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem;">
          <h3>${title}</h3>
          <span class="badge-muted">${idx + 1} / ${steps.length}</span>
        </div>
        <div class="tour-dots">${steps.map((_, i) => `<div class="tour-dot ${i <= idx ? "active" : ""}"></div>`).join("")}</div>
        <p style="font-size:0.9rem;color:#CBD5E1;margin:0.85rem 0 1.25rem;line-height:1.6;">${desc}</p>
        <div style="display:flex;justify-content:space-between;align-items:center;gap:0.6rem;flex-wrap:wrap;">
          <button id="tour-skip" class="btn btn-secondary btn-sm">${es ? "Saltar" : "Skip"}</button>
          <div style="display:flex;gap:0.5rem;">
            ${idx > 0 ? `<button id="tour-prev" class="btn btn-secondary btn-sm">← ${es ? "Atrás" : "Back"}</button>` : ""}
            <button id="tour-next" class="btn btn-primary btn-sm">${idx === steps.length - 1 ? (es ? "¡Empezar!" : "Get started!") : (es ? "Siguiente →" : "Next →")}</button>
          </div>
        </div>
      </div>
    </div>`;
  }

  // Payroll Quick-View Modal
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

  // Account Deletion Confirmation Modal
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

  // Reusable dark FinTech Confirmation Modal (replaces native confirm())
  if (state.confirmModal) {
    html += `
    <div class="modal-backdrop" id="confirm-modal-bg">
      <div class="modal-card" style="max-width:440px;">
        <h3>${esc(state.confirmModal.title)}</h3>
        <p style="font-size:0.88rem;color:var(--muted);margin:0.65rem 0 1.15rem;">${esc(state.confirmModal.body)}</p>
        <div style="display:flex;gap:0.6rem;justify-content:flex-end;">
          <button type="button" class="btn btn-secondary btn-sm" id="confirm-no">${es ? "Cancelar" : "Cancel"}</button>
          <button type="button" class="btn btn-danger btn-sm" id="confirm-yes">${es ? "Confirmar" : "Confirm"}</button>
        </div>
      </div>
    </div>`;
  }

  return html;
}

function renderGuideView(es) {
  const items = es ? [
    ["¿Qué diferencia hay entre Tipo Efectivo y Tipo Marginal de IRPF?", "El IRPF en España es progresivo por tramos: el tipo marginal solo se aplica a los últimos euros que ganas, mientras que el tipo efectivo es el porcentaje medio real sobre todo tu salario bruto anual. Una subida de sueldo nunca hace que ganes menos neto."],
    ["¿Cómo funciona la regla de los 2 pagadores (Art. 96 LIRPF)?", "Con un solo pagador no estás obligado a presentar la Renta por debajo de 22.000 €/año. Si tienes 2 o más pagadores y del segundo (y siguientes) cobras más de 1.500 €, el límite baja a 15.876 €. Además, cada empresa retiene como si fuera tu único sueldo, lo que suele generar saldo a pagar si no ajustas el Modelo 145."],
    ["¿Qué es el MEI y la base máxima de Seguridad Social?", "El Mecanismo de Equidad Intergeneracional (MEI) es una cotización adicional en nómina (0,13 % trabajador en 2025, 0,15 % en 2026 y 0,17 % en 2027). Además, si tu bruto mensual supera la base máxima legal (5.101,20 €/mes en 2026), tu cotización obrera queda topada."],
    ["¿Cómo funciona el Modo Privacidad Zero-PII y la lectura con IA?", "Tus PDFs de nómina se procesan 100 % en memoria RAM y se descartan al instante (nunca se guardan en disco). Si una nómina usa un formato desconocido o pulsas «Explicar mi Renta con IA», FiscalTracker elimina antes tu nombre, NIF, IBAN, empresa y dirección y solo envía cifras anonimizadas."],
    ["¿Cómo conecto mis datos con HomeTracker?", "FiscalTracker y HomeTracker forman parte de la Tracker FinTech Suite. En tu Centro de Control verás automáticamente tu cuota hipotecaria máxima recomendada (regla del 30 %–35 % del Banco de España) sobre tu neto real para simular compra, ITP/AJD y amortización en HomeTracker."],
  ] : [
    ["Effective vs. Marginal IRPF Rate", "Spanish IRPF is progressive by brackets: your marginal rate only applies to the top slice of income, while your effective rate is the average tax paid across your entire annual gross salary."],
    ["Two-Payer Rule (Art. 96 LIRPF)", "With a single employer, the filing threshold is €22,000/year. With 2+ employers where secondary employers pay > €1,500, the threshold drops to €15,876 and each employer withholds independently."],
    ["Social Security Ceiling & MEI", "The Intergenerational Equity Mechanism (MEI) adds 0.15% worker contribution in 2026 (0.17% in 2027). Monthly contributions are capped at the statutory ceiling (€5,101.20/month in 2026)."],
    ["Zero-PII Privacy & AI Parsing", "Payroll PDFs are parsed strictly in RAM and immediately discarded. Before any AI fallback or Renta explanation, names, NIFs, IBANs and company identifiers are stripped locally."],
    ["Tracker FinTech Suite (HomeTracker)", "Your Dashboard computes your real 30%–35% mortgage affordability ceiling directly from your verified net salary so you can simulate mortgages and regional buying taxes in HomeTracker."],
  ];
  return `
    <div class="panel">
      <div class="panel-header">
        <div>
          <h3 class="panel-title">📚 ${es ? "Guía Fiscal y Ayuda Rápida" : "Tax Guide & Quick Help"}</h3>
          <p class="panel-sub">${es ? "Conceptos clave de nóminas, IRPF, Seguridad Social y privacidad Zero-PII en España." : "Key concepts for Spanish payslips, IRPF, Social Security and Zero-PII privacy."}</p>
        </div>
        <button id="guide-tour-btn" type="button" class="btn btn-primary btn-sm">🧭 ${es ? "Iniciar visita guiada (5 pasos)" : "Start 5-step guided tour"}</button>
      </div>
      <div class="guide-list">
        ${items.map(([q, a], idx) => `<details class="guide-item" ${idx === 0 ? "open" : ""}><summary>${esc(q)}</summary><p>${esc(a)}</p></details>`).join("")}
      </div>
    </div>`;
}

function renderApp() {
  const es = state.lang === "es";
  const isAdmin = !state.isDemo && state.user.role === "admin";
  const navs = [
    ["dashboard", "📊", es ? "Centro de Control + IA" : "Command Center + AI", es ? "Dashboard" : "Dashboard"],
    ["payrolls", "📄", es ? "Nóminas PDF" : "PDF Payslips", es ? "Nóminas" : "Payslips"],
    ["deductions", "🧾", es ? "Renta y Ayudas" : "Renta & Aids", es ? "Renta" : "Renta"],
    ["oncall", "⏱️", es ? "Guardias y Horas Extra" : "On-Call & Overtime", es ? "Guardias" : "On-Call"],
    ["pensions", "🏦", es ? "Plan de Pensiones" : "Pension Plan", es ? "Pensiones" : "Pensions"],
    ["calendar", "📅", es ? "Calendario Laboral" : "Labor Calendar", es ? "Calendario" : "Calendar"],
    ["guide", "📚", es ? "Guía y Ayuda" : "Guide & Help", es ? "Guía" : "Guide"],
    ["profile", "🛡️", es ? "Seguridad" : "Security", es ? "Seguridad" : "Security"],
  ];
  if (isAdmin) navs.push(["admin", "⚙️", es ? "Panel Admin" : "Admin Panel", "Admin"]);
  if (!navs.some((n) => n[0] === state.view)) state.view = "dashboard";

  const activeNav = navs.find((n) => n[0] === state.view) || navs[0];
  const quickTabs = navs.filter(([id]) => ["dashboard", "payrolls", "deductions", "oncall", "pensions", "calendar"].includes(id));

  let bodyHtml = "";
  if (state.view === "dashboard" && state.summary) bodyHtml = renderDashboardView(es);
  else if (state.view === "deductions") bodyHtml = renderDeductionsView(es);
  else if (state.view === "oncall") bodyHtml = renderOncallView(es);
  else if (state.view === "calendar") bodyHtml = renderCalendarView(es);
  else if (state.view === "pensions") bodyHtml = renderPensionsView(es);
  else if (state.view === "payrolls") bodyHtml = renderPayrollsView(es);
  else if (state.view === "guide") bodyHtml = renderGuideView(es);
  else if (state.view === "admin" && isAdmin) bodyHtml = renderAdminView(es);
  else bodyHtml = renderProfileView(es);

  const navBtn = (id, icon, label, extraCls = "") =>
    `<button type="button" class="nav-btn ${extraCls} ${state.view === id ? "active" : ""}" data-nav="${id}"><span>${icon}</span><span>${label}</span></button>`;

  const mobileTabs = [
    ["dashboard", es ? "Inicio" : "Home", `<svg viewBox="0 0 24 24" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg>`],
    ["payrolls", es ? "Nóminas" : "Payslips", `<svg viewBox="0 0 24 24" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>`],
    ["deductions", es ? "Renta" : "Renta", `<svg viewBox="0 0 24 24" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>`],
    ["oncall", es ? "Guardias" : "On-Call", `<svg viewBox="0 0 24 24" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`],
    ["profile", es ? "Cuenta" : "Account", `<svg viewBox="0 0 24 24" fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>`],
  ];

  root.innerHTML = `
  <div class="app-shell">
    <aside class="sidebar" aria-label="${es ? "Navegación principal" : "Main navigation"}">
      <div class="brand">
        <img src="/icon.svg" alt="FiscalTracker"/>
        <div>
          <span class="brand-title">FiscalTracker</span>
          <span class="brand-sub">${es ? "Copiloto Fiscal ES" : "Spanish Tax Copilot"}</span>
        </div>
      </div>

      <div class="nav-group-label">${es ? "Mi Fiscalidad" : "My Finances"}</div>
      ${navBtn("dashboard", "🛡️", es ? "Centro de Control + IA" : "Command Center + AI")}
      ${navBtn("payrolls", "📄", es ? "Nóminas PDF" : "PDF Payslips")}
      ${navBtn("oncall", "⏱️", es ? "Guardias y Horas Extra" : "On-Call & Overtime")}
      ${navBtn("pensions", "🏦", es ? "Plan de Pensiones" : "Pension Plan")}

      <div class="nav-separator" role="separator"></div>

      <div class="nav-group-label">${es ? "Renta y Calendario" : "Tax & Calendar"}</div>
      ${navBtn("deductions", "🧾", es ? "Renta y Ayudas" : "Renta & Aids")}
      ${navBtn("calendar", "📅", es ? "Calendario Laboral" : "Labor Calendar")}

      <div class="nav-separator" role="separator"></div>

      <div class="nav-group-label">${es ? "Cuenta y Ayuda" : "Account & Help"}</div>
      ${navBtn("guide", "📚", es ? "Guía y Ayuda" : "Guide & Help")}
      ${navBtn("profile", "🛡️", es ? "Seguridad" : "Security")}
      ${isAdmin ? `<div class="nav-separator" role="separator"></div>${navBtn("admin", "👑", es ? "Panel Admin" : "Admin Panel", "nav-admin")}` : ""}

      <div class="sidebar-footer">
        <div class="suite-switcher">
          <span>Tracker Suite</span>
          <a href="${es ? "https://hometracker.es" : "https://hometracker.es/en/"}" target="_blank" rel="noopener noreferrer">HomeTracker ↗</a>
        </div>
        ${state.installPrompt ? `<button id="install-pwa-btn" type="button" class="btn btn-sm" style="width:100%;">📲 ${es ? "Instalar App" : "Install App"}</button>` : ""}
        <button id="sidebar-account-btn" type="button" class="btn btn-sm" style="width:100%;" data-nav="profile">${es ? "Cuenta / RGPD" : "Account / GDPR"}</button>
        ${state.isDemo ? `<button id="exit-btn" type="button" class="btn btn-danger btn-sm" style="width:100%;">${es ? "Salir de Demo" : "Exit Demo"}</button>` : ""}
      </div>
    </aside>

    <div class="main-area">
      <header class="topbar">
        <div class="topbar-left">
          <img class="topbar-logo-mobile" src="/icon.svg" alt="FiscalTracker"/>
          <h1 class="topbar-title">${activeNav[1]} ${activeNav[2]}</h1>
        </div>
        <div class="topbar-actions">
          <select id="year-select" class="year-select" aria-label="${es ? "Ejercicio fiscal" : "Fiscal year"}">${[0, 1, 2, 3, 4].map((i) => { const y = new Date().getFullYear() - i; return `<option value="${y}" ${y === state.year ? "selected" : ""}>${y}</option>`; }).join("")}</select>
          <button id="m-privacy-btn" type="button" class="btn btn-sm" title="${es ? "Modo Privacidad (tecla P)" : "Privacy Mode (P key)"}">${state.privacy ? "🙈" : "👁️"}</button>
          <button id="m-lang-btn" type="button" class="btn btn-sm" title="${es ? "Cambiar idioma ES/EN" : "Switch language ES/EN"}">${state.lang.toUpperCase()}</button>
          ${isAdmin
            ? `<button type="button" class="btn btn-primary btn-sm desktop-only" data-nav="admin">👑 Admin</button>`
            : state.isDemo
              ? `<button id="topbar-demo-exit" type="button" class="btn btn-primary btn-sm desktop-only">🚀 ${es ? "Crear cuenta" : "Sign up"}</button>`
              : `<button type="button" class="btn btn-primary btn-sm desktop-only" data-nav="payrolls">＋ ${es ? "Nómina" : "Payslip"}</button>`}
          <button id="m-exit-btn" type="button" class="btn btn-sm mobile-only" title="${state.isDemo ? (es ? "Salir de Demo" : "Exit Demo") : (es ? "Cerrar sesión" : "Sign out")}">🚪</button>
        </div>
      </header>

      <div class="tab-pills" role="tablist" aria-label="${es ? "Accesos rápidos" : "Quick access"}">
        ${quickTabs.map(([id, , , shortLbl]) => `<button type="button" role="tab" aria-selected="${state.view === id ? "true" : "false"}" class="tab-pill ${state.view === id ? "active" : ""}" data-nav="${id}">${shortLbl}</button>`).join("")}
      </div>

      <main class="content-wrap">
        ${state.isDemo ? `<div class="alert alert-ok">🧪 <strong>Sandbox Demo 2.0:</strong> ${es ? "Datos sintéticos en memoria (2 pagadores, guardia con discrepancia, comparativa interanual y plan de pensiones)." : "In-memory synthetic data (2 payers, on-call discrepancy, YoY history & pension plan)."}</div>` : ""}
        ${bodyHtml}
      </main>
    </div>

    <nav class="bottom-nav" aria-label="${es ? "Navegación móvil" : "Mobile navigation"}">
      ${mobileTabs.map(([id, lbl, svg]) => `<button type="button" class="${state.view === id ? "active" : ""}" data-nav="${id}">${svg}<span>${lbl}</span></button>`).join("")}
    </nav>
  </div>
  ${renderModals(es)}`;

  // Navigation & Global controls
  document.querySelectorAll("[data-nav]").forEach((el) => {
    el.onclick = async () => {
      state.view = el.getAttribute("data-nav");
      if (state.view === "admin") {
        state.adminData = null;
        render();
        try { state.adminData = await api("/api/v1/admin/overview"); } catch { state.view = "dashboard"; }
      }
      render();
      window.scrollTo({ top: 0, behavior: "smooth" });
    };
  });

  const doExit = async () => {
    if (!state.isDemo) await api("/api/v1/auth/logout", { method: "POST" }).catch(() => {});
    state.isDemo = false; state.user = null; state.tourStep = null; render();
  };
  document.getElementById("m-privacy-btn").onclick = togglePrivacy;
  document.getElementById("m-lang-btn").onclick = () => { state.lang = state.lang === "es" ? "en" : "es"; render(); };
  const exitBtn = document.getElementById("exit-btn");
  if (exitBtn) exitBtn.onclick = doExit;
  const secLogoutBtn = document.getElementById("sec-logout-btn");
  if (secLogoutBtn) secLogoutBtn.onclick = doExit;
  const topbarDemoExit = document.getElementById("topbar-demo-exit");
  if (topbarDemoExit) topbarDemoExit.onclick = doExit;
  const mExit = document.getElementById("m-exit-btn");
  if (mExit) mExit.onclick = doExit;
  const guideTourBtn = document.getElementById("guide-tour-btn");
  if (guideTourBtn) guideTourBtn.onclick = () => { state.tourStep = 0; render(); };

  const installBtn = document.getElementById("install-pwa-btn");
  if (installBtn && state.installPrompt) {
    installBtn.onclick = async () => {
      state.installPrompt.prompt();
      await state.installPrompt.userChoice;
      state.installPrompt = null;
      render();
    };
  }

  const onYearChange = async (val) => {
    state.year = Number(val);
    state.aiExplanation = null;
    await loadWorkspace();
    render();
  };
  const yearSel = document.getElementById("year-select");
  if (yearSel) yearSel.onchange = () => onYearChange(yearSel.value);
  const mYearSel = document.getElementById("m-year-select");
  if (mYearSel) mYearSel.onchange = () => onYearChange(mYearSel.value);

  // Onboarding NIF modal (Google new users)
  const obForm = document.getElementById("onboard-nif-form");
  if (obForm) {
    const obNif = document.getElementById("ob-nif");
    const obHint = document.getElementById("ob-nif-hint");
    obNif.oninput = () => {
      const val = obNif.value.trim();
      if (!val) { obHint.textContent = ""; return; }
      const ok = validateNif(val);
      obHint.className = `nif-hint ${ok ? "nif-ok" : "nif-bad"}`;
      obHint.textContent = ok ? "✓ NIF/NIE válido" : "✗ Formato o letra incorrecta";
    };
    obForm.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
        try {
          await api("/api/v1/auth/profile", {
            method: "PATCH",
            body: JSON.stringify({ nif: obNif.value, autonomous_region: document.getElementById("ob-region").value }),
          });
          toast(es ? "Perfil fiscal completado." : "Tax profile completed.", "ok");
          await loadWorkspace(); render();
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }

  // Tour Modal handlers
  const finishTour = () => { localStorage.setItem("ft_tour_done", "1"); state.tourStep = null; render(); };
  const tourSkip = document.getElementById("tour-skip");
  if (tourSkip) tourSkip.onclick = finishTour;
  const tourPrev = document.getElementById("tour-prev");
  if (tourPrev) tourPrev.onclick = () => { state.tourStep = Math.max(0, state.tourStep - 1); render(); };
  const tourNext = document.getElementById("tour-next");
  if (tourNext) {
    tourNext.onclick = () => {
      if (state.tourStep >= 4) finishTour();
      else { state.tourStep += 1; render(); }
    };
  }

  // Reusable Confirm Modal handlers
  const cNo = document.getElementById("confirm-no");
  if (cNo) cNo.onclick = () => { state.confirmModal = null; render(); };
  const cYes = document.getElementById("confirm-yes");
  if (cYes && state.confirmModal) {
    cYes.onclick = async () => {
      const fn = state.confirmModal.onConfirm;
      state.confirmModal = null;
      render();
      await fn();
    };
  }

  // Empty state & Dashboard shortcut buttons
  const dashExplainAi = document.getElementById("dash-explain-ai");
  if (dashExplainAi) {
    dashExplainAi.onclick = async () => {
      const endpoint = state.isDemo ? "/api/v1/demo/explain" : "/api/v1/fiscal/explain";
      await withBusy(dashExplainAi, es ? "Analizando…" : "Analyzing…", async () => {
        try {
          const res = await api(endpoint, {
            method: "POST",
            body: JSON.stringify({ year: state.year, lang: state.lang }),
          });
          state.aiExplanation = res.explanation || null;
          render();
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const copyAiBtn = document.getElementById("copy-ai-explain-btn");
  if (copyAiBtn && state.aiExplanation) {
    copyAiBtn.onclick = () => {
      const ex = state.aiExplanation;
      const txt = `${ex.headline}\n${ex.summary}\n• ${(ex.key_drivers || []).join("\n• ")}\nAcciones:\n- ${(ex.recommended_actions || []).join("\n- ")}`;
      copyText(txt, es ? "Diagnóstico copiado al portapapeles." : "Diagnostic copied to clipboard.");
    };
  }
  const dashShareBtn = document.getElementById("dash-share-summary");
  if (dashShareBtn && state.summary) {
    dashShareBtn.onclick = () => {
      const s = state.summary;
      const txt = es
        ? `📊 Acabo de revisar mi proyección IRPF ${state.year} (${state.user?.autonomous_region || "España"}): tipo efectivo ${pct(s.effective_irpf_rate)} · estado: ${s.retention_label}. Calculado gratis y sin guardar PDFs en https://fiscaltracker.es`
        : `📊 Checked my ${state.year} Spanish IRPF forecast (${state.user?.autonomous_region || "Spain"}): effective rate ${pct(s.effective_irpf_rate)} · status: ${s.retention_label}. Free & Zero-PII at https://fiscaltracker.es`;
      copyText(txt, es ? "Resumen sin datos personales copiado para compartir." : "Zero-PII summary copied to clipboard.");
    };
  }
  const dashGoDed = document.getElementById("dash-go-deductions");
  if (dashGoDed) dashGoDed.onclick = () => { state.view = "deductions"; render(); window.scrollTo({ top: 0, behavior: "smooth" }); };
  const goPay = document.getElementById("empty-go-pay");
  if (goPay) goPay.onclick = () => { state.view = "payrolls"; render(); };
  const openTour = document.getElementById("empty-open-tour");
  if (openTour) openTour.onclick = () => { state.tourStep = 0; render(); };
  const generateSample = async (btn) => {
    await withBusy(btn, es ? "Generando PDF…" : "Generating PDF…", async () => {
      try {
        await api(`/api/v1/payrolls/sample?year=${state.year}&month=${new Date().getMonth() + 1}`, { method: "POST" });
        await loadWorkspace(); render();
        toast(es ? "Nómina PDF de muestra generada y procesada." : "Sample PDF payslip generated & parsed.", "ok");
      } catch (err) { toast(err.message, "err"); }
    });
  };
  const emptySample = document.getElementById("empty-sample-pdf");
  if (emptySample) emptySample.onclick = (e) => generateSample(e.currentTarget);
  const paySample = document.getElementById("pay-sample-btn");
  if (paySample) paySample.onclick = (e) => generateSample(e.currentTarget);

  // Dashboard simulator & offer comparator
  const simForm = document.getElementById("sim-form");
  if (simForm) {
    simForm.onsubmit = async (e) => {
      e.preventDefault();
      const chg = document.getElementById("sim-pct").value || "0";
      const bonus = document.getElementById("sim-bonus").value || "0";
      const customIrpf = document.getElementById("sim-irpf").value || "";
      state.simInput = { pct: chg, bonus, irpf: customIrpf };
      const simEndpoint = state.isDemo ? "/api/v1/demo/simulate" : "/api/v1/fiscal/simulate";
      await withBusy(e.submitter, es ? "Simulando…" : "Simulating…", async () => {
        try {
          const res = await api(simEndpoint, {
            method: "POST",
            body: JSON.stringify({
              year: state.year,
              salary_change_pct: String(chg),
              extra_bonus_eur: String(bonus),
              custom_irpf_rate_pct: customIrpf || null,
            }),
          });
          state.simResult = res.simulation; render();
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const copySimBtn = document.getElementById("copy-sim-btn");
  if (copySimBtn && state.simResult) {
    copySimBtn.onclick = () =>
      copyText(
        `FiscalTracker (${state.year}) — Bruto simulado: ${eur(state.simResult.simulated_annual_gross)} | IRPF anual: ${eur(state.simResult.simulated_irpf_liability)} | Neto anual simulado: ${eur(state.simResult.simulated_annual_net)} | Renta estimada: ${eur(state.simResult.simulated_renta_delta)}`,
        es ? "Resumen de simulación copiado." : "Simulation summary copied.",
      );
  }
  const offerForm = document.getElementById("offer-form");
  if (offerForm) {
    offerForm.onsubmit = async (e) => {
      e.preventDefault();
      const cur = document.getElementById("off-cur").value;
      const nw = document.getElementById("off-new").value;
      state.offerInput = { cur, nw };
      const offerEndpoint = state.isDemo ? "/api/v1/demo/compare-offer" : "/api/v1/fiscal/compare-offer";
      await withBusy(e.submitter, es ? "Comparando…" : "Comparing…", async () => {
        try {
          const res = await api(offerEndpoint, {
            method: "POST",
            body: JSON.stringify({ current_annual_gross: cur, offer_annual_gross: nw }),
          });
          state.offerResult = res.comparison; render();
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const copyOfferBtn = document.getElementById("copy-offer-btn");
  if (copyOfferBtn && state.offerResult) {
    copyOfferBtn.onclick = () =>
      copyText(
        `Comparativa Oferta — Neto/mes actual: ${eur(state.offerResult.current_monthly_net)} → Oferta: ${eur(state.offerResult.offer_monthly_net)} (${num(state.offerResult.monthly_net_delta) >= 0 ? "+" : ""}${eur(state.offerResult.monthly_net_delta)}/mes, IRPF efectivo ${pct(state.offerResult.offer_effective_rate)})`,
        es ? "Comparativa de oferta copiada." : "Offer comparison copied.",
      );
  }

  // On-Call handlers
  const copyHrBtn = document.getElementById("copy-hr-btn");
  if (copyHrBtn && state.oncallAudit && state.oncallAudit.hr_claim_draft) {
    copyHrBtn.onclick = () => copyText(state.oncallAudit.hr_claim_draft, es ? "Borrador RRHH copiado al portapapeles." : "HR draft copied to clipboard.");
  }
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
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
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
          toast(es ? "Tarifas de guardia guardadas." : "On-call rates saved.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  bindDropzone("ics-drop", "ics-file", "ics-file-name");
  const icsForm = document.getElementById("ics-form");
  if (icsForm) {
    icsForm.onsubmit = async (e) => {
      e.preventDefault();
      const files = document.getElementById("ics-file").files;
      if (!files.length) return toast(es ? "Selecciona un archivo .ics." : "Select an .ics file.", "warn");
      const fd = new FormData();
      fd.append("file", files[0]);
      await withBusy(e.submitter, es ? "Importando…" : "Importing…", async () => {
        try {
          const res = await api("/api/v1/oncall/import-ics", { method: "POST", body: fd });
          await loadWorkspace(); render();
          toast(es ? `Importados ${res.imported_count} turno(s) del calendario.` : `Imported ${res.imported_count} shift(s).`, "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const wkForm = document.getElementById("week-shift-form");
  if (wkForm) {
    wkForm.onsubmit = async (e) => {
      e.preventDefault();
      const startStr = document.getElementById("wk-start-date").value;
      const startTime = (document.getElementById("wk-start-time")?.value || "00:00").slice(0, 5);
      const startDt = new Date(`${startStr}T${startTime}:00`);
      const endDt = new Date(startDt.getTime() + 7 * 24 * 3600 * 1000 - 60 * 1000);
      await withBusy(e.submitter, es ? "Añadiendo…" : "Adding…", async () => {
        try {
          await api("/api/v1/oncall/shifts", {
            method: "POST",
            body: JSON.stringify({
              shift_type: "standby",
              starts_at: startDt.toISOString(),
              ends_at: endDt.toISOString(),
              source: "manual",
              notes: es ? `Semana completa (7 días · inicio ${startTime})` : `Full week (7 days · start ${startTime})`,
            }),
          });
          await loadWorkspace(); render();
          toast(es ? "Semana de guardia (7 días) añadida." : "7-day on-call week added.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const shForm = document.getElementById("shift-form");
  if (shForm) {
    shForm.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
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
          toast(es ? "Turno registrado." : "Shift added.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const coForm = document.getElementById("co-form");
  if (coForm) {
    coForm.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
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
          toast(es ? "Hora extra / intervención registrada." : "Overtime logged.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  document.querySelectorAll("[data-del-sh]").forEach((b) => {
    b.onclick = () => askConfirm(es ? "Eliminar turno" : "Delete shift", es ? "¿Quieres eliminar este turno de guardia?" : "Delete this on-call shift?", async () => {
      try {
        await api(`/api/v1/oncall/shifts/${b.getAttribute("data-del-sh")}`, { method: "DELETE" });
        await loadWorkspace(); render(); toast(es ? "Turno eliminado." : "Shift deleted.", "ok");
      } catch (err) { toast(err.message, "err"); }
    });
  });
  document.querySelectorAll("[data-del-co]").forEach((b) => {
    b.onclick = () => askConfirm(es ? "Eliminar intervención" : "Delete call-out", es ? "¿Quieres eliminar esta hora extra?" : "Delete this overtime entry?", async () => {
      try {
        await api(`/api/v1/oncall/callouts/${b.getAttribute("data-del-co")}`, { method: "DELETE" });
        await loadWorkspace(); render(); toast(es ? "Intervención eliminada." : "Call-out deleted.", "ok");
      } catch (err) { toast(err.message, "err"); }
    });
  });

  // Labor Calendar handlers
  const calYearSel = document.getElementById("cal-year-sel");
  if (calYearSel) {
    calYearSel.onchange = async () => {
      state.calendarYear = Number(calYearSel.value);
      await loadCalendar();
      render();
    };
  }
  const calRegionSel = document.getElementById("cal-region-sel");
  if (calRegionSel) {
    calRegionSel.onchange = async () => {
      state.demoCalendarRegion = calRegionSel.value;
      await loadCalendar();
      render();
    };
  }
  const localHolForm = document.getElementById("local-holidays-form");
  if (localHolForm) {
    localHolForm.onsubmit = async (e) => {
      e.preventDefault();
      const entries = [];
      for (const idx of [1, 2]) {
        const dt = document.getElementById(`loc${idx}-date`).value.trim();
        const nm = document.getElementById(`loc${idx}-name`).value.trim();
        if (dt && !nm) return toast(es ? `Indica un nombre para el festivo local ${idx}.` : `Provide a name for local holiday ${idx}.`, "warn");
        if (!dt && nm) return toast(es ? `Indica una fecha para "${nm}".` : `Select a date for "${nm}".`, "warn");
        if (dt && nm) entries.push({ holiday_date: dt, name: nm });
      }
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
        try {
          const res = await api("/api/v1/calendar/local-holidays", {
            method: "PUT",
            body: JSON.stringify({ year: state.calendarYear, holidays: entries }),
          });
          state.calendarData = res.calendar;
          state.calendarLocal = res.local_holidays;
          const rAud = await api(`/api/v1/oncall/audit?year=${state.year}&month=${state.oncallMonth}`);
          state.oncallAudit = rAud.audit;
          render();
          toast(es ? "Festivos locales guardados y sincronizados con Guardias." : "Local holidays saved & synced with On-Call.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }

  // Deductions ("Renta y Ayudas") handlers
  const collectDeductionsForm = () => {
    const numVal = (id, def = "0.00") => {
      const el = document.getElementById(id);
      return el && el.value !== "" ? String(Math.max(0, Number(el.value))) : def;
    };
    const intVal = (id, def = 0) => {
      const el = document.getElementById(id);
      return el && el.value !== "" ? Math.max(0, parseInt(el.value, 10) || 0) : def;
    };
    const chkVal = (id) => Boolean(document.getElementById(id)?.checked);
    const selVal = (id, def) => document.getElementById(id)?.value || def;
    const regional = {};
    document.querySelectorAll("[data-reg-rule]").forEach((inp) => {
      const rid = inp.getAttribute("data-reg-rule");
      const v = Number(inp.value || 0);
      if (rid && v > 0) regional[rid] = String(v);
    });
    return {
      union_dues_eur: numVal("ded-union"),
      professional_college_eur: numVal("ded-college"),
      legal_defense_eur: numVal("ded-legal"),
      geographic_mobility: chkVal("ded-geo"),
      active_worker_disability: selVal("ded-adis", "none"),
      spouse_pension_eur: numVal("ded-spouse-pen"),
      joint_filing_mode: selVal("ded-joint", "individual"),
      compensatory_pension_eur: numVal("ded-comp-pen"),
      taxpayer_age: Math.max(16, Math.min(120, intVal("ded-age", 30))),
      children_under_3_count: intVal("ded-u3"),
      ascendants_65_count: intVal("ded-asc65"),
      ascendants_75_count: intVal("ded-asc75"),
      taxpayer_disability: selVal("ded-tdis", "none"),
      taxpayer_disability_assistance: chkVal("ded-tdis-as"),
      dependents_disability_33_count: intVal("ded-ddis33"),
      dependents_disability_65_count: intVal("ded-ddis65"),
      dependents_disability_assistance_count: intVal("ded-ddis-as"),
      mortgage_pre_2013_eur: numVal("ded-mort"),
      rent_pre_2015_eur: numVal("ded-rent15"),
      donations_ngo_eur: numVal("ded-ngo"),
      donations_ngo_recurrent: chkVal("ded-ngo-rec"),
      political_party_dues_eur: numVal("ded-pol"),
      energy_efficiency_20_eur: numVal("ded-ee20"),
      energy_efficiency_40_eur: numVal("ded-ee40"),
      energy_efficiency_60_eur: numVal("ded-ee60"),
      ev_purchase_eur: numVal("ded-ev"),
      ev_charger_eur: numVal("ded-chg"),
      startup_investment_eur: numVal("ded-startup"),
      ceuta_melilla_resident: chkVal("ded-ceuta"),
      child_alimony_eur: numVal("ded-child-al"),
      maternity_children_count: intVal("ded-mat-ch"),
      maternity_daycare_eur: numVal("ded-mat-dc"),
      maternity_already_received_advance: chkVal("ded-mat-adv"),
      large_family_category: selVal("ded-lf-cat", "none"),
      large_family_extra_children: intVal("ded-lf-ext"),
      large_family_already_received_advance: chkVal("ded-lf-adv"),
      disability_care_dependents_count: intVal("ded-dc-cnt"),
      disability_care_already_received_advance: chkVal("ded-dc-adv"),
      single_parent_2_children: chkVal("ded-sp2"),
      single_parent_already_received_advance: chkVal("ded-sp2-adv"),
      regional_items: regional,
      other_autonomic_deduction_eur: numVal("ded-other-auto"),
      savings_interest_dividends_eur: numVal("ded-sav-int"),
      savings_capital_gains_eur: numVal("ded-sav-gain"),
      savings_capital_losses_eur: numVal("ded-sav-loss"),
      savings_withholdings_eur: numVal("ded-sav-ret"),
    };
  };
  const submitDeductions = async (payload, btn, busyMsg) => {
    await withBusy(btn, busyMsg, async () => {
      try {
        const res = state.isDemo
          ? await api("/api/v1/demo/deductions/preview", {
              method: "POST",
              body: JSON.stringify({ year: state.year, region: state.demoDeductionsRegion, deductions: payload }),
            })
          : await api(`/api/v1/deductions?year=${state.year}`, {
              method: "PUT",
              body: JSON.stringify(payload),
            });
        state.deductions = res.deductions;
        state.deductionsBreakdown = res.breakdown;
        state.deductionsCatalog = res.catalog;
        if (res.summary) state.summary = res.summary;
        render();
        toast(
          state.isDemo
            ? (es ? "Simulación de ayudas actualizada (Demo)." : "Demo reliefs preview updated.")
            : (es ? "Ayudas guardadas y Renta recalculada." : "Tax aids saved & Renta updated."),
          "ok",
        );
      } catch (err) { toast(err.message, "err"); }
    });
  };
  const dedForm = document.getElementById("ded-form");
  if (dedForm) {
    dedForm.onsubmit = async (e) => {
      e.preventDefault();
      await submitDeductions(collectDeductionsForm(), e.submitter, es ? "Calculando…" : "Calculating…");
    };
  }
  const dedReset = document.getElementById("ded-reset-btn");
  if (dedReset) {
    dedReset.onclick = async (e) => {
      await submitDeductions(defaultDeductionsPayload(), e.currentTarget, es ? "Limpiando…" : "Resetting…");
    };
  }
  const dedDemoReg = document.getElementById("ded-demo-region");
  if (dedDemoReg) {
    dedDemoReg.onchange = async () => {
      state.demoDeductionsRegion = dedDemoReg.value;
      const curPayload = collectDeductionsForm();
      curPayload.regional_items = {};
      await submitDeductions(curPayload, null, "");
    };
  }
  const jointForm = document.getElementById("joint-compare-form");
  if (jointForm) {
    jointForm.onsubmit = async (e) => {
      e.preventDefault();
      const spGross = document.getElementById("jc-gross").value || "0";
      const spSs = document.getElementById("jc-ss").value || "";
      state.jointCompareInput = { gross: spGross, ss: spSs };
      const endpoint = state.isDemo ? "/api/v1/demo/deductions/compare-joint" : "/api/v1/deductions/compare-joint";
      await withBusy(e.submitter, es ? "Comparando…" : "Comparing…", async () => {
        try {
          const res = await api(endpoint, {
            method: "POST",
            body: JSON.stringify({
              year: state.year,
              spouse_annual_gross: String(spGross),
              spouse_annual_ss: spSs !== "" ? String(spSs) : null,
              region: state.isDemo ? state.demoDeductionsRegion : null,
            }),
          });
          state.jointCompareResult = res.comparison;
          render();
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }

  // Pensions handlers + CSV import
  bindDropzone("pen-csv-drop", "pen-csv-file", "pen-csv-name");
  const penCsvForm = document.getElementById("pen-csv-form");
  if (penCsvForm) {
    penCsvForm.onsubmit = async (e) => {
      e.preventDefault();
      const files = document.getElementById("pen-csv-file").files;
      if (!files.length) return toast(es ? "Selecciona un archivo CSV." : "Select a CSV file.", "warn");
      const fd = new FormData();
      fd.append("file", files[0]);
      fd.append("year", String(state.year));
      await withBusy(e.submitter, es ? "Importando…" : "Importing…", async () => {
        try {
          const res = await api("/api/v1/pensions/import-csv", { method: "POST", body: fd });
          await loadWorkspace(); render();
          toast(es ? `Importadas ${res.imported_count} aportaciones.` : `Imported ${res.imported_count} contributions.`, "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const penForm = document.getElementById("pen-form");
  if (penForm) {
    penForm.onsubmit = async (e) => {
      e.preventDefault();
      const ed = state.editingPension;
      const dateVal = document.getElementById("pen-date").value;
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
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
          state.editingPension = null;
          await loadWorkspace(); render();
          toast(es ? "Aportación guardada." : "Contribution saved.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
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
    b.onclick = () => askConfirm(es ? "Eliminar aportación" : "Delete contribution", es ? "¿Quieres eliminar esta aportación del plan de pensiones?" : "Delete this pension contribution?", async () => {
      try {
        await api(`/api/v1/pensions/${b.getAttribute("data-del-pen")}`, { method: "DELETE" });
        if (state.editingPension && state.editingPension.id === b.getAttribute("data-del-pen")) state.editingPension = null;
        await loadWorkspace(); render(); toast(es ? "Aportación eliminada." : "Contribution deleted.", "ok");
      } catch (err) { toast(err.message, "err"); }
    });
  });

  // Payroll handlers + Drive Picker + Manual Auto-Calc
  bindDropzone("pdf-drop", "pdf-files", "pdf-file-names");
  const driveBtn = document.getElementById("drive-picker-btn");
  if (driveBtn) driveBtn.onclick = () => openGoogleDrivePicker(es);

  const bulkForm = document.getElementById("bulk-pdf-form");
  if (bulkForm) {
    bulkForm.onsubmit = async (e) => {
      e.preventDefault();
      const files = document.getElementById("pdf-files").files;
      if (!files.length) return toast(es ? "Selecciona uno o más PDFs." : "Select one or more PDF files.", "warn");
      const fd = new FormData();
      for (const f of files) fd.append("files", f);
      await withBusy(e.submitter, es ? "Procesando PDFs…" : "Processing PDFs…", async () => {
        try {
          const res = await api("/api/v1/payrolls/upload", { method: "POST", body: fd });
          state.bulkUploadReport = res.results || [];
          state.reviewingDraft = null;
          await loadWorkspace(); render();
          const okCount = state.bulkUploadReport.filter((x) => x.status === "saved").length;
          const revCount = state.bulkUploadReport.filter((x) => x.status === "needs_review").length;
          const msg = revCount
            ? (es ? `Guardadas ${okCount}; ${revCount} listas para revisar y confirmar.` : `Saved ${okCount}; ${revCount} ready for review.`)
            : (es ? `Procesadas ${okCount} de ${state.bulkUploadReport.length} nóminas.` : `Saved ${okCount} of ${state.bulkUploadReport.length} payslips.`);
          toast(msg, okCount ? "ok" : "warn");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  document.querySelectorAll("[data-review-draft]").forEach((b) => {
    b.onclick = () => {
      const idx = Number(b.getAttribute("data-review-draft"));
      const item = state.bulkUploadReport[idx];
      if (!item || !item.draft) return;
      const dr = item.draft;
      state.editingPayroll = null;
      state.reviewingDraft = { file: item.file, warnings: dr.warnings || [], engine: item.engine };
      render();
      const setV = (id, v) => { const el = document.getElementById(id); if (el != null && v != null) el.value = v; };
      setV("p-comp", dr.company_name || "");
      setV("p-cif", dr.company_cif || "");
      setV("p-year", dr.year || state.year);
      setV("p-month", dr.month || new Date().getMonth() + 1);
      setV("p-gross", dr.gross_salary ?? 0);
      setV("p-ss", dr.ss_contribution ?? 0);
      setV("p-irpf", dr.irpf_amount ?? 0);
      setV("p-rate", dr.irpf_rate ?? 0);
      setV("p-net", dr.net_salary ?? 0);
      setV("p-flex", dr.flexible_exempt_amount ?? 0);
      setV("p-extra", dr.is_extra_pay ? "1" : "0");
      const panel = document.getElementById("manual-pay-panel");
      if (panel) panel.scrollIntoView({ behavior: "smooth", block: "center" });
    };
  });
  document.querySelectorAll("[data-focus-manual]").forEach((b) => {
    b.onclick = () => {
      const comp = document.getElementById("p-comp");
      if (comp) { comp.focus(); comp.scrollIntoView({ behavior: "smooth", block: "center" }); }
    };
  });
  document.querySelectorAll("[data-dismiss-upload]").forEach((b) => {
    b.onclick = () => {
      const idx = Number(b.getAttribute("data-dismiss-upload"));
      state.bulkUploadReport.splice(idx, 1);
      render();
    };
  });
  const clearUpBtn = document.getElementById("clear-upload-report");
  if (clearUpBtn) clearUpBtn.onclick = () => { state.bulkUploadReport = []; render(); };

  // Smart auto-calc in Manual Payroll form
  const pGross = document.getElementById("p-gross");
  const pSs = document.getElementById("p-ss");
  const pIrpf = document.getElementById("p-irpf");
  const pRate = document.getElementById("p-rate");
  const pNet = document.getElementById("p-net");
  if (pGross && pSs && pIrpf && pRate && pNet) {
    const autoCalc = () => {
      const g = Number(pGross.value || 0);
      const ss = Number(pSs.value || 0);
      const ir = Number(pIrpf.value || 0);
      if (g > 0 && ir >= 0 && document.activeElement !== pRate) {
        pRate.value = ((ir / g) * 100).toFixed(2);
      }
      if (g > 0 && document.activeElement !== pNet) {
        const net = Math.max(0, g - ss - ir);
        pNet.value = net.toFixed(2);
      }
    };
    pGross.oninput = autoCalc;
    pSs.oninput = autoCalc;
    pIrpf.oninput = autoCalc;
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
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
        try {
          await api(ed ? `/api/v1/payrolls/${ed.id}` : "/api/v1/payrolls", {
            method: ed ? "PATCH" : "POST",
            body: JSON.stringify(body),
          });
          state.editingPayroll = null;
          state.reviewingDraft = null;
          await loadWorkspace(); render();
          toast(es ? "Nómina guardada." : "Payslip saved.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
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
        toast(!p.is_extra_pay ? (es ? "Marcada como Paga Extra." : "Marked as Extra Pay.") : (es ? "Marcada como nómina mensual." : "Marked as regular payslip."), "ok");
      } catch (err) { toast(err.message, "err"); }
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
    b.onclick = (e) => {
      e.stopPropagation();
      askConfirm(es ? "Eliminar nómina" : "Delete payslip", es ? "¿Seguro que quieres eliminar esta nómina?" : "Are you sure you want to delete this payslip?", async () => {
        try {
          await api(`/api/v1/payrolls/${b.getAttribute("data-del-pay")}`, { method: "DELETE" });
          await loadWorkspace(); render(); toast(es ? "Nómina eliminada." : "Payslip deleted.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  });

  // Payroll Modal handlers
  const closePayModal = document.getElementById("close-pay-modal");
  if (closePayModal) closePayModal.onclick = () => { state.viewingPayroll = null; render(); };
  const payModalBg = document.getElementById("pay-modal-bg");
  if (payModalBg) payModalBg.onclick = (e) => { if (e.target === payModalBg) { state.viewingPayroll = null; render(); } };
  const mEditPay = document.getElementById("modal-edit-pay");
  if (mEditPay) mEditPay.onclick = () => { state.editingPayroll = state.viewingPayroll; state.viewingPayroll = null; render(); };
  const mDelPay = document.getElementById("modal-del-pay");
  if (mDelPay && state.viewingPayroll) {
    mDelPay.onclick = () => {
      const targetId = state.viewingPayroll.id;
      state.viewingPayroll = null;
      askConfirm(es ? "Eliminar nómina" : "Delete payslip", es ? "¿Seguro que quieres eliminar esta nómina?" : "Delete this payslip?", async () => {
        try {
          await api(`/api/v1/payrolls/${targetId}`, { method: "DELETE" });
          await loadWorkspace(); render(); toast(es ? "Nómina eliminada." : "Payslip deleted.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }

  // Profile, Password, 2FA, Sessions & GDPR Delete
  const replayTour = document.getElementById("replay-tour-btn");
  if (replayTour) replayTour.onclick = () => { state.tourStep = 0; render(); };
  const profForm = document.getElementById("prof-form");
  if (profForm) {
    profForm.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Guardando…" : "Saving…", async () => {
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
          toast(es ? "Perfil fiscal actualizado." : "Tax profile updated.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const pwdForm = document.getElementById("pwd-form");
  if (pwdForm) {
    pwdForm.onsubmit = async (e) => {
      e.preventDefault();
      const nw = document.getElementById("pw-new").value;
      if (nw !== document.getElementById("pw-conf").value) {
        return toast(es ? "Las contraseñas nuevas no coinciden." : "New passwords do not match.", "err");
      }
      await withBusy(e.submitter, es ? "Actualizando…" : "Updating…", async () => {
        try {
          await api("/api/v1/auth/change-password", {
            method: "POST",
            body: JSON.stringify({ current_password: document.getElementById("pw-cur").value, new_password: nw }),
          });
          toast(es ? "Contraseña actualizada correctamente." : "Password updated successfully.", "ok");
          pwdForm.reset();
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const s2fa = document.getElementById("setup-2fa-btn");
  if (s2fa) {
    s2fa.onclick = async (e) => {
      await withBusy(e.currentTarget, es ? "Generando QR…" : "Generating QR…", async () => {
        state.totpSetup = await api("/api/v1/auth/2fa/setup", { method: "POST" });
        state.totpRecoveryCodes = null;
        render();
      });
    };
  }
  const c2fa = document.getElementById("confirm-2fa-form");
  if (c2fa) {
    c2fa.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Activando…" : "Enabling…", async () => {
        try {
          const res = await api("/api/v1/auth/2fa/confirm", {
            method: "POST",
            body: JSON.stringify({ code: document.getElementById("t2fa-code").value }),
          });
          state.totpSetup = null;
          state.totpRecoveryCodes = res.recovery_codes;
          await loadWorkspace(); render();
          toast(es ? "2FA activado correctamente." : "2FA enabled.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const d2fa = document.getElementById("dis-2fa-form");
  if (d2fa) {
    d2fa.onsubmit = async (e) => {
      e.preventDefault();
      await withBusy(e.submitter, es ? "Desactivando…" : "Disabling…", async () => {
        try {
          await api("/api/v1/auth/2fa/disable", {
            method: "POST",
            body: JSON.stringify({ code: document.getElementById("dis-2fa-code").value }),
          });
          state.totpRecoveryCodes = null;
          await loadWorkspace(); render();
          toast(es ? "2FA desactivado." : "2FA disabled.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
    };
  }
  const lall = document.getElementById("logout-all-btn");
  if (lall) {
    lall.onclick = async () => {
      await api("/api/v1/auth/logout-all", { method: "POST" });
      state.user = null; render();
      toast(es ? "Todas las sesiones cerradas." : "All sessions revoked.", "ok");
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
        return toast(es ? "Escribe exactamente ELIMINAR." : "Type ELIMINAR to confirm.", "warn");
      }
      await withBusy(e.submitter, es ? "Eliminando…" : "Deleting…", async () => {
        try {
          await api("/api/v1/auth/me", { method: "DELETE" });
          state.deleteModalOpen = false; state.user = null; render();
          toast(es ? "Cuenta eliminada permanentemente." : "Account permanently deleted.", "ok");
        } catch (err) { toast(err.message, "err"); }
      });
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
    b.onclick = () => askConfirm(es ? "Suprimir cuenta (Art. 17 RGPD)" : "Delete user account", es ? "¿Eliminar permanentemente esta cuenta y todos sus datos?" : "Permanently delete this account and all its data?", async () => {
      try {
        await api(`/api/v1/admin/users/${b.getAttribute("data-del-user")}`, { method: "DELETE" });
        state.adminData = await api("/api/v1/admin/overview"); render();
        toast(es ? "Cuenta eliminada." : "Account deleted.", "ok");
      } catch (err) { toast(err.message, "err"); }
    });
  });
}

function render() {
  if (!state.user) renderAuth();
  else renderApp();
}

(async () => {
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  state.providers = await api("/api/v1/auth/providers").catch(() => state.providers);

  const qp = new URLSearchParams(location.search);
  const hashQp = new URLSearchParams(location.hash.startsWith("#") ? location.hash.slice(1) : "");
  const verifyToken = qp.get("verify_token");
  const resetToken = qp.get("reset_token");
  const magicToken = qp.get("magic_token");
  const mfaToken = hashQp.get("mfa_token") || qp.get("mfa_token");
  const authError = qp.get("auth_error");
  if (verifyToken || resetToken || magicToken || mfaToken || authError || location.hash.includes("mfa_token=")) {
    history.replaceState(null, "", location.pathname);
  }
  const es = state.lang === "es";
  if (authError) {
    state.msg = es ? "No se pudo completar el acceso con Google. Inténtalo de nuevo." : "Google sign-in could not be completed. Please try again.";
    state.msgType = "err";
  }
  if (verifyToken) {
    try {
      await api("/api/v1/auth/verify-email", { method: "POST", body: JSON.stringify({ token: verifyToken }) });
      state.msg = es ? "✅ Correo verificado. Ya puedes iniciar sesión." : "✅ Email verified. You can now sign in.";
      state.msgType = "ok";
    } catch (err) { state.msg = err.message; state.msgType = "err"; }
  }
  if (magicToken) {
    try {
      const res = await api("/api/v1/auth/magic-link/verify", { method: "POST", body: JSON.stringify({ token: magicToken }) });
      if (res.mfa_required) { state.mfaToken = res.mfa_token; }
    } catch (err) { state.msg = err.message; state.msgType = "err"; }
  }
  if (mfaToken) state.mfaToken = mfaToken;
  if (resetToken) { state.resetToken = resetToken; state.authTab = "reset"; }
  else if (location.pathname === "/register") { state.authTab = "register"; }

  if (qp.get("demo") === "1") {
    state.isDemo = true;
    await loadWorkspace().catch(() => {});
  } else if (!state.mfaToken) {
    await loadWorkspace().catch(() => { state.user = null; });
  }
  render();
})();
