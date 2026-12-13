from typing import Annotated

import pytest
from fastapi import APIRouter, Body, Depends, FastAPI, Query, WebSocket, routing
from fastapi.routing import APIWebSocketRoute, APIRoute
from fastapi.testclient import TestClient
from pydantic import AfterValidator, BaseModel, ValidationInfo, field_validator


def validate_context(value: str, info: ValidationInfo) -> str:
    expected = (info.context or {}).get("expected")
    if value != expected:
        raise ValueError("Value does not match validation context")
    return value


ContextualValue = Annotated[str, AfterValidator(validate_context)]


class Payload(BaseModel):
    value: ContextualValue


def test_context_is_shared_across_request_body_and_dependencies():
    callback_calls = []

    def get_validation_context(connection):
        callback_calls.append(connection)
        return {"expected": connection.headers["x-expected"]}

    def get_query_value(value: ContextualValue = Query()):
        return value

    app = FastAPI(validation_context=get_validation_context)

    @app.post("/")
    def endpoint(
        payload: Payload,
        query_value: str = Depends(get_query_value),
    ):
        return {"body": payload.value, "query": query_value}

    response = TestClient(app).post(
        "/?value=expected",
        headers={"x-expected": "expected"},
        json={"value": "expected"},
    )

    assert response.status_code == 200
    assert response.json() == {"body": "expected", "query": "expected"}
    assert len(callback_calls) == 1


