import base64
import hashlib

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
I = pow(2, (P - 1) // 4, P)
BASE_Y = 4 * pow(5, P - 2, P) % P


def _recover_x(y, sign):
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P:
        x = x * I % P
    if (x * x - x2) % P:
        return None
    return P - x if x & 1 != sign else x


BASE = (_recover_x(BASE_Y, 0), BASE_Y, 1, _recover_x(BASE_Y, 0) * BASE_Y % P)


def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    aa, bb = (y1 - x1) * (y2 - x2) % P, (y1 + x1) * (y2 + x2) % P
    cc, dd = 2 * t1 * t2 * D % P, 2 * z1 * z2 % P
    e, f, g, h = bb - aa, dd - cc, dd + cc, bb + aa
    return e * f % P, g * h % P, f * g % P, e * h % P


def _multiply(scalar, point):
    result = (0, 1, 1, 0)
    while scalar:
        if scalar & 1:
            result = _add(result, point)
        point = _add(point, point)
        scalar >>= 1
    return result


def _decode(data):
    value = int.from_bytes(data, "little")
    y, sign = value & ((1 << 255) - 1), value >> 255
    if y >= P:
        return None
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % P)


def _same(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


def ed25519_verify(public, message, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    point, r_point = _decode(public), _decode(signature[:32])
    s = int.from_bytes(signature[32:], "little")
    if point is None or r_point is None or s >= L:
        return False
    k = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % L
    return _same(_multiply(s, BASE), _add(r_point, _multiply(k, point)))


def parse_public_key(text):
    raw = base64.b64decode(text.strip().splitlines()[-1], validate=True)
    if len(raw) != 42 or raw[:2] != b"Ed":
        raise ValueError("Invalid public key")
    return raw[2:10], raw[10:]


def parse_signature(text):
    lines = text.splitlines()
    if len(lines) < 4 or not lines[2].startswith("trusted comment: "):
        raise ValueError("Invalid signature file")
    raw = base64.b64decode(lines[1], validate=True)
    if len(raw) != 74 or raw[:2] not in (b"Ed", b"ED"):
        raise ValueError("Invalid signature")
    return raw[:2], raw[2:10], raw[10:], lines[2][len("trusted comment: "):], base64.b64decode(lines[3], validate=True)


def file_digest(path):
    digest = hashlib.blake2b()
    with open(path, "rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.digest()


def verify_file(public_key, path, signature_path):
    try:
        key_id, key = parse_public_key(public_key)
        with open(signature_path, encoding="utf-8") as handle:
            text = handle.read(8192)
        algorithm, signer, signature, comment, global_signature = parse_signature(text)
        if signer != key_id or algorithm != b"ED":
            return False
        return (ed25519_verify(key, file_digest(path), signature)
                and ed25519_verify(key, signature + comment.encode("utf-8"), global_signature))
    except (OSError, ValueError, IndexError):
        return False
