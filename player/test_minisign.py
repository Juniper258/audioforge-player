import importlib.util
from pathlib import Path

import pytest

import minisign

pytest.importorskip("cryptography")
TOOL = Path(__file__).resolve().parent.parent / "packaging" / "tools" / "minisign_tool.py"
spec = importlib.util.spec_from_file_location("minisign_tool", TOOL)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


@pytest.fixture
def keys(tmp_path):
    tool.keygen(tmp_path / "k.pub", tmp_path / "k.key")
    return (tmp_path / "k.pub").read_text().splitlines()[1], tmp_path / "k.key"


def test_signed_file_verifies(tmp_path, keys):
    public, secret = keys
    target = tmp_path / "a.zip"
    target.write_bytes(b"payload" * 1000)
    tool.sign(secret, target)
    assert minisign.verify_file(public, target, tmp_path / "a.zip.minisig")


def test_tampered_file_or_other_key_is_rejected(tmp_path, keys):
    public, secret = keys
    target = tmp_path / "a.zip"
    target.write_bytes(b"payload")
    tool.sign(secret, target)
    signature = tmp_path / "a.zip.minisig"
    target.write_bytes(b"payload!")
    assert not minisign.verify_file(public, target, signature)
    target.write_bytes(b"payload")
    other = tmp_path / "o"
    other.mkdir()
    tool.keygen(other / "k.pub", other / "k.key")
    assert not minisign.verify_file((other / "k.pub").read_text().splitlines()[1], target, signature)


def test_tampered_trusted_comment_or_garbage_is_rejected(tmp_path, keys):
    public, secret = keys
    target = tmp_path / "a.zip"
    target.write_bytes(b"payload")
    tool.sign(secret, target)
    signature = tmp_path / "a.zip.minisig"
    good = signature.read_text()
    signature.write_text(good.replace("file:a.zip", "file:b.zip"))
    assert not minisign.verify_file(public, target, signature)
    signature.write_text("garbage")
    assert not minisign.verify_file(public, target, signature)
    assert not minisign.verify_file(public, target, tmp_path / "missing")
    assert not minisign.verify_file("", target, signature)


def test_secret_file_is_private(tmp_path, keys):
    assert oct(keys[1].stat().st_mode & 0o777) == "0o600"
