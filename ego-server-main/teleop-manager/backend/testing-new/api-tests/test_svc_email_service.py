"""Unit tests for api.services.email_service — EmailService, helpers."""

from unittest.mock import MagicMock

import resend.exceptions

from core.integrations.email import (
    EmailService,
    _email_shell,
    _button,
    SENDER,
    _PINK,
)


# ---------------------------------------------------------------------------
# HTML helper tests
# ---------------------------------------------------------------------------


class TestEmailShell:
    """Tests for the _email_shell HTML wrapper."""

    def test_wraps_body_in_html(self):
        result = _email_shell("Title", "<p>body</p>")
        assert "<!DOCTYPE html>" in result
        assert "Title" in result
        assert "<p>body</p>" in result

    def test_contains_logo_svg(self):
        result = _email_shell("T", "<p>b</p>")
        assert "<svg" in result

    def test_contains_footer(self):
        result = _email_shell("T", "<p>b</p>")
        assert "Verlet Robotics" in result


class TestButton:
    """Tests for the _button helper."""

    def test_generates_link(self):
        result = _button("https://example.com", "Click")
        assert 'href="https://example.com"' in result
        assert "Click" in result

    def test_styled_pink(self):
        result = _button("https://example.com", "Go")
        assert _PINK in result


# ---------------------------------------------------------------------------
# EmailService._send tests
# ---------------------------------------------------------------------------


class TestEmailServiceSend:
    """Tests for the _send method with mocked Resend."""

    def test_no_api_key_returns_false(self, monkeypatch):
        """Missing API key causes _send to return False without calling Resend."""
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "")
        monkeypatch.setattr("core.integrations.email.resend.api_key", None)
        svc = EmailService()
        result = svc._send("to@test.com", "subj", "<p>hi</p>")
        assert result is False

    def test_success_returns_true(self, monkeypatch):
        """Successful send returns True and calls Resend with correct params."""
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        result = svc._send("to@test.com", "subj", "<p>hi</p>")
        assert result is True
        mock_send.assert_called_once()
        params = mock_send.call_args[0][0]
        assert params["from"] == SENDER
        assert params["to"] == ["to@test.com"]
        assert params["subject"] == "subj"
        assert params["html"] == "<p>hi</p>"

    def test_resend_error_returns_false(self, monkeypatch):
        """ResendError during send returns False."""
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr(
            "core.integrations.email.resend.Emails.send",
            MagicMock(side_effect=resend.exceptions.ResendError(
                code=422,
                error_type="validation_error",
                message="fail",
                suggested_action="check params",
            )),
        )
        svc = EmailService()
        result = svc._send("to@test.com", "subj", "<p>hi</p>")
        assert result is False

    def test_unexpected_error_returns_false(self, monkeypatch):
        """Unexpected RuntimeError during send returns False."""
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr(
            "core.integrations.email.resend.Emails.send",
            MagicMock(side_effect=RuntimeError("boom")),
        )
        svc = EmailService()
        result = svc._send("to@test.com", "subj", "<p>hi</p>")
        assert result is False


# ---------------------------------------------------------------------------
# Email method tests — each verifies HTML construction and Resend call
# ---------------------------------------------------------------------------


class TestSendInviteEmail:
    """Tests for send_invite_email."""

    async def test_constructs_correct_email(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        monkeypatch.setattr("core.integrations.email.settings.invite_token_expire_hours", 48)
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        result = await svc.send_invite_email("user@test.com", "Admin", "operator", "tok123")
        assert result is True
        params = mock_send.call_args[0][0]
        assert params["to"] == ["user@test.com"]
        assert "operator" in params["subject"].lower() or "Operator" in params["subject"]

    async def test_html_contains_invite_link(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        monkeypatch.setattr("core.integrations.email.settings.invite_token_expire_hours", 48)
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        await svc.send_invite_email("user@test.com", "Admin", "operator", "tok123")
        html = mock_send.call_args[0][0]["html"]
        assert "https://app.test.com/invite/tok123" in html

    async def test_html_contains_inviter_name(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        monkeypatch.setattr("core.integrations.email.settings.invite_token_expire_hours", 48)
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        await svc.send_invite_email("user@test.com", "Admin", "operator", "tok123")
        html = mock_send.call_args[0][0]["html"]
        assert "Admin" in html


class TestSendPasswordResetEmail:
    """Tests for send_password_reset_email."""

    async def test_constructs_reset_email(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        monkeypatch.setattr("core.integrations.email.settings.reset_token_expire_hours", 24)
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        result = await svc.send_password_reset_email("user@test.com", "reset-tok-abc")
        assert result is True
        html = mock_send.call_args[0][0]["html"]
        assert "https://app.test.com/reset-password/reset-tok-abc" in html
        assert "Reset" in mock_send.call_args[0][0]["subject"]

    async def test_html_contains_expiry_hours(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        monkeypatch.setattr("core.integrations.email.settings.reset_token_expire_hours", 24)
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        await svc.send_password_reset_email("user@test.com", "tok")
        html = mock_send.call_args[0][0]["html"]
        assert "24" in html


class TestSendApprovalEmail:
    """Tests for send_approval_email."""

    async def test_constructs_approval_email(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        result = await svc.send_approval_email("user@test.com", "Jane Doe")
        assert result is True
        params = mock_send.call_args[0][0]
        assert "Jane Doe" in params["html"]
        assert "Approved" in params["subject"]

    async def test_html_contains_login_link(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        await svc.send_approval_email("user@test.com", "Jane Doe")
        html = mock_send.call_args[0][0]["html"]
        assert "https://app.test.com/login" in html


class TestSendRejectionEmail:
    """Tests for send_rejection_email."""

    async def test_constructs_rejection_email(self, monkeypatch):
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        result = await svc.send_rejection_email("user@test.com", "John Smith")
        assert result is True
        params = mock_send.call_args[0][0]
        assert "John Smith" in params["html"]
        assert "Registration Update" in params["subject"]

    async def test_no_login_button(self, monkeypatch):
        """Rejection email does NOT contain a login button href."""
        monkeypatch.setattr("core.integrations.email.settings.resend_api_key", "test-key")
        monkeypatch.setattr("core.integrations.email.settings.app_url", "https://app.test.com")
        mock_send = MagicMock(return_value={"id": "test-id"})
        monkeypatch.setattr("core.integrations.email.resend.Emails.send", mock_send)
        svc = EmailService()
        await svc.send_rejection_email("user@test.com", "John Smith")
        html = mock_send.call_args[0][0]["html"]
        # Rejection should not have a login link
        assert "https://app.test.com/login" not in html
