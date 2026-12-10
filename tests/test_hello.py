def test_health_says_the_app_is_up_and_which_kind_of_database_it_uses(client):
    # The kind only ("sqlite" or "postgresql"): never the address, the file or a name.
    assert client.get("/healthz").get_json() == {"ok": True, "database": "sqlite"}


def test_home_answers(client):
    assert client.get("/").status_code == 200
