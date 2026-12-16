import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def _isolated_audit_log(tmp_path, monkeypatch):
    """Tests never write to the real data/audit.jsonl."""
    from app.core import config
    monkeypatch.setattr(config, "AUDIT_LOG", tmp_path / "audit.jsonl")