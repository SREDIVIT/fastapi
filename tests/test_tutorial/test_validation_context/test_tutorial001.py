from fastapi.testclient import TestClient

from docs_src.validation_context import tutorial001


def test_validation_context():
    client = TestClient(tutorial001.app)

    response = client.post(
        "/items/",
        headers={"x-tenant": "acme"},
        json={"name": "acme-item"},
    )
    assert response.status_code == 200
    assert response.json() == {"name": "acme-item"}

    response = client.post(
        "/items/",
        headers={"x-tenant": "acme"},
        json={"name": "other-item"},
    )
    assert response.status_code == 422
