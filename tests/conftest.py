import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from connector.config import Settings  # noqa: E402


@pytest.fixture
def settings(tmp_path):
    return Settings(
        exchange_url="https://mail.example.com/owa/",
        exchange_username="EXAMPLE\\someone",
        exchange_password="not-a-real-password",
        timezone="America/Boise",
        public_url="https://connector.example.com",
        connector_password="correct horse battery",
        data_dir=str(tmp_path),
        max_body_chars=40,
    )
