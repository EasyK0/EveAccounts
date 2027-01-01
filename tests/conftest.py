import pytest

from evekonta.crypto import Vault, derive_key, new_salt
from evekonta.storage import Db


@pytest.fixture
def vault():
    salt = new_salt()
    key = derive_key("tajne", salt)
    return Vault(key, use_dpapi=False)


@pytest.fixture
def db():
    d = Db(":memory:")
    yield d
    d.close()
