# SPDX-License-Identifier: GPL-2.0-or-later
import errno
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from tools import browser_host as host, build_wasm as build, check_wasm as check, mactex


class DarwinHost(unittest.TestCase):
    def test_manual_prompt_recommends_a_separate_regular_window(self):
        server = Mock(manual=True)
        url = "http://127.0.0.1:1234/random/"
        with redirect_stdout(StringIO()) as printed:
            host.drive(server, url, None, "safari", None, None)
        text = printed.getvalue()
        self.assertIn("separate regular Safari window", text)
        self.assertNotIn("in a private window", text.lower())
        self.assertEqual(text.count(url), 1)
        server.done.wait.assert_called_once_with(600)

    def test_transient_profile_cleanup_only_and_no_manual_profile(self):
        with patch.object(host.tempfile, "TemporaryDirectory") as create, patch.object(host.time, "sleep"):
            with host.disposable_profile(True) as profile:
                self.assertIsNone(profile)
            create.assert_not_called()
            create.return_value.name = "temporary"
            cleanup = create.return_value.cleanup
            transient = OSError(errno.ENOTEMPTY, "writer")
            cleanup.side_effect = [transient, None]
            with host.disposable_profile(False):
                pass
            self.assertEqual(cleanup.call_count, 2)
            for error, count in ((PermissionError(errno.EACCES, "denied"), 1), (transient, 6)):
                cleanup.reset_mock()
                cleanup.side_effect = error
                with self.assertRaises(OSError), host.disposable_profile(False):
                    pass
                self.assertEqual(cleanup.call_count, count)

    def test_archive_tools_are_explicit_on_configure_and_every_recursive_make(self):
        steps = build.host_steps("arm64-apple-darwin26.1.0", 3, True)
        self.assertIn("--build=aarch64-apple-darwin26.1.0", steps[0])
        for command in [*steps, build.survey_link(steps[-1])]:
            self.assertIn("AR=emar", command)
            self.assertIn("RANLIB=emranlib", command)
        with self.assertRaisesRegex(ValueError, "Apple Clang"):
            build.host_steps("x86_64-unknown-linux-gnu", 3, True)
        self.assertEqual(build.host_steps("x86_64-linux-gnu", 3, False), build.recipe("x86_64-linux-gnu", 3))

    def test_archive_checks_reject_empty_member_list_and_wrong_object(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(build.subprocess, "check_output") as inspect:
            work = Path(tmp)
            for name in ("graphite2", "harfbuzz"):
                path = work / "libs" / name / f"lib{name}.a"
                path.parent.mkdir(parents=True)
                path.write_bytes(b"!<arch>\n" + bytes(88))
            with self.assertRaisesRegex(ValueError, "empty graphite2"):
                build.inspect_libraries(work, {})
            for path in work.glob("libs/*/*.a"):
                path.write_bytes(b"!<arch>\n" + bytes(200))
            for returns, error in (([""], "members"), (["one.o\n", b"bad object"], "Non-WASM")):
                inspect.side_effect = returns
                with self.assertRaisesRegex(ValueError, error):
                    build.inspect_libraries(work, {})
            inspect.side_effect = ["one.o\n", b"\0asm\x01\0\0\0"] * 2
            with patch("builtins.print"):
                self.assertEqual(set(build.inspect_libraries(work, {})), {"graphite2", "harfbuzz"})

    def test_safari_manual_only_and_accidental_browser_mixup(self):
        ua = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/27.2 Safari/605.1.15"
        self.assertTrue(host.safari_agent(ua))
        for other in ("", "WebKit", ua.replace("Version", "Chrome/120 Version"),
                      ua.replace("Macintosh", "iPhone"), ua.replace("Safari", "Mobile/A Safari")):
            self.assertFalse(host.safari_agent(other))
        with patch.object(host.sys, "platform", "linux"), self.assertRaisesRegex(ValueError, "macOS"):
            host.safari_version()
        server = Mock(manual=True)
        server.done.wait.return_value = False
        with patch.object(host, "start", side_effect=AssertionError), patch("builtins.print"), \
                self.assertRaisesRegex(RuntimeError, "timed out"):
            host.drive(server, "loopback", None, "safari", None, None)

    def test_manual_route_requires_private_prefix_loopback_host_and_agent(self):
        handler = object.__new__(host.Handler)
        handler.server = Mock(manual=True, prefix="/random/", address="127.0.0.1:12080")
        handler.path = "/random/config.json"
        handler.headers = {"Host": "127.0.0.1:12080",
                           "User-Agent": "Mozilla/5.0 (Macintosh; Mac OS X) AppleWebKit/123 Version/27.2 Safari/123"}
        self.assertEqual(handler.route(), "config.json")
        handler.path = "/other/config.json"
        self.assertIsNone(handler.route())
        handler.path = "/random/config.json"
        handler.headers["Host"] = "localhost:12080"
        self.assertIsNone(handler.route())
        handler.headers.update({"Host": "127.0.0.1:12080", "User-Agent": "Chrome"})
        self.assertIsNone(handler.route())

    def test_safari_result_rejects_foreign_origin_and_excess_body_before_read(self):
        handler = object.__new__(host.Handler)
        handler.server = Mock(manual=True, prefix="/random/", address="127.0.0.1:12080")
        handler.server.done.is_set.return_value = False
        handler.path = "/random/result"
        handler.rfile = Mock()
        handler.send_error = Mock()
        origin = "http://" + handler.server.address
        for value, size in (("http://localhost", "1"), (origin, "bad"), (origin, "524289")):
            handler.headers = {"Host": handler.server.address, "Origin": value, "Content-Length": size,
                               "User-Agent": "Mozilla/5.0 (Macintosh; Mac OS X) AppleWebKit/123 Version/27.2 Safari/123"}
            handler.do_POST()
            handler.send_error.assert_called_with(400)
            handler.send_error.reset_mock()
        handler.rfile.read.assert_not_called()


class WorkerCache(unittest.TestCase):
    def setUp(self):
        self.assets = {"engine.wasm": b"wasm", "engine.js": b"js", "station.tex": b"input"}
        self.cold = dict(hits=0, downloaded=11, repaired=0)
        self.warm = dict(hits=3, downloaded=0, repaired=0)
        self.repair = dict(hits=2, downloaded=5, repaired=1)
        self.requests = {"engine.wasm": 1, "engine.js": 1, "station.tex": 2, "worker.js": 3}

    def test_three_full_downloads_fail_and_preserve_the_failed_report(self):
        # The worker counters and the independent loopback log must agree.
        result = dict(loads=[self.cold] * 3, requests=dict.fromkeys(self.requests, 3))
        report = dict(checked=False)
        with tempfile.TemporaryDirectory() as temp, patch.object(host, "safari_version", return_value="Safari"), \
                patch.object(host, "exercise", return_value=result), redirect_stdout(StringIO()), \
                self.assertRaisesRegex(RuntimeError, "No cross-Worker cache reuse"):
            opts = Mock(safari=True, chromium=None, firefox=None, repeat=True, reuse_module=True)
            check.exercise(Path(temp), report, opts, "initex",
                           self.assets, {}, {"station.tex": b"input"}, {})
        row = report["initex"]["browsers"]["safari"]
        self.assertFalse(report["checked"])
        self.assertEqual(row["status"], "failed")
        self.assertEqual(row["result"], result)
        for part in ("3 Workers", "11 bytes", "3 requests per asset", "browser policy",
                     "regular window", "new --output directory", "privacy settings unchanged"):
            self.assertIn(part, row["error"])

    def test_repeated_download_diagnosis_needs_server_confirmation(self):
        for key in self.requests:
            requests = dict.fromkeys(self.requests, 3)
            requests[key] = 2
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "Unexpected network"):
                check.check_loads(dict(loads=[self.cold] * 3, requests=requests), self.assets)

    def test_real_corruption_or_unexpected_repair_is_not_a_cache_isolation_hint(self):
        with self.assertRaisesRegex(RuntimeError, "Resource changed station.tex") as failure:
            host.check_error("safari", {"error": "Resource changed station.tex"})
        self.assertNotIn("Private browsing", str(failure.exception))
        bad = dict(hits=0, downloaded=11, repaired=3)
        with self.assertRaisesRegex(RuntimeError, "corruption recovery"):
            check.check_loads(dict(loads=[self.cold, bad, bad], requests=dict.fromkeys(self.requests, 3)),
                              self.assets)
        wrong = {**self.requests, "engine.js": 2, "station.tex": 1}
        with self.assertRaisesRegex(RuntimeError, "counts disagree"):
            check.check_loads(dict(loads=[self.cold, self.warm, self.repair], requests=wrong), self.assets)

    def test_valid_cross_worker_cache_and_single_worker_cold_load(self):
        check.check_loads(dict(loads=[self.cold, self.warm, self.repair], requests=self.requests), self.assets)
        check.check_loads(dict(loads=[self.cold], requests=dict.fromkeys(self.requests, 1)),
                          self.assets, article=True)
        mixed = {**self.assets, "XITSMath-Regular.otf": b"font"}
        cold = dict(self.cold, downloaded=15)
        transfers = dict.fromkeys([*mixed, "worker.js"], 2)
        with self.assertRaisesRegex(RuntimeError, "2 Workers"):
            check.check_loads(dict(loads=[cold, cold], requests=transfers), mixed, article=True, survey=True)


