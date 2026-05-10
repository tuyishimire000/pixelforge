"""Ed25519 signature verification using PyNaCl."""
import base64

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey


def verify_ed25519_signature(public_key_b64: str, message: bytes, signature_b64: str) -> bool:
    """Verify an Ed25519 signature.

    Args:
        public_key_b64: Base64-encoded 32-byte Ed25519 public key.
        message: The original message bytes that were signed.
        signature_b64: Base64-encoded 64-byte Ed25519 signature.

    Returns:
        True if the signature is valid, False otherwise.
    """
    try:
        public_key_bytes = base64.b64decode(public_key_b64)
        signature_bytes = base64.b64decode(signature_b64)
        verify_key = VerifyKey(public_key_bytes)
        verify_key.verify(message, signature_bytes)
        return True
    except (BadSignatureError, Exception):
        return False
