"""Ed25519 sign/verify round-trip and tamper detection tests."""
import base64

from nacl.signing import SigningKey

from core.integrations.crypto import verify_ed25519_signature


def test_sign_verify_roundtrip():
    signing_key = SigningKey.generate()
    verify_key = signing_key.verify_key
    pub_b64 = base64.b64encode(bytes(verify_key)).decode()

    message = b"Hello, station identity!"
    signed = signing_key.sign(message)
    sig_b64 = base64.b64encode(signed.signature).decode()

    assert verify_ed25519_signature(pub_b64, message, sig_b64) is True


def test_tampered_message_rejected():
    signing_key = SigningKey.generate()
    verify_key = signing_key.verify_key
    pub_b64 = base64.b64encode(bytes(verify_key)).decode()

    message = b"Original message"
    signed = signing_key.sign(message)
    sig_b64 = base64.b64encode(signed.signature).decode()

    tampered = b"Tampered message"
    assert verify_ed25519_signature(pub_b64, tampered, sig_b64) is False


def test_wrong_key_rejected():
    signing_key = SigningKey.generate()
    wrong_key = SigningKey.generate()
    wrong_pub_b64 = base64.b64encode(bytes(wrong_key.verify_key)).decode()

    message = b"Test message"
    signed = signing_key.sign(message)
    sig_b64 = base64.b64encode(signed.signature).decode()

    assert verify_ed25519_signature(wrong_pub_b64, message, sig_b64) is False


def test_invalid_base64_returns_false():
    assert verify_ed25519_signature("not-base64!!!", b"test", "also-not-base64!!!") is False


def test_empty_message():
    signing_key = SigningKey.generate()
    verify_key = signing_key.verify_key
    pub_b64 = base64.b64encode(bytes(verify_key)).decode()

    message = b""
    signed = signing_key.sign(message)
    sig_b64 = base64.b64encode(signed.signature).decode()

    assert verify_ed25519_signature(pub_b64, message, sig_b64) is True
