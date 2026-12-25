"""Sign-in, sessions, roles, and the brake on password guessing."""

import subprocess
import sys
import time
from pathlib import Path

from conftest import STAFF, Client, start

from mantis_server.auth import LoginBrake, Signer, hash_password, verify_password
from mantis_server.db import Database


def test_password_hash_is_scrypt_and_salted():
    one, two = hash_password("correct horse"), hash_password("correct horse")
    assert one.startswith("scrypt$") and one != two
    assert verify_password("correct horse", one)
    assert not verify_password("wrong horse", one)
    assert not verify_password("correct horse", "not-a-hash")


def test_token_cannot_be_forged_or_outlive_its_time():
    signer = Signer(b"k" * 48)
    token = signer.make(7, 1, days=1)
    assert signer.read(token)["u"] == 7
    body, signature = token.split(".")
    assert signer.read(body + "." + signature[:-2] + "xx") is None
    assert Signer(b"z" * 48).read(token) is None
    assert signer.read(signer.make(7, 1, days=-1)) is None
    assert signer.read("rubbish") is None


def test_sign_in_gives_a_token_and_an_httponly_cookie(server):
    answer = server.anyone().post("/api/login", json_body={"email": "Staff@Mantis.Test ", "password": STAFF[1]})
    assert answer.status == 200
    body = answer.json()
    assert body["role"] == "staff" and body["token"]
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith("mantis_session=") and "HttpOnly" in cookie and "SameSite=lax" in cookie

    assert Client(server.port, token=body["token"]).get("/api/me").json()["email"] == STAFF[0]
    assert Client(server.port, cookie=cookie.split(";")[0]).get("/api/me").json()["role"] == "staff"
    assert server.anyone().get("/api/me").status == 401
    assert Client(server.port, token=body["token"][:-3] + "abc").get("/api/me").status == 401


def test_wrong_password_and_unknown_email_look_the_same(server):
    wrong = server.anyone().post("/api/login", json_body={"email": STAFF[0], "password": "nope-nope"})
    unknown = server.anyone().post("/api/login", json_body={"email": "nobody@mantis.test", "password": "nope-nope"})
    assert wrong.status == unknown.status == 401
    assert wrong.json() == unknown.json()
    assert "password" in wrong.json()["detail"]


def test_guessing_is_slowed_down(tmp_path):
    running = start(tmp_path / "data", login_tries=3)
    try:
        for _ in range(3):
            assert running.anyone().post("/api/login", json_body={"email": STAFF[0], "password": "guess"}).status == 401
        blocked = running.anyone().post("/api/login", json_body={"email": STAFF[0], "password": STAFF[1]})
        assert blocked.status == 429                       # even the right password has to wait now
        assert int(blocked.headers["retry-after"]) > 0
        assert "Wait" in blocked.json()["detail"]
    finally:
        running.stop()


def test_brake_lets_go_after_the_window():
    brake = LoginBrake(tries=2, tries_per_address=10, window=0.3)
    brake.failed("a@b.c", "1.2.3.4")
    assert brake.wait_seconds("a@b.c", "1.2.3.4") == 0
    brake.failed("a@b.c", "1.2.3.4")
    assert brake.wait_seconds("a@b.c", "1.2.3.4") > 0
    assert brake.wait_seconds("other@b.c", "1.2.3.4") == 0
    time.sleep(0.35)
    assert brake.wait_seconds("a@b.c", "1.2.3.4") == 0


def test_many_emails_from_one_address_are_slowed_too():
    brake = LoginBrake(tries=5, tries_per_address=3, window=60)
    for i in range(3):
        brake.failed(f"user{i}@b.c", "9.9.9.9")
    assert brake.wait_seconds("fresh@b.c", "9.9.9.9") > 0
    assert brake.wait_seconds("fresh@b.c", "8.8.8.8") == 0


def test_roles(server, tmp_path):
    staff = server.staff()
    owner = server.add_owner("owner@home.test", "owner-pass-123")
    nobody = server.anyone()

    for path in ("/api/jobs", "/api/owners", "/api/status"):
        assert nobody.get(path).status == 401, path
        assert owner.get(path).status == 403, path
        assert staff.get(path).status == 200, path
    assert owner.post("/api/jobs", json_body={"client": "A", "apartment": "B"}).status == 403
    assert nobody.post("/api/jobs", json_body={"client": "A", "apartment": "B"}).status == 401
    assert staff.post("/api/jobs", json_body={"client": "A", "apartment": "B"}).status == 201
    assert owner.put("/api/jobs/A/B/files/x.txt?offset=0", data=b"hello").status == 403
    assert nobody.put("/api/jobs/A/B/files/x.txt?offset=0", data=b"hello").status == 401
    assert nobody.head("/api/jobs/A/B/files/x.txt").status == 401
    assert owner.post("/api/jobs/A/B/finish").status == 403
    assert owner.get("/api/tours").json() == []


