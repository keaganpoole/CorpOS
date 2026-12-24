from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import demo_preparation
from backend.authorization import Tenant


class _PeopleUpdate:
    def __init__(self, rows, values):
        self.rows = rows
        self.values = values
        self.filters = {}

    def eq(self, field, value):
        self.filters[field] = value
        return self

    def in_(self, field, values):
        self.filters[field] = set(values)
        return self

    def execute(self):
        ids = self.filters["id"]
        assert self.filters["business_id"] == 22
        updated = [row for row in self.rows if row["id"] in ids]
        assert len(updated) == len(ids)
        for row in updated:
            row.update(self.values)
        return type("Result", (), {"data": updated})()


class _FakeStore:
    def __init__(self, people):
        self.people = people
        self.calls_started = 0

    def table(self, name):
        assert name == "people"
        return type("People", (), {"update": lambda _self, values: _PeopleUpdate(self.people, values)})()

    def rpc(self, name, args):
        assert name == "nodemere_demo_outbound_destination"
        assert args["workspace"] == 22 and args["epoch"] == 3
        if args["op"] == "save":
            self.confirmed = True
        payload = {"enabled": True, "complete": bool(getattr(self, "confirmed", False))}
        return type("Query", (), {"execute": lambda _self: type("Result", (), {"data": payload})()})()


def test_destination_endpoint_updates_only_exact_demo_people_ids_without_calling(monkeypatch):
    people = [{"id": value, "business_id": 22, "phone": f"+1207555{value:04d}"} for value in range(1, 201)]
    store = _FakeStore(people)
    monkeypatch.setattr(demo_preparation, "session", lambda: Tenant(
        actor_id="rep", business_id=22, owner_id="owner", is_demo=True, demo_generation=3))
    monkeypatch.setattr(demo_preparation, "prepared_demo_people", lambda _store, _user: ({"stage": "prepared"}, people))
    app = FastAPI()
    app.include_router(demo_preparation.build_router(store))

    with TestClient(app) as client:
        status = client.get("/api/demo/preparation/outbound-destination")
        assert status.json() == {"enabled": True, "complete": False}
        response = client.post("/api/demo/preparation/outbound-destination", json={"phone": "+1 (207) 555-0199"})

    assert response.status_code == 200
    assert response.json() == {"enabled": True, "complete": True, "updated": 200}
    assert all(row["phone"] == "+12075550199" for row in people)
    assert len({row["id"] for row in people}) == 200
    assert store.calls_started == 0


def test_destination_endpoint_rejects_invalid_number_before_writes(monkeypatch):
    people = [{"id": 9, "business_id": 22, "phone": "+12075550111"}]
    store = _FakeStore(people)
    monkeypatch.setattr(demo_preparation, "session", lambda: Tenant(
        actor_id="rep", business_id=22, owner_id="owner", is_demo=True, demo_generation=3))
    monkeypatch.setattr(demo_preparation, "prepared_demo_people", lambda _store, _user: ({"stage": "prepared"}, people))
    app = FastAPI()
    app.include_router(demo_preparation.build_router(store))
    with TestClient(app) as client:
        response = client.post("/api/demo/preparation/outbound-destination", json={"phone": "555-0199"})
    assert response.status_code == 422
    assert people[0]["phone"] == "+12075550111"
