"""Run the sharing matrix against a local copy of Dialga's PHP and schema.

No live configuration, data, keys or external URLs. Requires portable MariaDB
and PHP CGI with mbstring and pdo_mysql. See --help for paths.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

from test_sharing_matrix import SharingMatrix


def run(args, base):
    www = base / "public_html" / "tracker"
    www.mkdir(parents=True)
    for name in ("submit", "projection", "unseal", "card_sections", "cards", "evolutions", "altcards"):
        shutil.copyfile(args.server / "public_html" / "tracker" / (name + ".php"), www / (name + ".php"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    data = base / "db"
    password = secrets.token_hex(24)
    dbname = "qa_" + secrets.token_hex(8)
    options = dict(creationflags=subprocess.CREATE_NO_WINDOW, cwd=base)
    init = [args.bin / "mariadb-install-db.exe", f"--datadir={data}", f"--password={password}",
            f"--port={port}", "--silent"]
    if subprocess.run(init, **options, timeout=60).returncode:
        raise RuntimeError("Temporary MariaDB setup failed")
    client = ["--no-defaults", "--protocol=tcp", "--host=127.0.0.1", f"--port={port}",
              "--user=root", "--connect-timeout=2"]
    env = dict(os.environ, MYSQL_PWD=password)

    def sql(query, database=True):
        cmd = [args.bin / "mariadb.exe", *client, "--default-character-set=utf8mb4",
               "--batch", "--raw", "--skip-column-names"]
        if database:
            cmd.append(dbname)
        result = subprocess.run(cmd, input=query.encode(), env=env, **options,
                                capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError(result.stderr.decode(errors="replace")[-600:])
        return result.stdout.decode().strip()

    php = [args.php, "-n", "-d", "extension_dir=" + str(args.php.parent / "ext"),
           "-d", "extension=mbstring", "-d", "extension=pdo_mysql", "-d", "date.timezone=UTC"]
    (base / "config.php").write_text(
        f"<?php return ['db_host'=>'127.0.0.1;port={port}', 'db_name'=>'{dbname}', "
        f"'db_user'=>'matrix','db_pass'=>'{password}', 'debug'=>true];", encoding="ascii")

    class LocalPHP(SharingMatrix):
        def exchange(self, request):
            # CGI supplies exactly the POST body and tracker header produced by submit.post.
            cgi = dict(os.environ, REDIRECT_STATUS="200", REQUEST_METHOD="POST",
                       SCRIPT_FILENAME=str(www / "submit.php"), SCRIPT_NAME="/tracker/submit.php",
                       SERVER_PROTOCOL="HTTP/1.1", CONTENT_TYPE="application/json",
                       CONTENT_LENGTH=str(len(request.data)),
                       HTTP_X_TRACKER_KEY=request.get_header("X-tracker-key"))
            response = subprocess.run(php, env=cgi, input=request.data, **options,
                                      capture_output=True, timeout=15, check=True)
            headers, _, body = response.stdout.replace(b"\r\n", b"\n").partition(b"\n\n")
            if b"Status:" in headers or not body.startswith(b"{"):
                print("CGI failed:", headers[:100], body[:160], response.stderr[:160], flush=True)
                return 500, {}
            result = json.loads(body)
            self.assertEqual((result.get("projected"), result.get("skipped")), (1, 0))
            return 200, result

        def check_snapshot(self, payload):
            # Compare the stored projection as well as the raw submission. All names
            # and IDs in these SQL statements are fixed synthetic fixture values.
            fields = ("match_id started_at ended_at duration_ms my_display_name opponent_display_name "
                      "my_name_source i_am_player1 season_id schema_version abbreviated "
                      "my_elo_after my_exp_after exp_delta consecutive_wins "
                      "gameplay_type game_mode client_version capture_method end_reason "
                      "turns went_first prizes_taken opponent_prizes_taken cards_played knockouts shape_source "
                      "my_damage_dealt opponent_damage_dealt my_coin_flips_won opponent_coin_flips_won "
                      "my_mvp_card opponent_mvp_card my_elo opponent_elo my_exp opponent_exp my_deck my_decklist my_deck_wins "
                      "my_deck_losses my_deck_source my_deck_iterations result battle_log").split()
            cols = ", ".join(f"'{key}', {key}" for key in fields)
            row = json.loads(sql(f"SELECT JSON_OBJECT({cols}, 'body', raw) FROM matches "
                                 f"WHERE match_id='{payload['match_id']}'"))
            self.assertEqual(json.loads(row.pop("body")), payload)
            expected = payload.copy()
            for key in ("started_at", "ended_at"):
                if key in expected:
                    expected[key] = expected[key][:19].replace("T", " ")
            self.assertEqual({k: v for k, v in row.items() if v is not None}, expected)

    daemon = subprocess.Popen([args.bin / "mariadbd.exe", "--no-defaults", f"--datadir={data}",
                               "--bind-address=127.0.0.1", f"--port={port}", "--local-infile=0",
                               "--innodb-buffer-pool-size=32M", "--log-error=qa.log"], **options)
    try:
        for attempt in range(60):
            if daemon.poll() is not None:
                raise RuntimeError("Temporary MariaDB stopped before startup")
            try:
                sql("SELECT 1", False)
                break
            except RuntimeError:
                if attempt == 59:
                    raise
                time.sleep(.25)
        sql(f"CREATE DATABASE {dbname} CHARACTER SET utf8mb4", False)
        sql((args.server / "schema.sql").read_text(encoding="utf-8-sig"))
        sql(f"CREATE USER 'matrix'@'localhost' IDENTIFIED BY '{password}'; "
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {dbname}.* TO 'matrix'@'localhost';")
        outcome = unittest.TextTestRunner(verbosity=2, failfast=True).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(LocalPHP))
        if not outcome.wasSuccessful():
            raise RuntimeError("Sharing matrix failed")
        totals = sql("SELECT (SELECT COUNT(*) FROM submissions), COUNT(*), COUNT(ended_at) FROM matches")
        if totals.split() != ["322", "161", "161"]:
            raise RuntimeError("Unexpected submission, match and completion counts: " + totals)
        print("322 snapshots accepted, 161 completed rows. Every stored selection matched.")
    finally:
        if daemon.poll() is None:
            try:
                subprocess.run([args.bin / "mariadb-admin.exe", *client, "shutdown"],
                               **options, env=env, capture_output=True, timeout=15)
                daemon.wait(timeout=5)
            except subprocess.TimeoutExpired:
                daemon.kill()
                daemon.wait(timeout=10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True,
                        help="Path to ptcgl-tracker-server")
    parser.add_argument("--bin", type=Path, required=True, help="Portable MariaDB bin folder")
    parser.add_argument("--php", type=Path, required=True, help="Path to php-cgi.exe")
    args = parser.parse_args()
    args.server, args.bin, args.php = (p.resolve(strict=True) for p in (args.server, args.bin, args.php))
    with tempfile.TemporaryDirectory(prefix="tracker-matrix-") as tmp:
        run(args, Path(tmp))
