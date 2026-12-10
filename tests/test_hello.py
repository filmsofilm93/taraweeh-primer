def test_health(client):
    assert client.get("/healthz").get_json() == {"ok": True}


def test_home_answers(client):
    assert client.get("/").status_code == 200
