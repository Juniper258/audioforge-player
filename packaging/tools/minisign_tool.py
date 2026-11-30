#!/usr/bin/env python3
"""Generate minisign-compatible keys and sign files (no passphrase). Usage:
  minisign_tool.py keygen PUBLIC_FILE SECRET_FILE
  minisign_tool.py sign SECRET_FILE FILE [TRUSTED_COMMENT]"""
import base64
import hashlib
import os
import sys
import time
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

RAW = serialization.Encoding.Raw, serialization.PublicFormat.Raw


def b64(data):
    return base64.b64encode(data).decode()


def keygen(public_file, secret_file):
    private = Ed25519PrivateKey.generate()
    seed = private.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                 serialization.NoEncryption())
    public = private.public_key().public_bytes(*RAW)
    key_id = os.urandom(8)
    secret = seed + public
    checksum = hashlib.blake2b(b"Ed" + key_id + secret, digest_size=32).digest()
    body = b"Ed" + b"\0\0" + b"B2" + bytes(32) + bytes(16) + key_id + secret + checksum
    Path(public_file).write_text(f"untrusted comment: minisign public key {key_id[::-1].hex().upper()}\n"
                                 f"{b64(b'Ed' + key_id + public)}\n")
    secret_path = Path(secret_file)
    fd = os.open(secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(f"untrusted comment: minisign encrypted secret key\n{b64(body)}\n")


def load_secret(secret_file):
    body = base64.b64decode(Path(secret_file).read_text().splitlines()[1])
    key_id, secret = body[54:62], body[62:126]
    return key_id, Ed25519PrivateKey.from_private_bytes(secret[:32])


def sign(secret_file, target, comment=None):
    key_id, private = load_secret(secret_file)
    digest = hashlib.blake2b()
    with open(target, "rb") as source:
        while chunk := source.read(1 << 20):
            digest.update(chunk)
    signature = private.sign(digest.digest())
    comment = comment or f"timestamp:{int(time.time())}\tfile:{Path(target).name}"
    global_signature = private.sign(signature + comment.encode())
    Path(str(target) + ".minisig").write_text(
        f"untrusted comment: signature from minisign secret key\n{b64(b'ED' + key_id + signature)}\n"
        f"trusted comment: {comment}\n{b64(global_signature)}\n")


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    {"keygen": keygen, "sign": sign}[command](*args)
