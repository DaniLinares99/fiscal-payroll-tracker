"""Outbound transactional email delivery (Resend HTTPS API or SMTP STARTTLS)."""

from __future__ import annotations

import html
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx

from src.config import Settings, get_settings


class EmailDeliveryError(Exception):
    """Raised when an outbound verification email cannot be delivered."""


@dataclass(frozen=True, slots=True)
class EmailDispatchResult:
    """Outcome of sending a verification email."""

    sent: bool
    provider: str
    verification_url: str
    detail: str


class EmailService:
    """Sends signed email verification links via Resend API, SMTP, or local dev fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    def build_verification_url(self, token: str) -> str:
        """Build the clickable verification URL pointing to the deployed frontend."""
        base = self._settings.app_base_url.rstrip("/")
        query = urlencode({"verify_token": token})
        return f"{base}/?{query}"

    def build_password_reset_url(self, token: str) -> str:
        """Build the clickable single-use password reset URL."""
        base = self._settings.app_base_url.rstrip("/")
        query = urlencode({"reset_token": token})
        return f"{base}/?{query}"

    def build_magic_link_url(self, token: str) -> str:
        """Build the clickable passwordless magic-link sign-in URL."""
        base = self._settings.app_base_url.rstrip("/")
        query = urlencode({"magic_token": token})
        return f"{base}/?{query}"

    def send_magic_link_email(
        self,
        *,
        recipient_email: str,
        recipient_name: str,
        magic_token: str,
    ) -> EmailDispatchResult:
        """Dispatch a 15-minute passwordless login link via Resend or SMTP."""
        magic_url = self.build_magic_link_url(magic_token)
        subject = f"Tu enlace de acceso — {self._settings.app_name}"
        safe_name = html.escape(recipient_name)
        safe_url = html.escape(magic_url, quote=True)
        plain_body = (
            f"Hola {recipient_name},\n\n"
            f"Pulsa este enlace para entrar en {self._settings.app_name} sin contraseña "
            f"(válido durante 15 minutos):\n{magic_url}\n\n"
            "Si no lo has solicitado, ignora este correo.\n"
        )
        html_body = (
            f'<div style="font-family:Inter,Arial,sans-serif;max-width:540px;'
            f'margin:0 auto;color:#111827;">'
            f'<h2 style="color:#059669;">Acceso rápido a {html.escape(self._settings.app_name)}'
            f"</h2>"
            f"<p>Hola <strong>{safe_name}</strong>,</p>"
            f"<p>Pulsa el botón para iniciar sesión de forma segura (válido 15 minutos):</p>"
            f'<p style="margin:24px 0;"><a href="{safe_url}" '
            f'style="background:#10B981;color:#022C22;padding:12px 22px;border-radius:10px;'
            f'text-decoration:none;font-weight:700;display:inline-block;">'
            f"✨ Entrar en FiscalTracker</a></p>"
            f'<p style="font-size:0.85rem;color:#6b7280;word-break:break-all;">{safe_url}</p>'
            f"</div>"
        )
        if self._settings.resend_api_key.strip():
            self._send_via_resend(recipient_email, subject, plain_body, html_body)
            return EmailDispatchResult(
                sent=True,
                provider="resend",
                verification_url=magic_url,
                detail="Enlace mágico enviado vía Resend.",
            )
        if self._settings.smtp_host.strip() and self._settings.smtp_user.strip():
            self._send_via_smtp(recipient_email, subject, plain_body, html_body)
            return EmailDispatchResult(
                sent=True,
                provider="smtp",
                verification_url=magic_url,
                detail="Enlace mágico enviado vía SMTP.",
            )
        if self._settings.app_env in {"development", "test"}:
            return EmailDispatchResult(
                sent=False,
                provider="dev-preview",
                verification_url=magic_url,
                detail="Modo desarrollo: enlace mágico generado localmente.",
            )
        raise EmailDeliveryError("No hay proveedor de correo configurado en producción.")

    def send_password_reset_email(
        self,
        *,
        recipient_email: str,
        recipient_name: str,
        reset_token: str,
    ) -> EmailDispatchResult:
        """Dispatch a single-use password reset email (30-min expiration)."""
        reset_url = self.build_password_reset_url(reset_token)
        subject = f"Restablecer contraseña — {self._settings.app_name}"
        safe_name = html.escape(recipient_name)
        safe_url = html.escape(reset_url, quote=True)

        plain_body = (
            f"Hola {recipient_name},\n\n"
            f"Has solicitado restablecer tu contraseña en {self._settings.app_name}.\n"
            "Usa el siguiente enlace de un solo uso (válido durante 30 minutos):\n\n"
            f"{reset_url}\n\n"
            "Si no realizaste esta solicitud, ignora este mensaje.\n"
        )
        html_body = f"""
        <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto;">
            <h2 style="color: #0f172a;">🔐 {html.escape(self._settings.app_name)}</h2>
            <p>Hola <strong>{safe_name}</strong>,</p>
            <p>
                Hemos recibido una solicitud para restablecer la contraseña de tu cuenta.
                Este enlace es de <strong>un solo uso</strong> y expira en 30 minutos:
            </p>
            <p style="margin: 24px 0;">
                <a href="{safe_url}"
                   style="background: #2563eb; color: #ffffff; padding: 12px 22px;
                          text-decoration: none; border-radius: 6px; font-weight: 600;">
                    🔑 Restablecer mi contraseña
                </a>
            </p>
            <p style="font-size: 0.9rem; color: #4b5563;">
                Si no has solicitado este cambio, puedes ignorar este correo de forma segura.<br/>
                <span style="word-break: break-all;">{safe_url}</span>
            </p>
        </div>
        """

        if self._settings.resend_api_key.strip():
            self._send_via_resend(recipient_email, subject, plain_body, html_body)
            return EmailDispatchResult(
                sent=True,
                provider="resend",
                verification_url=reset_url,
                detail="Correo de recuperación enviado vía Resend.",
            )

        if self._settings.smtp_host.strip() and self._settings.smtp_user.strip():
            self._send_via_smtp(recipient_email, subject, plain_body, html_body)
            return EmailDispatchResult(
                sent=True,
                provider="smtp",
                verification_url=reset_url,
                detail="Correo de recuperación enviado vía SMTP.",
            )

        if self._settings.app_env in {"development", "test"}:
            return EmailDispatchResult(
                sent=False,
                provider="dev-preview",
                verification_url=reset_url,
                detail=(
                    "Modo desarrollo sin proveedor SMTP/Resend configurado: "
                    "usa el enlace temporal de recuperación mostrado abajo."
                ),
            )

        raise EmailDeliveryError(
            "No hay proveedor de correo configurado en producción. "
            "Configura RESEND_API_KEY o SMTP_HOST/SMTP_USER/SMTP_PASSWORD en Render."
        )

    def send_verification_email(
        self,
        *,
        recipient_email: str,
        recipient_name: str,
        verification_token: str,
    ) -> EmailDispatchResult:
        """Dispatch an account verification email using the configured transport."""
        verification_url = self.build_verification_url(verification_token)
        subject = f"Verifica tu correo — {self._settings.app_name}"
        safe_name = html.escape(recipient_name)
        safe_url = html.escape(verification_url, quote=True)
        hours = self._settings.email_verification_token_expire_hours

        plain_body = (
            f"Hola {recipient_name},\n\n"
            f"Gracias por registrarte en {self._settings.app_name}.\n"
            "Para activar tu cuenta y verificar tu dirección de correo electrónico, "
            f"haz clic en el siguiente enlace (válido durante {hours} horas):\n\n"
            f"{verification_url}\n\n"
            "Si no has creado esta cuenta, puedes ignorar este mensaje.\n"
        )
        html_body = f"""
        <div style="font-family: Arial, sans-serif; max-width: 560px; margin: 0 auto;">
            <h2 style="color: #0f172a;">💼 {html.escape(self._settings.app_name)}</h2>
            <p>Hola <strong>{safe_name}</strong>,</p>
            <p>
                Confirma tu dirección de correo electrónico para activar tu espacio fiscal aislado
                con protección multi-tenant (RLS):
            </p>
            <p style="margin: 24px 0;">
                <a href="{safe_url}"
                   style="background: #10b981; color: #ffffff; padding: 12px 22px;
                          text-decoration: none; border-radius: 6px; font-weight: 600;">
                    ✅ Verificar mi correo electrónico
                </a>
            </p>
            <p style="font-size: 0.9rem; color: #4b5563;">
                Este enlace expira en {hours} horas. Si el botón no funciona, copia y pega esta URL
                en tu navegador:<br/>
                <span style="word-break: break-all;">{safe_url}</span>
            </p>
        </div>
        """

        if self._settings.resend_api_key.strip():
            self._send_via_resend(recipient_email, subject, plain_body, html_body)
            return EmailDispatchResult(
                sent=True,
                provider="resend",
                verification_url=verification_url,
                detail="Correo de verificación enviado correctamente vía Resend.",
            )

        if self._settings.smtp_host.strip() and self._settings.smtp_user.strip():
            self._send_via_smtp(recipient_email, subject, plain_body, html_body)
            return EmailDispatchResult(
                sent=True,
                provider="smtp",
                verification_url=verification_url,
                detail="Correo de verificación enviado correctamente vía SMTP.",
            )

        if self._settings.app_env in {"development", "test"}:
            return EmailDispatchResult(
                sent=False,
                provider="dev-preview",
                verification_url=verification_url,
                detail=(
                    "Modo desarrollo sin proveedor SMTP/Resend configurado: "
                    "usa el enlace de verificación mostrado para probar el flujo."
                ),
            )

        raise EmailDeliveryError(
            "No hay proveedor de correo configurado en producción. "
            "Configura RESEND_API_KEY o SMTP_HOST/SMTP_USER/SMTP_PASSWORD en Render."
        )

    def send_security_alert_email(
        self,
        *,
        recipient_email: str,
        recipient_name: str,
        event_title: str,
        event_detail: str,
    ) -> EmailDispatchResult:
        """Best-effort security alert email (password change, 2FA toggle). Never raises."""
        subject = f"Aviso de seguridad: {event_title} — {self._settings.app_name}"
        safe_name = html.escape(recipient_name)
        safe_title = html.escape(event_title)
        safe_detail = html.escape(event_detail)
        app_url = html.escape(self._settings.app_base_url.rstrip("/"), quote=True)
        plain_body = (
            f"Hola {recipient_name},\n\n"
            f"Te confirmamos una acción de seguridad en tu cuenta de {self._settings.app_name}:\n"
            f"- Evento: {event_title}\n"
            f"- Detalle: {event_detail}\n\n"
            "Si no reconoces esta acción, entra inmediatamente en Seguridad y pulsa "
            f"«Cerrar todas las sesiones activas»:\n{self._settings.app_base_url.rstrip('/')}\n"
        )
        html_body = (
            f'<div style="font-family:Inter,Arial,sans-serif;max-width:540px;'
            f'margin:0 auto;color:#111827;">'
            f'<h2 style="color:#059669;">🛡️ {safe_title}</h2>'
            f"<p>Hola <strong>{safe_name}</strong>,</p>"
            f"<p>{safe_detail}</p>"
            f'<p style="font-size:0.86rem;color:#4b5563;">Si no reconoces esta acción, '
            f'entra en <a href="{app_url}" style="color:#059669;font-weight:700;">'
            f"Seguridad</a> y revoca todas las sesiones activas.</p>"
            f"</div>"
        )
        try:
            if self._settings.resend_api_key.strip():
                self._send_via_resend(recipient_email, subject, plain_body, html_body)
                return EmailDispatchResult(
                    sent=True,
                    provider="resend",
                    verification_url="",
                    detail="Alerta de seguridad enviada vía Resend.",
                )
            if self._settings.smtp_host.strip() and self._settings.smtp_user.strip():
                self._send_via_smtp(recipient_email, subject, plain_body, html_body)
                return EmailDispatchResult(
                    sent=True,
                    provider="smtp",
                    verification_url="",
                    detail="Alerta de seguridad enviada vía SMTP.",
                )
        except EmailDeliveryError:
            return EmailDispatchResult(
                sent=False,
                provider="error",
                verification_url="",
                detail="No se pudo entregar el aviso de seguridad.",
            )
        return EmailDispatchResult(
            sent=False,
            provider="dev-preview",
            verification_url="",
            detail="Sin proveedor de correo configurado en este entorno.",
        )

    def _send_via_resend(
        self,
        recipient_email: str,
        subject: str,
        plain_body: str,
        html_body: str,
    ) -> None:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {self._settings.resend_api_key.strip()}",
                "Content-Type": "application/json",
            },
            json={
                "from": self._settings.email_from,
                "to": [recipient_email],
                "subject": subject,
                "text": plain_body,
                "html": html_body,
            },
            timeout=10.0,
        )
        if response.status_code >= 400:
            raise EmailDeliveryError(
                f"Error enviando correo vía Resend ({response.status_code}): {response.text}"
            )

    def _send_via_smtp(
        self,
        recipient_email: str,
        subject: str,
        plain_body: str,
        html_body: str,
    ) -> None:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self._settings.email_from
        msg["To"] = recipient_email
        msg.set_content(plain_body)
        msg.add_alternative(html_body, subtype="html")

        try:
            with smtplib.SMTP(
                self._settings.smtp_host.strip(),
                self._settings.smtp_port,
                timeout=10.0,
            ) as server:
                server.starttls()
                server.login(self._settings.smtp_user.strip(), self._settings.smtp_password)
                server.send_message(msg)
        except Exception as exc:
            raise EmailDeliveryError(f"Error enviando correo vía SMTP: {exc}") from exc
