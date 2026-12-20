"""The message format used between the dog and the brain (one TCP connection).

Every message is: 1 byte kind + 4 byte length + payload.
  J  JSON text       commands (brain -> dog) and status/events (dog -> brain)
  V  one JPEG image  camera frame (dog -> brain)
  A  raw audio       microphone, 16 kHz mono 16-bit (dog -> brain)
  W  a WAV file      speech to play on the dog's speaker (brain -> dog)
"""
import json
import struct

PORT = 8765
HEADER = struct.Struct(">cI")
MAX_PAYLOAD = 8 * 1024 * 1024


def pack(kind, payload):
    if isinstance(payload, (dict, list)):
        payload = json.dumps(payload).encode()
    return HEADER.pack(kind.encode(), len(payload)) + payload


def read_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("connection closed")
        buf += chunk
    return bytes(buf)


def read_message(sock):
    """Returns (kind, payload). JSON payloads come back already decoded."""
    kind, length = HEADER.unpack(read_exact(sock, HEADER.size))
    if length > MAX_PAYLOAD:
        raise ConnectionError("message too large")
    payload = read_exact(sock, length) if length else b""
    kind = kind.decode("latin-1")
    if kind == "J":
        payload = json.loads(payload.decode())
    return kind, payload
