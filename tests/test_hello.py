from app import create_app


def test_health():
    client = create_app().test_client()
    assert client.get("/healthz").get_json() == {"ok": True}
