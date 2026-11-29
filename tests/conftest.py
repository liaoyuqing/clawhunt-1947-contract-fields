from __future__ import annotations

import itertools
import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import Base, build_engine, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import (  # noqa: E402
    DEMO_ORG_ID,
    DEMO_SITE_ID,
    DEMO_USCC,
    OTHER_ORG_ID,
    seed_demo,
)

REVIEWER_TOKEN = "dev-reviewer-token"
VIEWER_TOKEN = "dev-readonly-token"
OTHER_ORG_TOKEN = "dev-other-org-token"

_counter = itertools.count(1)


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    """每个用例一个独立 SQLite 文件 + 独立 app 实例，用例之间互不污染。"""
    db_path = tmp_path / f"case_{next(_counter)}.db"
    url = f"sqlite+pysqlite:///{db_path.as_posix()}"
    engine = build_engine(url)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    Base.metadata.create_all(bind=engine)

    app = create_app()

    def _override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db

    with TestingSession() as session:
        contract = seed_demo(session)
        contract_id = contract.id
        field_keys = [field.field_key for field in contract.fields]

    with TestingSession() as session:
        confirmed_id = session.execute(
            __import__("sqlalchemy").text("SELECT id FROM doc_contract WHERE status='confirmed' LIMIT 1")
        ).scalar_one()

    client = TestClient(app)
    yield {
        "app": app,
        "client": client,
        "session_factory": TestingSession,
        "engine": engine,
        "contract_id": contract_id,
        "confirmed_contract_id": confirmed_id,
        "field_keys": field_keys,
        "org_id": DEMO_ORG_ID,
        "site_id": DEMO_SITE_ID,
        "demo_uscc": DEMO_USCC,
        "other_org_id": OTHER_ORG_ID,
    }
    engine.dispose()


@pytest.fixture()
def client(app_env):
    return app_env["client"]


@pytest.fixture()
def contract_id(app_env):
    return app_env["contract_id"]


@pytest.fixture()
def auth():
    return {"Authorization": f"Bearer {REVIEWER_TOKEN}"}


@pytest.fixture()
def viewer_auth():
    return {"Authorization": f"Bearer {VIEWER_TOKEN}"}


@pytest.fixture()
def other_org_auth():
    return {"Authorization": f"Bearer {OTHER_ORG_TOKEN}"}


def fields_url(contract_id: str) -> str:
    return f"/api/doc/contracts/{contract_id}/fields"


def field_url(contract_id: str, key: str) -> str:
    return f"/api/doc/contracts/{contract_id}/fields/{key}"


def find_field(payload: dict, key: str) -> dict:
    for item in payload["fields"]:
        if item["key"] == key:
            return item
    raise AssertionError(f"field {key} not in response")
