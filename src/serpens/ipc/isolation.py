import base64
import binascii
import json
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class IsolationChannel:
    def __init__(self, session: str, window: str, key: bytes | None = None):
        self.session = session
        self.window = window
        self.key = secrets.token_bytes(32) if key is None else key
        self._last_sequence = 0

    def open(self, envelope: dict) -> dict:
        sequence = envelope.get("seq")
        if (
            envelope.get("type") != "sealed"
            or envelope.get("session") != self.session
            or type(sequence) is not int
            or not self._last_sequence < sequence < 2**32
        ):
            raise ValueError("Invalid Isolation envelope")
        aad = json.dumps(
            [1, self.window, self.session, "up", sequence], separators=(",", ":")
        ).encode()
        try:
            ciphertext = base64.b64decode(envelope["ciphertext"], validate=True)
            content = AESGCM(self.key).decrypt(sequence.to_bytes(12, "big"), ciphertext, aad)
            request = json.loads(content)
        except (KeyError, TypeError, binascii.Error, InvalidTag, ValueError) as error:
            raise ValueError("Invalid Isolation payload") from error
        self._last_sequence = sequence
        if not isinstance(request, dict):
            raise ValueError("Expected an Isolation request object")
        return request
