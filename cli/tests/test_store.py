import json
import os
import stat

import pytest

from megadash import config
from megadash.store import AccountStore, InsecureStoreError

posix_only = pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")


def test_add_persist_reload(tmp_path):
    path = tmp_path / "accounts.json"
    store = AccountStore(path)
    acct = store.add("a@example.com", "pw1", "mailtm")
    assert acct.provider == "mailtm" and acct.created

    again = AccountStore(path)
    assert [a.email for a in again.accounts()] == ["a@example.com"]
    assert again.get(acct.id).password == "pw1"
    assert json.loads(path.read_text())["version"] == 1


@posix_only
def test_file_is_0600(tmp_path):
    path = tmp_path / "accounts.json"
    AccountStore(path).add("a@example.com", "pw")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@posix_only
def test_refuses_world_readable(tmp_path):
    path = tmp_path / "accounts.json"
    AccountStore(path).add("a@example.com", "pw")
    os.chmod(path, 0o644)
    with pytest.raises(InsecureStoreError):
        AccountStore(path)


def test_duplicate_and_validation(tmp_path):
    store = AccountStore(tmp_path / "a.json")
    store.add("a@example.com", "pw")
    with pytest.raises(ValueError):
        store.add("A@example.com", "pw2")
    with pytest.raises(ValueError):
        store.add("not-an-email", "pw")
    with pytest.raises(ValueError):
        store.add("b@example.com", "")
    with pytest.raises(ValueError):
        store.add("b@example.com", "pw", provider="bogus")


def test_remove(tmp_path):
    path = tmp_path / "a.json"
    store = AccountStore(path)
    a = store.add("a@example.com", "pw")
    store.add("b@example.com", "pw")
    store.remove(a.id)
    assert [x.email for x in AccountStore(path).accounts()] == ["b@example.com"]
    with pytest.raises(KeyError):
        store.remove("nope")


def test_memory_store_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("MEGADASH_HOME", str(tmp_path / "home"))
    store = AccountStore(None)
    store.add("a@example.com", "pw")
    assert not (tmp_path / "home").exists()


def test_password_not_in_repr(tmp_path):
    acct = AccountStore(None).add("a@example.com", "s3cret")
    assert "s3cret" not in repr(acct)


def test_config_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("MEGADASH_HOME", str(tmp_path / "h"))
    monkeypatch.setenv("MEGADASH_DOWNLOAD_DIR", str(tmp_path / "dl"))
    assert config.accounts_path() == tmp_path / "h" / "accounts.json"
    assert config.download_dir() == tmp_path / "dl"
    d = config.ensure_data_dir()
    assert d.is_dir()
    if os.name != "nt":
        assert stat.S_IMODE(d.stat().st_mode) == 0o700
