"""Offline checks for tt. Run: python3 -m unittest test_tt"""
import contextlib
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

_loader = importlib.machinery.SourceFileLoader("tt", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tt"))
_spec = importlib.util.spec_from_loader("tt", _loader)
tt = importlib.util.module_from_spec(_spec)
_loader.exec_module(tt)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TT(unittest.TestCase):
    def setUp(self):
        tt.CONF.clear()
        tt.CONF.update({"url": "https://kimai.example.com/api", "bitwarden_item": "x", "default_activity": "Dev"})

    def test_token_is_never_sent_to_another_url(self):
        cached = {"url": "https://old.example.com/api", "token": "secret"}
        with mock.patch.object(tt, "creds", return_value=cached), \
                mock.patch.object(tt.OPENER, "open", side_effect=AssertionError("request sent")):
            with self.assertRaisesRegex(tt.TTError, "tt login"):
                tt.api("GET", "/users/me")

    def test_cloudflare_headers_only_when_configured(self):
        cached = {"url": tt.CONF["url"], "token": "t", "cf_id": "id", "cf_secret": "s"}
        sent = []
        def urlopen(req, timeout):
            sent.append(req)
            return FakeResponse(b"{}")
        with mock.patch.object(tt, "creds", return_value=cached), \
                mock.patch.object(tt.OPENER, "open", side_effect=urlopen):
            tt.api("GET", "/users/me")
            tt.CONF["cloudflare_item"] = "cf"
            tt.api("GET", "/users/me")
        self.assertIsNone(sent[0].get_header("Cf-access-client-id"))
        self.assertEqual(sent[1].get_header("Cf-access-client-id"), "id")

    def test_redirect_is_not_followed(self):
        hits = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((self.path, self.headers.get("Authorization")))
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            tt.CONF["url"] = f"http://127.0.0.1:{server.server_port}/api"
            cached = {"url": tt.CONF["url"], "token": "secret"}
            with mock.patch.object(tt, "creds", return_value=cached):
                with self.assertRaisesRegex(tt.TTError, "HTTP 302"):
                    tt.api("GET", "/users/me")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(hits, [("/api/users/me", "Bearer secret")])

    def test_malformed_url_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            config = os.path.join(d, "config.json")
            with mock.patch.object(tt, "CONFIG", config), \
                    contextlib.redirect_stderr(io.StringIO()) as err, \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                bad = ("kimai.example.com", "https://", "https://host:port/api", "ftp://host/api",
                       "https://kimai example.com/api", "http://kimai.example.com/api")
                for url in bad:
                    with open(config, "w") as f:
                        json.dump({"url": url, "bitwarden_item": "x", "default_activity": "Dev"}, f)
                    self.assertEqual(tt.main(["status", "--statusbar"]), 0)
        self.assertEqual(out.getvalue(), "⏱?\n" * len(bad))
        self.assertEqual(err.getvalue().count("url must look like"), len(bad))

    def test_describe_shows_customer_and_project(self):
        begin = (tt.dt.datetime.now().astimezone() - tt.dt.timedelta(minutes=75)).isoformat()
        ts = {"begin": begin, "activity": {"name": "Správa"}, "description": "Fix status",
              "project": {"name": "homeassistant", "customer": {"name": "Osobní"}}}
        self.assertEqual(tt.describe(ts), "Osobní/homeassistant 1:15 Fix status")
        self.assertEqual(tt.describe({"begin": begin, "project": 7, "description": None}), "? 1:15")
        self.assertEqual(tt.describe(dict(ts, description="auto")), "Osobní/homeassistant 1:15")

    def test_empty_name_never_matches(self):
        items = ["-", "Development", "Design"]
        for name in ("", "-", " "):
            with self.assertRaisesRegex(tt.TTError, "name a project"):
                tt.pick(name, items, "project", lambda i: i)
        self.assertEqual(tt.pick("devel", items, "project", lambda i: i), "Development")

    def test_exit_codes_without_config(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(tt, "CONFIG", os.path.join(d, "config.json")), \
                contextlib.redirect_stderr(io.StringIO()) as err, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(tt.main(["auto"]), 0)
            self.assertEqual(tt.main(["settle"]), 0)
            self.assertEqual(tt.main(["status", "--statusbar"]), 0)
            self.assertEqual(tt.main(["start", "x"]), 1)
            self.assertEqual(tt.main(["bogus"]), 1)
        self.assertIn("⏱?", out.getvalue())
        self.assertIn("unknown command bogus", err.getvalue())

    def test_subcommand_help_never_touches_kimai(self):
        for cmd in ["login", *tt.CMDS]:
            for flag in ("-h", "--help"):
                with mock.patch.object(tt, "load_config", side_effect=AssertionError("config loaded")), \
                        mock.patch.object(tt, "api", side_effect=AssertionError("api called")), \
                        contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(tt.main([cmd, "--id", "1", flag, "x"]), 0, (cmd, flag))
                self.assertTrue(out.getvalue().startswith(f"  tt {cmd}"), (cmd, out.getvalue()))
                self.assertEqual(out.getvalue().count("  tt "), 1, (cmd, out.getvalue()))
        with mock.patch.object(tt, "api", side_effect=AssertionError("api called")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            tt.main(["stop", "--help"])
        self.assertIn("--end END", out.getvalue())
        self.assertIn("+1h30m from begin", out.getvalue())

    def test_bw_never_prompts_and_fields_are_checked(self):
        calls = []
        def run(cmd, **kw):
            calls.append(kw)
            return mock.Mock(returncode=0, stdout=json.dumps({"fields": [{"name": "other", "value": "v"}]}))
        with mock.patch.object(tt.subprocess, "run", side_effect=run):
            with self.assertRaisesRegex(tt.TTError, "custom field kimai_api_token is missing"):
                tt.bw_fields("x", "kimai_api_token")
        self.assertEqual(calls[0]["env"]["BW_NOINTERACTION"], "true")
        with mock.patch.object(tt.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="locked")):
            with self.assertRaisesRegex(tt.TTError, "unexpected output"):
                tt.bw_fields("x")
        item = json.dumps({"fields": [{"name": "kimai_api_token", "value": "secret\n"}]})
        with mock.patch.object(tt.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=item)):
            with self.assertRaises(tt.TTError) as cm:
                tt.bw_fields("x", "kimai_api_token")
        self.assertNotIn("secret", str(cm.exception))

    def test_dir_customer_values_must_be_strings(self):
        conf = {"url": "https://kimai.example.com/api", "bitwarden_item": "x", "default_activity": "Dev",
                "dir_customer": {"repo": 42}}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tt, "CONFIG", os.path.join(d, "config.json")):
            with open(tt.CONFIG, "w") as f:
                json.dump(conf, f)
            with self.assertRaisesRegex(tt.TTError, "must be strings"):
                tt.load_config()

    def test_bad_cache_and_bad_answers_become_tt_errors(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(tt, "CACHE", os.path.join(d, "me.json")):
            with open(tt.CACHE, "w") as f:
                f.write("{broken")
            with self.assertRaisesRegex(tt.TTError, "cannot read"):
                tt.creds()
        cached = {"url": tt.CONF["url"], "token": "t"}
        for answer in (FakeResponse(b"<html>"), ConnectionResetError("reset")):
            with mock.patch.object(tt, "creds", return_value=cached), \
                    mock.patch.object(tt.OPENER, "open", side_effect=[answer]):
                with self.assertRaises(tt.TTError):
                    tt.api("GET", "/users/me")

    def run_auto(self, running, limit, sessions):
        """Run tt auto in parallel sessions, each for its own project, against a fake Kimai with `running` timers."""
        timers = [{"id": i, "begin": "2026-01-01T08:00:00+0100", "project": {"id": i}} for i in range(running)]
        local = threading.local()

        def api(method, path, body=None, timeout=10):
            if path == "/config/timesheet":
                return {"activeEntriesHardLimit": limit} if limit else {}
            if path == "/timesheets/active":
                found = list(timers)
                time.sleep(0.02)  # without the lock, every session counts before the first one starts
                return found
            self.assertEqual((method, path), ("POST", "/timesheets"))
            timers.append({"id": 100 + body["project"], "begin": body["begin"], "project": {"id": body["project"]}})
            return timers[-1]

        def session(project):
            local.project = project
            tt.auto([])

        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out, \
                mock.patch.dict(tt.os.environ), \
                mock.patch.multiple(tt, CONF_DIR=d, AUTO_LOCK=os.path.join(d, "auto.lock"), api=api,
                                    cwd_customer=lambda: "x", activity_id=lambda name: 1, refresh_bar=lambda: None,
                                    record_thread=lambda ts_id: None,
                                    project_for=lambda c: {"id": local.project, "parentTitle": "x"}):
            tt.os.environ.pop("TT_NOAUTO", None)
            threads = [threading.Thread(target=session, args=(50 + i,)) for i in range(sessions)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        return len(timers), out.getvalue()

    def test_auto_starts_below_the_limit(self):
        count, out = self.run_auto(running=4, limit=5, sessions=1)
        self.assertEqual(count, 5)
        self.assertIn("this session owns timer #150", out)

    def test_auto_starts_nothing_at_the_limit(self):
        count, out = self.run_auto(running=5, limit=5, sessions=1)
        self.assertEqual(count, 5)
        self.assertEqual(out, "tt auto: 5 timers run and Kimai allows 5, no timer started; "
                              "book the time later with tt log\n")

    def test_auto_starts_nothing_when_the_limit_is_unknown(self):
        count, out = self.run_auto(running=0, limit=None, sessions=1)
        self.assertEqual(count, 0)
        self.assertIn("no timer started", out)

    def test_parallel_auto_sessions_stay_within_the_limit(self):
        count, out = self.run_auto(running=3, limit=5, sessions=6)
        self.assertEqual(count, 5)
        self.assertEqual(out.count("no timer started"), 4)

    def test_pr_missing_dir_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.dict(tt.os.environ, {"HOME": home}), \
                mock.patch.object(tt, "load_config"), \
                mock.patch.object(tt, "api", side_effect=AssertionError("request sent")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(tt.main(["pr", "missing", "1"]), 1)
        self.assertEqual(err.getvalue(), "tt: no directory ~/git/missing\n")


if __name__ == "__main__":
    unittest.main()
