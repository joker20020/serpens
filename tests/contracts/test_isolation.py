import base64
import json

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
import pytest

from serpens.ipc.isolation import IsolationChannel


def test_authenticates_one_delivery_per_sequence():
    key = bytes(range(32))
    channel = IsolationChannel("s1", "w1", key)
    request = b'{"type":"hello","v":1,"session":"s1"}'
    payload = AESGCM(key).encrypt(
        bytes(11) + b"\x01", request, b'[1,"w1","s1","up",1]'
    )
    envelope = {
        "type": "sealed",
        "session": "s1",
        "seq": 1,
        "ciphertext": base64.b64encode(payload).decode(),
    }
    bad = dict(envelope, ciphertext=base64.b64encode(payload[:-1] + bytes([payload[-1] ^ 1])).decode())
    with pytest.raises(ValueError):
        channel.open(bad)
    assert channel.open(envelope) == json.loads(request)
    with pytest.raises(ValueError):
        channel.open(envelope)
    with pytest.raises(ValueError):
        IsolationChannel("s1", "another-window", key).open(envelope)
    with pytest.raises(ValueError):
        IsolationChannel("new-session", "w1", key).open(envelope)
