import base64
import os
import secrets
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
TEST_DB_PATH = PROJECT_ROOT / "data" / "test_juriscan.db"
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["APP_ENV"] = "test"
os.environ["ALLOW_DEMO_USER"] = "true"
os.environ["SECRET_KEY"] = "test-only-secret-key-that-is-long-enough-1234567890"
os.environ["DOCUMENT_ENCRYPTION_ACTIVE_KEY_ID"] = "v1"
_TEST_DOCUMENT_KEY = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
os.environ["DOCUMENT_ENCRYPTION_KEYS"] = f'{{"v1":"{_TEST_DOCUMENT_KEY}"}}'
# The whole suite shares one TestClient (one source IP). Disable the auth and
# invitation rate limiters globally; tests/test_rate_limit.py re-enables them.
os.environ["AUTH_RATE_LIMIT_MAX_REQUESTS"] = "0"
os.environ["COMPANY_INVITATION_RATE_LIMIT_MAX_REQUESTS"] = "0"
# Keep the general suite independent of whatever checkpoints exist under
# models/. tests/test_ml_inference.py switches ML on explicitly.
os.environ["ML_ANALYSIS_MODE"] = "off"

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="session", autouse=True)
def _temp_data_dir(tmp_path_factory):
    """Redirect uploads to a temporary directory so tests never write into the
    real development ``data/uploads`` folder. Removed afterwards."""

    from app.config import settings

    original = settings.data_dir
    temp_root = tmp_path_factory.mktemp("juriscan-data")
    settings.data_dir = temp_root
    try:
        yield temp_root
    finally:
        settings.data_dir = original
        shutil.rmtree(temp_root, ignore_errors=True)


@pytest.fixture(scope="session")
def client():
    from main import app

    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture(autouse=True)
def _clean_test_database():
    from app.core.database import Base, engine
    from app.core.logging import logger

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    logger.debug("Test database reset")
    yield
    Base.metadata.drop_all(bind=engine)