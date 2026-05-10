"""Email service for user management notifications."""
import logging
import traceback

import resend

from core.infrastructure.config import settings

logger = logging.getLogger(__name__)

SENDER = "Verlet TeleOp <noreply@mail.verlet.co>"

# Verlet brand colors
_DARK = "#1c1c1e"
_PINK = "#d64d7a"
_LIGHT_BG = "#f4f4f6"
_MUTED = "#8e8e93"
_BORDER = "rgba(0,0,0,0.08)"

# Inline SVG logo (Verlet checkmark) — works in most email clients
_LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 500 500" width="48" height="48" style="display:block;margin:0 auto 20px auto;"><path d="M 435.417 92.005 C 439.102 91.548 442.946 91.492 446.623 92.028 C 456.638 93.754 465.69 100.693 469.807 109.999 C 475.136 121.21 473.203 135.184 465.046 144.586 C 457.024 154.063 443.491 158.131 431.672 154.343 C 414.068 180.84 394.204 205.954 373.014 229.678 C 354.432 250.343 334.66 269.899 313.742 288.194 C 303.401 297.507 292.416 306.111 281.567 314.822 C 283.386 322.561 283.273 330.469 279.838 337.786 C 274.963 348.734 263.909 356.338 251.923 356.729 C 244.228 357.046 236.593 354.406 230.612 349.613 C 211.029 361.761 190.62 372.593 169.672 382.192 C 149.558 391.409 129.028 399.065 107.512 404.255 C 95.601 407.025 82.97 409.315 70.726 409.085 C 62.341 409.079 54.062 407.678 46.367 404.334 C 39.354 401.228 33.031 396.467 29.362 389.608 C 24.813 381.578 24.252 372.293 25.48 363.281 C 27.451 349.45 33.987 336.568 41.174 324.738 C 53.615 304.732 69.407 286.658 85.669 269.682 C 97.08 257.868 109.096 246.667 121.416 235.804 C 118.656 229.283 118.603 220.966 120.84 214.261 C 123.395 206.402 129.217 199.747 136.602 196.058 C 148.034 190.409 162.326 191.546 171.977 200.06 C 182.833 209.333 186.162 225.693 179.74 238.529 C 186.586 245.79 193.804 252.708 200.688 259.93 C 212.386 272.172 224.236 284.253 236.032 296.396 C 246.457 291.069 259.755 291.764 269.224 298.717 C 281.051 289.199 292.81 279.628 304.106 269.483 C 329.36 246.914 353.06 222.541 374.652 196.441 C 388.905 179.171 402.461 161.275 414.773 142.566 C 407.684 133.313 406.532 120.225 411.748 109.76 C 416.122 100.437 425.273 93.608 435.417 92.005 Z M 132.94 253.096 C 121.226 263.614 109.528 274.253 98.672 285.654 C 88.315 296.136 78.846 307.508 69.87 319.18 C 61.576 330.425 53.19 342.907 48.429 356.098 C 46.39 362.339 44.449 369.931 46.367 376.373 C 47.633 380.772 51.09 383.811 55.177 385.588 C 62.94 389.009 72.068 388.912 80.4 388.311 C 106.67 385.525 133.167 375.846 157.299 365.299 C 178.535 355.775 199.156 344.827 219.209 333.018 C 217.693 325.603 218.277 317.973 221.468 311.044 C 202.538 291.9 183.819 272.459 165.032 253.17 C 155.487 258.106 143.546 257.169 134.456 251.762 C 133.941 252.204 133.44 252.646 132.94 253.096 Z" fill="#1c1c1e"/></svg>"""


def _email_shell(title: str, body: str) -> str:
    """Wrap email body in the Verlet-branded shell."""
    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title}</title>
</head>
<body style="margin:0;padding:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;background-color:#ffffff;color:{_DARK};">
    <div style="max-width:520px;margin:0 auto;background:#ffffff;">
        <!-- Accent bar -->
        <div style="height:4px;background:{_PINK};"></div>
        <!-- Header -->
        <div style="padding:32px 32px 24px 32px;text-align:center;">
            {_LOGO_SVG}
            <h1 style="margin:0 0 4px 0;font-size:22px;font-weight:600;color:{_DARK};letter-spacing:-0.02em;">{title}</h1>
        </div>
        <!-- Body -->
        <div style="padding:0 32px 32px 32px;">
            {body}
        </div>
        <!-- Footer -->
        <div style="padding:16px 32px;border-top:1px solid {_BORDER};text-align:center;">
            <p style="margin:0;font-size:12px;color:{_MUTED};">
                Verlet Robotics &middot; Teleop Manager
            </p>
        </div>
    </div>
