"""Run with:  python -m pytest tests  (uses a fake in-memory table; no Airtable calls)."""

import io
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from main import create_app  # noqa: E402


class FakeTable:
    def __init__(self, records):
        self.records = {r["id"]: r for r in records}
        self.calls = {"all": 0, "batch_update": 0, "update": 0, "create": 0, "get": 0, "upload": 0}
        self.next_id = 100

    def all(self, fields=None):
        self.calls["all"] += 1
        return [json.loads(json.dumps(r)) for r in self.records.values()]

    def get(self, rid):
        self.calls["get"] += 1
        return json.loads(json.dumps(self.records[rid]))

    def update(self, rid, fields):
        self.calls["update"] += 1
        self.records[rid]["fields"].update({k: v for k, v in fields.items()})
        return self.get(rid)

    def batch_update(self, updates):
        self.calls["batch_update"] += 1
        for u in updates:
            self.records[u["id"]]["fields"].update(u["fields"])

    def create(self, fields):
        self.calls["create"] += 1
        self.next_id += 1
        rid = f"recNEW{self.next_id:011d}"
        self.records[rid] = {"id": rid, "fields": {**fields, "card_id": self.next_id}}
        return self.get(rid)

    def upload_attachment(self, rid, field, filename, content=None, content_type=None):
        self.calls["upload"] += 1
        self.records[rid]["fields"].setdefault(field, []).append(
            {"id": f"att{self.calls['upload']}", "url": f"https://x/{filename}", "filename": filename, "type": content_type})


def rec(rid, cid, **f):
    return {"id": rid, "fields": {"card_id": cid, **f}}


@pytest.fixture
def setup():
    table = FakeTable([
        rec("rec1", 1, title="Old HTML card", body="<p>Pellagra was <b>ended</b> by niacin.</p><script>alert(1)</script>",
            tags="Health", num_views=3),
        rec("rec2", 2, title="Plain text card", body="Line one\nline two\n\nSecond paragraph", tags="",
            questions=json.dumps({"type": "questions", "items": ["What is X?", "Why Y?"]})),
        rec("rec3", 3, title="Blanks card", body="The capital of France is Paris.",
            questions=json.dumps({"type": "blanks", "text": "The capital of [[France]] is [[Paris]]."}), tags="geo"),
        rec("rec4", 4, title="か (ka)", images=[{"id": "attA", "url": "https://img/ka.png", "filename": "ka.png",
                                                 "type": "image/png", "thumbnails": {"large": {"url": "https://img/ka-l.png"}}}]),
        rec("rec5", 5, title="Excluded", body="Hola", tags="Language"),
        rec("rec6", 6, title="Archived", body="gone", archived=True),
        rec("rec7", 7, title="Skipped", body="later", skip_until="2999-01-01"),
    ])
    app = create_app(table=table, config={"SECRET_KEY": "s", "ACCESS_KEY": "k", "SESSION_COOKIE_SECURE": False,
                                          "TESTING": True})
    client = app.test_client()
    return app, table, client


def login(client):
    r = client.get("/?key=k")
    assert r.status_code == 302 and "key=" not in r.headers["Location"]


