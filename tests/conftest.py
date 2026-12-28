import os
import secrets

import pytest
from fastapi.testclient import TestClient
from statdesk.api import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path/"desk.sqlite3")


@pytest.fixture
def client(app):
    with TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        yield c


@pytest.fixture
def users(client):
    entries = {}
    for role in ["admin","analyst","reviewer"]:
        creds = {"name":role, "password":secrets.token_urlsafe(22)}
        if role=="admin":
            resp = client.post("/api/setup",json=creds)
        else:
            resp = client.post("/api/accounts",json={**creds, "role":role})
        assert resp.status_code==200
        entries[role] = creds
    return entries


def require_live_sas():
    if os.getenv("STATDESK_TEST_SAS") != "1":
        pytest.skip("Set STATDESK_TEST_SAS=1 to run licensed local SAS 9.4 integration tests")