</body>
</html>"""


def _button(href: str, label: str) -> str:
    """Render a CTA button in Verlet highlight pink."""
    return f"""<div style="text-align:center;margin:28px 0;">
    <a href="{href}" style="display:inline-block;background:{_PINK};color:#ffffff;padding:14px 28px;text-decoration:none;border-radius:10px;font-weight:600;font-size:15px;">{label}</a>
</div>"""


def _paragraph(text: str) -> str:
    return f'<p style="font-size:15px;line-height:1.6;margin:0 0 16px 0;color:{_DARK};">{text}</p>'


def _small(text: str) -> str:
    return f'<p style="font-size:13px;line-height:1.5;margin:12px 0 0 0;color:{_MUTED};">{text}</p>'


class EmailService:
    """Email service using Resend for user management notifications."""

    def __init__(self):
        if settings.resend_api_key:
            resend.api_key = settings.resend_api_key
            logger.info("Resend email service initialized (sender: %s)", SENDER)
        else:
            logger.warning("Resend API key not configured — emails will not be sent")

    def _send(self, to: str, subject: str, html: str) -> bool:
        """Send an email via Resend with structured error logging."""
        if not settings.resend_api_key:
            logger.warning("Email skipped (no API key): to=%s subject=%r", to, subject)
            return False

        params = {
            "from": SENDER,
            "to": [to],
            "subject": subject,
            "html": html,
        }

        try:
            response = resend.Emails.send(params)
            logger.info(
                "Email sent: to=%s subject=%r resend_id=%s",
                to, subject, getattr(response, "id", response),
            )
            return True
        except resend.exceptions.ResendError as e:
            logger.error(
                "Resend API error sending to %s: %s (subject=%r)",
                to, e, subject,
            )
            return False
        except Exception as e:
            logger.error(
                "Unexpected error sending email to %s: %s\n%s",
                to, e, traceback.format_exc(),
            )
            return False

    async def send_invite_email(self, to_email: str, inviter_name: str, role: str, token: str) -> bool:
        """Send invitation email with link to accept invitation."""
        invite_url = f"{settings.app_url}/invite/{token}"

        body = (
            _paragraph(f"<strong>{inviter_name}</strong> has invited you to join Teleop Manager as a <strong>{role.title()}</strong>.")
            + _button(invite_url, "Accept Invitation")
            + _small(f"This invitation expires in {settings.invite_token_expire_hours} hours. If you didn't expect this, you can safely ignore it.")
        )

        html = _email_shell("You're Invited", body)
        return self._send(to_email, f"You're invited to join Teleop Manager as a {role.title()}", html)

    async def send_password_reset_email(self, to_email: str, token: str) -> bool:
        """Send password reset email with reset link."""
        reset_url = f"{settings.app_url}/reset-password/{token}"

        body = (
            _paragraph("We received a request to reset your password. Click the button below to create a new one.")
            + _button(reset_url, "Reset Password")
            + _small(f"This link expires in {settings.reset_token_expire_hours} hours. If you didn't request this, you can safely ignore it.")
        )

        html = _email_shell("Reset Your Password", body)
        return self._send(to_email, "Reset Your Teleop Manager Password", html)

    async def send_approval_email(self, to_email: str, display_name: str) -> bool:
        """Send approval notification email."""
        login_url = f"{settings.app_url}/login"

        body = (
            _paragraph(f"Hi <strong>{display_name}</strong> — your account has been approved and is now active.")
            + _paragraph("You can log in and start using the platform.")
            + _button(login_url, "Log In")
        )

        html = _email_shell("Account Approved", body)
        return self._send(to_email, "Welcome to Teleop Manager — Account Approved", html)

    async def send_rejection_email(self, to_email: str, display_name: str) -> bool:
        """Send rejection notification email."""
        body = (
            _paragraph(f"Hi <strong>{display_name}</strong>,")
            + _paragraph("Thank you for your interest in Teleop Manager. Unfortunately, your registration has not been approved at this time.")
            + _small("If you believe this is an error, please contact your system administrator.")
        )

        html = _email_shell("Registration Update", body)
        return self._send(to_email, "Teleop Manager — Registration Update", html)


# Singleton instance
email_service = EmailService()