def csrf(html):
    return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"|name="csrf_token" value="([^"]+)"', html).group(0).split('value="')[1][:-1]


def test_access(setup):
    _, _, c = setup
    assert c.get("/").status_code == 403
    assert c.get("/?key=wrong").status_code == 403
    login(c)
    assert c.get("/").status_code == 200


def test_rotation_and_api_economy(setup):
    app, table, c = setup
    login(c)
    seen = set()
    for _ in range(40):
        html = c.get("/").get_data(as_text=True)
        seen.add(re.search(r"Card (\d+) ·", html).group(1))
    assert seen <= {"1", "2", "3", "4"}, seen          # untagged cards included; excluded/archived/skipped not
    assert "2" in seen and "4" in seen                   # untagged cards now appear (old bug fixed)
    assert table.calls["all"] == 1                       # one load for 40 cards
    assert table.calls["batch_update"] == 8              # 40 views / flush every 5
    assert table.calls["update"] == 0


def test_rendering(setup):
    _, _, c = setup
    login(c)
    h1 = c.get("/card/1").get_data(as_text=True)
    assert "<b>ended</b>" in h1 and "alert(1)" not in h1
    h2 = c.get("/card/2").get_data(as_text=True)
    assert "Line one<br>line two" in h2 and "<li>What is X?</li>" in h2
    h3 = c.get("/card/3").get_data(as_text=True)
    assert h3.count('class="blank"') == 2 and "Reveal all 2" in h3 and 'id="full-text" hidden' in h3
    h4 = c.get("/card/4").get_data(as_text=True)
    assert 'id="image-block" hidden' in h4 and "https://img/ka-l.png" in h4 and ">Reveal<" in h4


def test_skip_flag_archive(setup):
    _, table, c = setup
    login(c)
    html = c.get("/card/2").get_data(as_text=True)
    token = csrf(html)
    c.post("/card/2/flag", data={"csrf_token": token})
    assert table.records["rec2"]["fields"]["flagged"] is True
    c.post("/card/2/skip", data={"csrf_token": token, "days": 3})
    assert table.records["rec2"]["fields"]["skip_until"] > "2026"
    c.post("/card/1/archive", data={"csrf_token": token})
    assert table.records["rec1"]["fields"]["archived"] is True
    for _ in range(15):
        html = c.get("/").get_data(as_text=True)
        assert "Card 1 ·" not in html and "Card 2 ·" not in html
    # bad CSRF is refused
    c.post("/card/3/flag", data={"csrf_token": "nope"})
    assert not table.records["rec3"]["fields"].get("flagged")


def test_new_and_edit(setup):
    _, table, c = setup
    login(c)
    token = csrf(c.get("/new").get_data(as_text=True))
    r = c.post("/new", data={"csrf_token": token, "title": "Decorators", "body": "<p>Wrap a <em>function</em></p><img src=x onerror=1>",
                             "tags": "python  tips", "questions": "", "initial_frequency": 5, "frequency_decay": 5,
                             "new_images": (io.BytesIO(b"\x89PNG fake"), "pic.png")},
               content_type="multipart/form-data")
    assert r.status_code == 302
    new = [x for x in table.records.values() if x["fields"].get("title") == "Decorators"][0]
    assert new["fields"]["body"] == "<p>Wrap a <em>function</em></p>"
    assert new["fields"]["tags"] == "python tips" and len(new["fields"]["images"]) == 1
    cid = new["fields"]["card_id"]
    assert "Decorators" in c.get(f"/card/{cid}").get_data(as_text=True)

    page = c.get("/edit/2").get_data(as_text=True)
    assert "Line one\\u003cbr\\u003eline two" in page  # plain text converted for the editor
    token = csrf(page)
    c.post("/edit/2", data={"csrf_token": token, "title": "Plain text card v2", "body": "<p>New</p>",
                            "tags": "x", "questions": "Q one\nQ two", "initial_frequency": 7, "frequency_decay": 3})
    f = table.records["rec2"]["fields"]
    assert f["title"] == "Plain text card v2" and f["initial_frequency"] == 7 and f["questions"] == "Q one\nQ two"
    assert "<li>Q one</li>" in c.get("/card/2").get_data(as_text=True)


def test_list(setup):
    _, _, c = setup
    login(c)
    h = c.get("/cards").get_data(as_text=True)
    assert "Old HTML card" in h and "Archived</a>" in h and ">Archived<" not in h.split('id="list"')[1].split("</ul>")[0]
    assert "Blanks card" in c.get("/cards?tag=geo").get_data(as_text=True)
    assert "Old HTML card" not in c.get("/cards?tag=geo").get_data(as_text=True)


def test_survives_airtable_outage(setup):
    app, table, c = setup
    login(c)
    c.get("/")
    deck = app.extensions["deck"]
    deck.loaded_at = 0  # force a reload
    table.all = lambda fields=None: (_ for _ in ()).throw(ConnectionError("down"))
    r = c.get("/")
    assert r.status_code == 200 and "Couldn&#39;t reach Airtable" in r.get_data(as_text=True)
