from main import Base, app, engine
from entry_parser import parse_amount, parse_entry, parse_name
from fastapi.testclient import TestClient
import pytest
from datetime import date, timedelta
import os

# Use a separate test database so real data is never touched.
os.environ["DATABASE_URL"] = "sqlite:///./test_bolokhata.db"


client = TestClient(app)
AUTH = {}


def register(username="shopkeeper", password="supersecret1"):
    res = client.post("/auth/register",
                      json={"username": username, "password": password})
    assert res.status_code == 201
    return {"Authorization": "Bearer " + res.json()["token"]}


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    AUTH.clear()
    AUTH.update(register())
    yield


def add(name, amount, kind, due=None, headers=None):
    body = {"name": name, "amount": amount, "type": kind}
    if due:
        body["due"] = due
    return client.post("/entries", json=body, headers=headers or AUTH)


# ---------- Parser tests ----------

def test_amount_from_digits():
    assert parse_amount("Ramesh ne 200 ka udhaar liya") == 200


def test_amount_from_hindi_words():
    assert parse_amount("do sau") == 200
    assert parse_amount("paanch hazaar") == 5000


def test_amount_missing_returns_zero():
    assert parse_amount("hello there") == 0


def test_credit_with_tomorrow_due_date():
    result = parse_entry(
        "Ramesh ne 200 ka udhaar liya, kal dega", [], today=date(2026, 12, 1))
    assert result == {"name": "Ramesh", "amount": 200,
                      "type": "credit", "due": "2026-12-02"}


def test_repayment_detected():
    result = parse_entry("Ramesh ne 100 wapas diye", [])
    assert result["type"] == "repaid"
    assert result["amount"] == 100
    assert result["due"] is None


def test_english_credit_entry():
    result = parse_entry("Suresh took 500 credit", [])
    assert result["name"] == "Suresh"
    assert result["type"] == "credit"
    assert result["amount"] == 500


def test_telugu_name_alias():
    assert parse_name("రమేష్ 200 అప్పు తీసుకున్నాడు", []) == "Ramesh"


def test_known_customer_is_matched():
    assert parse_name("lakshmi ne 50 diye", ["Lakshmi"]) == "Lakshmi"


# ---------- Login tests ----------

def test_unauthenticated_requests_are_rejected():
    assert client.get("/balances").status_code == 401
    assert client.post(
        "/entries", json={"name": "A", "amount": 1, "type": "credit"}).status_code == 401


def test_invalid_token_is_rejected():
    res = client.get(
        "/balances", headers={"Authorization": "Bearer not-a-real-token"})
    assert res.status_code == 401


def test_duplicate_username_is_rejected():
    res = client.post(
        "/auth/register", json={"username": "SHOPKEEPER", "password": "anotherpass1"})
    assert res.status_code == 409


def test_short_password_is_rejected():
    res = client.post("/auth/register",
                      json={"username": "newshop", "password": "short"})
    assert res.status_code == 422


def test_login_success_and_token_works():
    res = client.post(
        "/auth/login", json={"username": "shopkeeper", "password": "supersecret1"})
    assert res.status_code == 200
    headers = {"Authorization": "Bearer " + res.json()["token"]}
    assert client.get("/balances", headers=headers).status_code == 200


def test_login_wrong_password_is_rejected():
    res = client.post(
        "/auth/login", json={"username": "shopkeeper", "password": "wrongpassword"})
    assert res.status_code == 401


def test_users_cannot_see_each_others_data():
    other = register("othershop", "differentpass1")
    add("Ramesh", 100, "credit")
    assert client.get("/balances", headers=other).json() == []
    assert len(client.get("/balances", headers=AUTH).json()) == 1


# ---------- Ledger API tests ----------

def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_create_entry_and_balance():
    assert add("Ramesh", 200, "credit").status_code == 201
    rows = client.get("/balances", headers=AUTH).json()
    assert len(rows) == 1
    assert rows[0]["name"] == "Ramesh"
    assert rows[0]["balance"] == 200


def test_repayment_reduces_balance():
    add("Ramesh", 450, "credit")
    add("Ramesh", 100, "repaid")
    assert client.get("/balances/Ramesh",
                      headers=AUTH).json()["balance"] == 350


def test_fully_repaid_customer_disappears():
    add("Ramesh", 200, "credit")
    add("Ramesh", 200, "repaid")
    assert client.get("/balances", headers=AUTH).json() == []


def test_names_are_case_insensitive():
    add("Ramesh", 100, "credit")
    add("ramesh", 50, "credit")
    rows = client.get("/balances", headers=AUTH).json()
    assert len(rows) == 1
    assert rows[0]["balance"] == 150


def test_overdue_customer_is_flagged():
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    add("Lakshmi", 900, "credit", due=yesterday)
    add("Suresh", 200, "credit", due=tomorrow)
    names = [row["name"]
             for row in client.get("/overdue", headers=AUTH).json()]
    assert names == ["Lakshmi"]


def test_undo_removes_last_entry():
    add("Ramesh", 200, "credit")
    add("Suresh", 300, "credit")
    assert client.delete("/entries/last", headers=AUTH).status_code == 200
    names = [row["name"]
             for row in client.get("/balances", headers=AUTH).json()]
    assert names == ["Ramesh"]


def test_undo_on_empty_returns_404():
    assert client.delete("/entries/last", headers=AUTH).status_code == 404


def test_zero_amount_is_rejected():
    assert add("Ramesh", 0, "credit").status_code == 422


def test_invalid_type_is_rejected():
    assert add("Ramesh", 100, "gift").status_code == 422


def test_unknown_customer_balance_is_zero():
    assert client.get("/balances/Nobody", headers=AUTH).json()["balance"] == 0


def test_todays_summary():
    add("Ramesh", 300, "credit")
    add("Ramesh", 100, "repaid")
    assert client.get(
        "/summary", headers=AUTH).json() == {"credit": 300, "repaid": 100}


def test_parse_endpoint():
    result = client.post(
        "/parse", json={"text": "Ramesh ne 200 ka udhaar liya"}, headers=AUTH).json()
    assert result["name"] == "Ramesh"
    assert result["amount"] == 200
    assert result["type"] == "credit"