def test_a_cookie_sent_from_another_website_is_refused(server):
    answer = server.anyone().post("/api/login", json_body={"email": STAFF[0], "password": STAFF[1]})
    cookie = answer.headers["set-cookie"].split(";")[0]
    browser = Client(server.port, cookie=cookie)
    theirs = browser.post("/api/jobs", json_body={"client": "A", "apartment": "B"},
                          headers={"Origin": "https://evil.example"})
    assert theirs.status == 403
    ours = browser.post("/api/jobs", json_body={"client": "A", "apartment": "B"},
                        headers={"Origin": server.url})
    assert ours.status == 201


def test_new_password_signs_other_devices_out(server):
    owner = server.add_owner("owner@home.test", "owner-pass-123")
    assert owner.post("/api/password", json_body={"current": "wrong", "new": "brand-new-pass"}).status == 403
    assert owner.post("/api/password", json_body={"current": "owner-pass-123", "new": "short"}).status == 400
    changed = owner.post("/api/password", json_body={"current": "owner-pass-123", "new": "brand-new-pass"})
    assert changed.status == 200
    assert owner.get("/api/me").status == 401                       # the old token is dead
    assert Client(server.port, token=changed.json()["token"]).get("/api/me").status == 200
    server.sign_in("owner@home.test", "brand-new-pass")


def test_pages_send_strangers_to_sign_in(server):
    nobody = server.anyone()
    for path in ("/staff/", "/staff/upload", "/staff/owners", "/my"):
        answer = nobody.get(path)
        assert answer.status == 303 and answer.headers["location"].startswith("/signin?next="), path
    assert nobody.get("/signin").status == 200
    owner = server.add_owner("owner@home.test", "owner-pass-123")
    assert owner.get("/staff/").headers["location"] == "/my"
    staff_page = server.staff().get("/staff/")
    assert staff_page.status == 200 and b"Jobs" in staff_page.body
    assert "frame-ancestors 'none'" in staff_page.headers["content-security-policy"]


def test_first_staff_account_comes_from_the_command_line(tmp_path):
    data = tmp_path / "data"
    server_dir = Path(__file__).resolve().parents[1]
    run = lambda *args, **kw: subprocess.run([sys.executable, "-m", "mantis_server", *args, "--data", str(data)],
                                             cwd=server_dir, capture_output=True, text=True, **kw)
    short = run("add-staff", "--email", "boss@mantis.test", "--password-stdin", input="short\n")
    assert short.returncode != 0 and "too short" in short.stderr
    made = run("add-staff", "--email", "Boss@Mantis.test", "--password-stdin", input="a-good-long-one\n")
    assert made.returncode == 0, made.stderr
    again = run("add-staff", "--email", "boss@mantis.test", "--password-stdin", input="a-good-long-one\n")
    assert again.returncode != 0 and "already has an account" in again.stderr
    assert "staff  boss@mantis.test" in run("users").stdout

    db = Database(data / "mantis.db")
    user = db.user_by_email("boss@mantis.test")
    assert user["role"] == "staff" and user["password"].startswith("scrypt$")
    assert "a-good-long-one" not in (data / "mantis.db").read_bytes().decode("latin-1")
    db.close()
    key = (data / "secret.key")
    assert not key.exists()                                # made on the server's first run, not before
    running = start(data)
    try:
        assert len(key.read_bytes()) >= 32
        running.sign_in("boss@mantis.test", "a-good-long-one")
    finally:
        running.stop()


def test_staff_download_the_phone_app_from_the_office(tmp_path):
    empty = tmp_path / "no-app"
    empty.mkdir()
    from conftest import make_settings, Running, hashed
    running = Running(make_settings(tmp_path / "data", phone_app=empty))
    try:
        running.db.add_user(STAFF[0], "staff", hashed(STAFF[1]), "Test Staff")
        staff = running.staff()
        assert staff.get("/api/phone-app").json() == {"available": False, "name": None, "bytes": None}
        assert staff.get("/phone-app").status == 404

        folder = running.settings.data / "app"
        folder.mkdir()
        (folder / "mantis-field-0.1.0.apk").write_bytes(b"PK-old")
        time.sleep(0.05)
        (folder / "mantis-field-0.2.0.apk").write_bytes(b"PK-newer-file")
        info = staff.get("/api/phone-app").json()
        assert info == {"available": True, "name": "mantis-field-0.2.0.apk", "bytes": 13}
        answer = staff.get("/phone-app")
        assert answer.status == 200 and answer.body == b"PK-newer-file"
        assert answer.headers["content-type"] == "application/vnd.android.package-archive"
        assert "mantis-field-0.2.0.apk" in answer.headers["content-disposition"]

        # nobody else gets it: a visitor is sent to sign in, an owner to their own page
        assert running.anyone().get("/phone-app").status == 303
        assert running.anyone().get("/api/phone-app").status == 401
        owner = running.add_owner("owner@example.com", "owner-password-1")
        assert owner.get("/phone-app").headers["location"] == "/my"
        assert owner.get("/api/phone-app").status == 403
    finally:
        running.stop()
