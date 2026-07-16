import os
import tempfile

_tmpdir = tempfile.mkdtemp(prefix="ct200_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"
os.environ["NOSQL_STORE_DIR"] = _tmpdir

import pytest  # noqa: E402

from app.database import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _init_db_once():
    init_db()
    yield