@pytest.mark.parametrize(
    "query_value,body_value,expected_location",
    [
        ("unexpected", "expected", ["query", "value"]),
        ("expected", "unexpected", ["body", "value"]),
    ],
)
def test_context_validation_errors(query_value, body_value, expected_location):
    def get_validation_context(connection):
        return {"expected": connection.headers["x-expected"]}

    app = FastAPI(validation_context=get_validation_context)

    @app.post("/")
    def endpoint(value: ContextualValue = Query(), payload: Payload = Body()):
        return {"value": value, "payload": payload.value}

    response = TestClient(app).post(
        f"/?value={query_value}",
        headers={"x-expected": "expected"},
        json={"value": body_value},
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == expected_location


def test_context_inherits_from_app_and_router_and_can_be_overridden():
    def context(expected):
        return lambda _: {"expected": expected}

    app = FastAPI(validation_context=context("app"))
    router = APIRouter(validation_context=context("router"))
    child_router = APIRouter(validation_context=context("child"))

    @app.get("/app")
    def app_endpoint(value: ContextualValue):
        return value

    @router.get("/router")
    def router_endpoint(value: ContextualValue):
        return value

    @child_router.get("/child")
    def child_endpoint(value: ContextualValue):
        return value

    router.include_router(child_router)
    app.include_router(router)

    client = TestClient(app)
    assert client.get("/app", params={"value": "app"}).json() == "app"
    assert client.get("/router", params={"value": "router"}).json() == "router"
    assert client.get("/child", params={"value": "child"}).json() == "child"


def test_falsey_router_context_overrides_parent_context():
    class FalseyContext:
        def __bool__(self):
            return False

        def __call__(self, _):
            return {"expected": "child"}

    app = FastAPI(validation_context=lambda _: {"expected": "app"})
    parent_router = APIRouter(validation_context=lambda _: {"expected": "parent"})
    child_router = APIRouter(validation_context=FalseyContext())

    @parent_router.get("/parent")
    def parent_endpoint(value: ContextualValue):
        return value

    @child_router.get("/child")
    def child_endpoint(value: ContextualValue):
        return value

    parent_router.include_router(child_router)
    app.include_router(parent_router)

    client = TestClient(app)
    assert client.get("/parent", params={"value": "parent"}).json() == "parent"
    assert client.get("/child", params={"value": "child"}).json() == "child"


def test_custom_route_without_validation_context_keyword():
    class LegacyRoute(APIRoute):
        def __init__(self, path, endpoint, **kwargs):
            if "validation_context" in kwargs:
                raise TypeError("unexpected validation_context argument")
            super().__init__(path, endpoint, **kwargs)

    router = APIRouter(
        route_class=LegacyRoute,
        validation_context=lambda _: {"expected": "custom"},
    )

    @router.get("/")
    def endpoint(value: ContextualValue):
        return value

    app = FastAPI()
    app.include_router(router)

    response = TestClient(app).get("/", params={"value": "custom"})
    assert response.status_code == 200
    assert response.json() == "custom"


def test_custom_route_app_wrapper_is_preserved_with_validation_context():
    class WrappedRoute(APIRoute):
        def __init__(self, path, endpoint, **kwargs):
            super().__init__(path, endpoint, **kwargs)
            route_app = self.app

            async def wrapped_app(scope, receive, send):
                async def send_with_header(message):
                    if message["type"] == "http.response.start":
                        message = {
                            **message,
                            "headers": [
                                *message["headers"],
                                (b"x-custom-route", b"wrapped"),
                            ],
                        }
                    await send(message)

                await route_app(scope, receive, send_with_header)

            self.app = wrapped_app

    app = FastAPI(validation_context=lambda _: {"expected": "app"})
    parent_router = APIRouter(validation_context=lambda _: {"expected": "parent"})
    router = APIRouter(
        route_class=WrappedRoute,
        validation_context=lambda _: {"expected": "custom"},
    )

    @router.get("/")
    def endpoint(value: ContextualValue):
        return value

    parent_router.include_router(router)
    app.include_router(parent_router)

    response = TestClient(app).get("/", params={"value": "custom"})
    assert response.status_code == 200
    assert response.json() == "custom"
    assert response.headers["x-custom-route"] == "wrapped"


def test_legacy_websocket_route_without_validation_context_keyword(monkeypatch):
    class LegacyWebSocketRoute(APIWebSocketRoute):
        def __init__(
            self,
            path,
            endpoint,
            *,
            name=None,
            dependencies=None,
            dependency_overrides_provider=None,
        ):
            super().__init__(
                path,
                endpoint,
                name=name,
                dependencies=dependencies,
                dependency_overrides_provider=dependency_overrides_provider,
            )

    monkeypatch.setattr(routing, "APIWebSocketRoute", LegacyWebSocketRoute)
    app = FastAPI()
    router = APIRouter(validation_context=lambda _: {"expected": "expected"})

    @router.websocket("/{value}")
    async def websocket_endpoint(websocket: WebSocket, value: ContextualValue):
        await websocket.accept()
        await websocket.send_text(value)
        await websocket.close()

    app.include_router(router)

    with TestClient(app).websocket_connect("/expected") as websocket:
        assert websocket.receive_text() == "expected"


def test_context_is_available_for_websocket_validation():
    callback_calls = []

    def get_validation_context(connection):
        callback_calls.append(connection)
        return {"expected": connection.headers["x-expected"]}

    app = FastAPI(validation_context=get_validation_context)

    @app.websocket("/{value}")
    async def websocket_endpoint(websocket: WebSocket, value: ContextualValue):
        await websocket.accept()
        await websocket.send_text(value)
        await websocket.close()

    with TestClient(app).websocket_connect(
        "/expected", headers={"x-expected": "expected"}
    ) as websocket:
        assert websocket.receive_text() == "expected"

    assert len(callback_calls) == 1


def test_context_applies_to_preconstructed_http_routes():
    def endpoint(value: ContextualValue):
        return value

    route = APIRoute("/", endpoint)
    route_with_context = APIRoute(
        "/explicit",
        endpoint,
        validation_context=lambda _: {"expected": "explicit"},
    )
    app = FastAPI(
        routes=[route, route_with_context],
        validation_context=lambda _: {"expected": "router"},
    )

    client = TestClient(app)
    response = client.get("/", params={"value": "router"})
    assert response.status_code == 200
    assert response.json() == "router"
    response = client.get("/explicit", params={"value": "explicit"})
    assert response.status_code == 200
    assert response.json() == "explicit"


def test_context_applies_to_preconstructed_websocket_routes():
    async def endpoint(websocket: WebSocket, value: ContextualValue):
        await websocket.accept()
        await websocket.send_text(value)
        await websocket.close()

    route = APIWebSocketRoute("/{value}", endpoint)
    route_with_context = APIWebSocketRoute(
        "/explicit/{value}",
        endpoint,
        validation_context=lambda _: {"expected": "explicit"},
    )
    app = FastAPI(
        routes=[route, route_with_context],
        validation_context=lambda _: {"expected": "router"},
    )

    with TestClient(app) as client:
        with client.websocket_connect("/router") as websocket:
            assert websocket.receive_text() == "router"
        with client.websocket_connect("/explicit/explicit") as websocket:
            assert websocket.receive_text() == "explicit"


def test_request_validation_context_is_not_used_for_response_validation():
    class ResponseModel(BaseModel):
        value: str

        @field_validator("value")
        @classmethod
        def context_is_not_set(cls, value, info: ValidationInfo):
            assert info.context is None
            return value

    app = FastAPI(validation_context=lambda _: {"expected": "request"})

    @app.get("/", response_model=ResponseModel)
    def endpoint():
        return {"value": "response"}

    response = TestClient(app).get("/")
    assert response.status_code == 200
    assert response.json() == {"value": "response"}


def test_context_is_none_when_not_configured():
    class ContextOptionalModel(BaseModel):
        value: str

        @field_validator("value")
        @classmethod
        def context_is_none(cls, value, info: ValidationInfo):
            assert info.context is None
            return value

    app = FastAPI()

    @app.post("/")
    def endpoint(payload: ContextOptionalModel):
        return payload

    response = TestClient(app).post("/", json={"value": "unchanged"})
    assert response.status_code == 200
    assert response.json() == {"value": "unchanged"}
