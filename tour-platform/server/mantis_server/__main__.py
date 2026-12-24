"""Run the office server, and look after its accounts.

    python -m mantis_server serve --data D:\\MantisData --host 0.0.0.0 --port 8080
    python -m mantis_server add-staff --data D:\\MantisData --email you@example.com
    python -m mantis_server set-password --data D:\\MantisData --email you@example.com
    python -m mantis_server users --data D:\\MantisData
"""

from __future__ import annotations

import argparse
import getpass
import shlex
import sys
from pathlib import Path

from .auth import MIN_PASSWORD, hash_password
from .config import Settings
from .db import Database, clean_email


def _ask_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Type it again: ") != password:
            raise SystemExit("The two passwords are not the same. Nothing was changed.")
    if len(password) < MIN_PASSWORD:
        raise SystemExit(f"The password is too short. Use at least {MIN_PASSWORD} characters. Nothing was changed.")
    return password


def _database(args) -> Database:
    settings = Settings(data=Path(args.data))
    settings.prepare()
    return Database(settings.db_path)


def add_staff(args) -> int:
    db = _database(args)
    email = clean_email(args.email)
    if "@" not in email:
        raise SystemExit("That does not look like an email address.")
    if db.user_by_email(email):
        raise SystemExit(f"{email} already has an account. Use set-password to change its password.")
    db.add_user(email, "staff", hash_password(_ask_password(args.password_stdin)), args.name or "")
    print(f"Staff account made for {email}.")
    return 0


def set_password(args) -> int:
    db = _database(args)
    user = db.user_by_email(args.email)
    if not user:
        raise SystemExit(f"There is no account for {clean_email(args.email)}.")
    db.set_password(user["id"], hash_password(_ask_password(args.password_stdin)))
    print(f"Password changed for {user['email']}. They are signed out everywhere and must sign in again.")
    return 0


def users(args) -> int:
    db = _database(args)
    rows = db.users()
    if not rows:
        print("No accounts yet. Make the first one with: python -m mantis_server add-staff --data <folder> --email <email>")
    for user in rows:
        tours = ", ".join(f"{c} / {a}" for c, a in db.owner_tours(user["id"]))
        print(f"{user['role']:6} {user['email']}" + (f"   ({tours})" if tours else ""))
    return 0


def serve(args) -> int:
    import uvicorn

    from .app import create_app

    settings = Settings(data=Path(args.data), build_args=shlex.split(args.build_args or ""))
    if args.viewer:
        settings.viewer = Path(args.viewer).resolve()
    if args.pipeline:
        settings.pipeline = Path(args.pipeline).resolve()
    for folder, what in ((settings.viewer / "index.html", "viewer"), (settings.pipeline / "mantis_tour", "pipeline")):
        if not folder.exists():
            raise SystemExit(f"The {what} was not found at {folder.parent if what == 'viewer' else folder}. "
                             f"Point to it with --{what}.")
    app = create_app(settings)
    if not app.state.db.users("staff"):
        print("There is no staff account yet, so nobody can sign in. Stop the server and run:\n"
              f"    python -m mantis_server add-staff --data \"{settings.data}\" --email <your email>\n")
    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"Mantis Tours server. Data folder: {settings.data}")
    print(f"Open http://{shown}:{args.port}/ in a browser on this computer.")
    if args.host == "127.0.0.1":
        print("Only this computer can reach it. Start with --host 0.0.0.0 to let phones on the office network in.")
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level,
                ssl_keyfile=args.ssl_keyfile, ssl_certfile=args.ssl_certfile,
                timeout_graceful_shutdown=10)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m mantis_server", description="The Mantis Tours office server.")
    sub = ap.add_subparsers(dest="command", required=True)

    def with_data(p):
        p.add_argument("--data", required=True, help="the folder that holds jobs, tours, accounts and logs")
        return p

    p = with_data(sub.add_parser("serve", help="run the server"))
    p.add_argument("--host", default="127.0.0.1", help="127.0.0.1 for this computer only, 0.0.0.0 for the network")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--viewer", help="the viewer folder (default: ../viewer next to this server)")
    p.add_argument("--pipeline", help="the pipeline folder (default: ../pipeline next to this server)")
    p.add_argument("--build-args", default="", help='extra words for the tour build, for example "--no-model"')
    p.add_argument("--ssl-keyfile", help="private key file, to serve over https directly")
    p.add_argument("--ssl-certfile", help="certificate file, to serve over https directly")
    p.add_argument("--log-level", default="info")
    p.set_defaults(run=serve)

    p = with_data(sub.add_parser("add-staff", help="make a staff account"))
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    p.set_defaults(run=add_staff)

    p = with_data(sub.add_parser("set-password", help="change any account's password"))
    p.add_argument("--email", required=True)
    p.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    p.set_defaults(run=set_password)

    p = with_data(sub.add_parser("users", help="list the accounts"))
    p.set_defaults(run=users)

    args = ap.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
