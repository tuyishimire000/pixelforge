"""Tests for JWT and password hashing primitives in core.domains.user.auth."""
from core.domains.user.auth import (
    create_access_token,
    create_refresh_token,
    decode_access_token,
    hash_password,
    verify_password,
)


class TestPasswordHashing:
    def test_round_trip(self):
        hashed = hash_password("secret123")
        assert verify_password("secret123", hashed)

    def test_wrong_password(self):
        hashed = hash_password("correct")
        assert not verify_password("wrong", hashed)

    def test_different_salts(self):
        h1 = hash_password("same")
        h2 = hash_password("same")
        assert h1 != h2  # bcrypt uses random salt
        assert verify_password("same", h1)
        assert verify_password("same", h2)

    def test_empty_password(self):
        hashed = hash_password("")
        assert verify_password("", hashed)
        assert not verify_password("notempty", hashed)


class TestJWT:
    def test_create_and_decode(self):
        token = create_access_token("user-123", "admin")
        payload = decode_access_token(token)
        assert payload is not None
        assert payload["sub"] == "user-123"
        assert payload["role"] == "admin"
        assert "exp" in payload

    def test_session_id_included(self):
        token = create_access_token("u1", "operator", session_id="sess-42")
        payload = decode_access_token(token)
        assert payload["sid"] == "sess-42"

    def test_no_session_id(self):
        token = create_access_token("u1", "operator")
        payload = decode_access_token(token)
        assert "sid" not in payload

    def test_invalid_token_returns_none(self):
        assert decode_access_token("garbage.token.here") is None

    def test_empty_token_returns_none(self):
        assert decode_access_token("") is None

    def test_tampered_token(self):
        token = create_access_token("u1", "admin")
        # Flip a character in the payload section
        parts = token.split(".")
        parts[1] = parts[1][:-1] + ("A" if parts[1][-1] != "A" else "B")
        tampered = ".".join(parts)
        assert decode_access_token(tampered) is None


class TestRefreshToken:
    def test_format(self):
        token, expires = create_refresh_token()
        assert isinstance(token, str)
        assert len(token) == 32  # uuid4().hex
        assert expires > __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        )

    def test_uniqueness(self):
        t1, _ = create_refresh_token()
        t2, _ = create_refresh_token()
        assert t1 != t2