class ResourcePolicy(unittest.TestCase):
    def test_reject_user_installation_and_noncanonical_lookups(self):
        with patch.object(mactex, "lookup", return_value=Path("/Users/user/texlive/2026")), \
                self.assertRaisesRegex(ValueError, "versioned"):
            mactex.installation()
        for value in ("user/texmf", "/usr/../user", "/a\n/b"):
            with patch.object(mactex.subprocess, "check_output", return_value=value), \
                    self.assertRaisesRegex(ValueError, "ambiguous"):
                mactex.lookup("probe")

    def test_recorded_config_must_match_selection_not_other_paper_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            expected = root / mactex.PUBLIC["pdftexconfig.tex"]
            alternate = root / "texmf-dist/tex/generic/tex-ini-files/pdftexconfig.tex"
            for path, value in ((expected, b"A4"), (alternate, b"Letter")):
                path.parent.mkdir(parents=True)
                path.write_bytes(value)
            with patch.object(mactex, "lookup", return_value=alternate), self.assertRaisesRegex(ValueError, "Wrong"):
                mactex.allowed(expected, root)
            with patch.object(mactex, "lookup", return_value=expected), self.assertRaisesRegex(ValueError, "Wrong"):
                mactex.allowed(alternate, root)
            with patch.object(mactex, "lookup", return_value=expected):
                self.assertTrue(mactex.allowed(expected, root))
            for name in ("texmf-config/tex/notes.tex", "texmf-var/tex/private.lua",
                         "home/texmf-dist/notes.tex", "texmf-dist/../secret.tex"):
                self.assertFalse(mactex.allowed(root / name, root))

    def test_symlink_escape_and_foreign_font_are_rejected(self):
        root = Path("mock-install")
        candidate = root / "texmf-dist/public.sty"
        with patch.object(Path, "resolve", return_value=Path("outside/file.sty")), \
                self.assertRaisesRegex(ValueError, "resource path"):
            mactex.allowed(candidate, root)
        with patch.object(mactex, "lookup", return_value=Path("outside/sample.otf")), \
                self.assertRaisesRegex(ValueError, "Font outside"):
            mactex.font("sample.otf", root)

    def test_only_recorded_public_exceptions_enter_the_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = {key: root / val for key, val in mactex.PUBLIC.items()}
            paths.update({name: root / "texmf-dist" / name for name in
                          ("latex.ltx", "lualatex.ini", "article.cls", "luaotfload-main.lua",
                           "lmroman10-bold.otf", "lmroman10-regular.otf", "lmroman10-italic.otf")})
            for name, path in paths.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(name.encode())
            recorder = root / "native.fls"
            entries = [str(p) for name, p in paths.items() if name != "language.dat"]
            entries.extend([str(root / "texmf-config/private.tex"), str(root / "texmf-var/private.lua")])
            with patch.object(mactex, "lookup", side_effect=paths.__getitem__):
                recorder.write_text("".join(f"INPUT {p}\n" for p in entries))
                with self.assertRaisesRegex(RuntimeError, "Missing recorded"):
                    check.format_resources([recorder], root)
                entries.append(str(paths["language.dat"]))
                recorder.write_text("".join(f"INPUT {p}\n" for p in entries))
                files = check.format_resources([recorder], root)
                self.assertEqual(set(files), paths.keys())

    def test_native_long_lines_are_enabled_without_relaxing_font_checks(self):
        class Stop(Exception):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(check.bench.measurements, "timed_process", side_effect=Stop) as call, \
                    self.assertRaises(Stop):
                check.article_case(root / "test", root, "engine", {"station.tex": b"1"}, {})
            self.assertEqual(call.call_args.args[2]["max_print_line"], "1024")
            log = "LuaHBTeX, Version 1.24.0 LaTeX2e article.cls lmroman10-reg\nular.otf"
            with self.assertRaisesRegex(RuntimeError, "Incomplete"):
                check.inspect(root, "first", 0, log, article=True)
