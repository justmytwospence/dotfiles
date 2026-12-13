"""Contract tests and read-only Mac smoke tests for the lid-caffeine watcher."""
import ast
import contextlib
import io
import math
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock


PLUGIN = (Path(__file__).resolve().parents[1] / "dot_config/swiftbar/plugins/"
          "executable_lid-caffeine.30s.sh")
START = "IFS= read -r -d '' PYTHON_SOURCE <<'PYTHON' || :\n"
END = "\nPYTHON\n"
BOOT = "20498a9d-cb8b-4391-a87c-4d466899c01f"
NEXT_BOOT = "79310f47-0cd4-477a-ba16-ee44621f1ddb"
DISPLAY = "73014459-0891-4f5e-957c-53da98fe3fad"


def embedded_source():
    shell = PLUGIN.read_text()
    if shell.count(START) != 1:
        raise AssertionError("missing or repeated embedded Python start marker")
    source = shell.split(START, 1)[1]
    if END not in source:
        raise AssertionError("missing embedded Python end marker")
    return source.split(END, 1)[0] + "\n"


def load_plugin():
    source = embedded_source()
    module = types.ModuleType("lid_caffeine_test_plugin")
    module.__file__ = str(PLUGIN)
    exec(compile(source, str(PLUGIN), "exec"), module.__dict__)
    return module


class FakeAPI:
    def __init__(self, brightness=0.6):
        self.display = (1, "internal-uuid")
        self.level = brightness
        self.writes = []
        self.fail_read = False
        self.fail_write = False
        self.ignore_write = False

    def builtin_display(self):
        return self.display

    def get_brightness(self, display):
        if self.fail_read:
            raise RuntimeError("read failed")
        if display != self.display:
            raise AssertionError("read from unverified display")
        return self.level

    def set_brightness(self, display, value):
        if display != self.display or display is None:
            raise AssertionError("write to unverified display")
        self.writes.append((display, value))
        if self.fail_write:
            raise RuntimeError("write failed")
        if not self.ignore_write:
            self.level = value


class FakeStore:
    def __init__(self, record=None):
        self.record = record
        self.fail_save = False
        self.saved = []

    def load(self):
        return self.record

    def save(self, uuid, level):
        if self.fail_save:
            raise RuntimeError("save failed")
        self.saved.append((uuid, level))
        self.record = (uuid, level)

    def clear(self):
        self.record = None

    @contextlib.contextmanager
    def lock(self, timeout=5):
        yield


class PluginMixin:
    @classmethod
    def setUpClass(cls):
        cls.plugin = load_plugin()


class EmbeddedTests(PluginMixin, unittest.TestCase):
    def test_python_39_syntax_and_import_without_native_initialization(self):
        ast.parse(embedded_source(), feature_version=(3, 9))
        self.assertTrue(callable(self.plugin.DisplayController))

    def test_menu_icons_actions_and_degraded_state(self):
        on = self.plugin.render_menu(True)
        off = self.plugin.render_menu(False)
        self.assertTrue(on.endswith("\n"))
        self.assertTrue(off.endswith("\n"))
        self.assertIn("sfimage=cup.and.saucer.fill", on.splitlines()[0])
        self.assertIn("sfimage=cup.and.saucer", off.splitlines()[0])
        self.assertNotIn("cup.and.saucer.fill", off.splitlines()[0])
        self.assertNotIn("color=", on + off)
        self.assertIn("stdin=off", on)
        self.assertIn("stdin=on", off)
        self.assertIn("Built-in backlight turns off while lid is closed", on)
        degraded = self.plugin.render_menu(True, native_error="missing API")
        self.assertIn("Backlight control unavailable", degraded)
        self.assertIn("missing API", degraded)
        self.assertNotIn("Built-in backlight turns off while lid is closed", degraded)
        self.assertIn("stdin=off", degraded)

    def test_error_text_cannot_inject_menu_markup(self):
        menu = self.plugin.render_menu(True, operation_error="bad\nInjected | bash=evil")
        self.assertNotIn("\nInjected", menu)
        self.assertNotIn("| bash=evil", menu)
        self.assertEqual(menu.count(" | "), 2)

    def test_stream_initial_change_dedup_and_flush(self):
        class Output(io.StringIO):
            def __init__(self):
                super().__init__()
                self.flushes = 0

            def flush(self):
                self.flushes += 1
                super().flush()

        out = Output()
        stream = self.plugin.MenuStream(out)
        stream.emit(False)
        first = out.getvalue()
        self.assertEqual(first, self.plugin.render_menu(False))
        stream.emit(False)
        self.assertEqual(out.getvalue(), first)
        stream.emit(True)
        chunks = out.getvalue().split("~~~\n")
        self.assertEqual(chunks, [first, self.plugin.render_menu(True)])
        self.assertGreaterEqual(out.flushes, 2)

    def test_input_buffers_commands_and_ignores_invalid(self):
        commands = []
        parser = self.plugin.LineInput(commands.append)
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            parser.feed(b"o")
            self.assertEqual(commands, [])
            parser.feed(b"n\noff\ninvalid\ninvalid\n")
        self.assertEqual(commands, ["on", "off"])
        self.assertEqual(errors.getvalue().count("unexpected SwiftBar command"), 1)


class ControllerTests(PluginMixin, unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.store = FakeStore()
        self.controller = self.plugin.DisplayController(self.api, self.store)

    def reconcile(self, closed, enabled, **kwargs):
        return self.controller.reconcile(closed, enabled, **kwargs)

    def test_inactive_states_do_not_dim(self):
        self.reconcile(False, True)
        self.reconcile(True, False)
        self.assertEqual(self.api.writes, [])
        self.assertIsNone(self.store.record)

    def test_close_restore_and_subsequent_user_change(self):
        self.reconcile(False, True)
        self.reconcile(True, True)
        self.assertEqual(self.store.record, ("internal-uuid", 0.6))
        self.assertEqual(self.api.level, 0)
        self.reconcile(False, True)
        self.assertAlmostEqual(self.api.level, 0.6)
        self.assertIsNone(self.store.record)
        self.api.level = 0.35
        self.reconcile(False, True)
        self.reconcile(True, True)
        self.reconcile(False, True)
        self.assertAlmostEqual(self.api.level, 0.35)

    def test_zero_and_fractional_values_survive(self):
        for level in (0.0, 0.12345):
            with self.subTest(level=level):
                api, store = FakeAPI(level), FakeStore()
                controller = self.plugin.DisplayController(api, store)
                controller.reconcile(False, True)
                controller.reconcile(True, True)
                self.assertEqual(store.record, ("internal-uuid", level))
                controller.reconcile(False, True)
                self.assertAlmostEqual(api.level, level)
                self.assertIsNone(store.record)

    def test_repeated_close_and_ambient_change_preserve_snapshot(self):
        self.reconcile(False, True)
        self.reconcile(True, True)
        self.reconcile(True, True)
        self.api.level = 0.4
        self.reconcile(True, True)
        self.assertEqual(self.api.level, 0)
        self.assertEqual(self.store.record, ("internal-uuid", 0.6))
        self.reconcile(False, True)
        self.assertAlmostEqual(self.api.level, 0.6)

    def test_disabled_closed_defers_restore_until_open(self):
        self.reconcile(False, True)
        self.reconcile(True, True)
        self.reconcile(True, False)
        self.assertEqual(self.api.level, 0)
        self.assertIsNotNone(self.store.record)
        self.reconcile(False, False)
        self.assertAlmostEqual(self.api.level, 0.6)
        self.assertIsNone(self.store.record)

    def test_offline_then_rediscovered_with_new_numeric_id(self):
        self.store.record = ("internal-uuid", 0.7)
        self.api.display = None
        self.assertTrue(self.reconcile(False, False))
        self.assertEqual(self.api.writes, [])
        self.api.display = (42, "internal-uuid")
        self.reconcile(False, False)
        self.assertEqual(self.api.writes[-1], ((42, "internal-uuid"), 0.7))
        self.assertIsNone(self.store.record)

    def test_mismatched_uuid_never_restores_or_discards_record(self):
        self.store.record = ("other-display", 0.7)
        with self.assertRaises(self.plugin.RecoveryError):
            self.reconcile(False, True)
        self.assertEqual(self.api.writes, [])
        self.assertEqual(self.store.record, ("other-display", 0.7))

    def test_unknown_lid_never_writes(self):
        self.store.record = ("internal-uuid", 0.7)
        self.reconcile(None, True)
        self.assertEqual(self.api.writes, [])
        self.assertIsNotNone(self.store.record)

    def test_save_failure_prevents_dimming(self):
        self.reconcile(False, True)
        self.store.fail_save = True
        with self.assertRaises(RuntimeError):
            self.reconcile(True, True)
        self.assertEqual(self.api.writes, [])

    def test_restore_failure_retains_record(self):
        self.store.record = ("internal-uuid", 0.7)
        self.api.fail_write = True
        with self.assertRaises(RuntimeError):
            self.reconcile(False, False)
        self.assertIsNotNone(self.store.record)

    def test_failed_readback_does_not_clear_record(self):
        self.store.record = ("internal-uuid", 0.7)
        self.api.level = 0
        self.api.ignore_write = True
        self.assertTrue(self.reconcile(False, False))
        self.assertIsNotNone(self.store.record)

    def test_restoring_only_never_starts_new_dimming(self):
        self.reconcile(False, True)
        self.reconcile(True, True, restoring_only=True)
        self.assertEqual(self.api.writes, [])
        self.assertIsNone(self.store.record)

    def test_restart_while_closed_preserves_original(self):
        self.reconcile(False, True)
        self.reconcile(True, True)
        restarted = self.plugin.DisplayController(self.api, self.store)
        restarted.reconcile(True, True)
        restarted.reconcile(True, True, restoring_only=True)
        self.assertEqual(self.store.record, ("internal-uuid", 0.6))
        restarted.reconcile(False, False, restoring_only=True)
        self.assertEqual(self.api.level, 0.6)
        self.assertIsNone(self.store.record)

    def test_closed_startup_at_zero_does_not_take_ownership_of_backlight(self):
        self.api.level = 0
        self.reconcile(True, True)
        self.assertIsNone(self.store.record)
        self.api.level = 0.8
        self.reconcile(False, True)
        self.assertEqual(self.api.level, 0.8)
        self.assertEqual(self.api.writes, [])

    def test_read_failure_prevents_dimming_even_with_cached_brightness(self):
        self.reconcile(False, True)
        self.api.fail_read = True
        with self.assertRaises(RuntimeError):
            self.reconcile(True, True)
        self.assertEqual(self.api.writes, [])
        self.assertIsNone(self.store.record)


class RecoveryStoreTests(PluginMixin, unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "private" / "brightness.json"
        self.store = self.plugin.RecoveryStore(self.path, BOOT)

    def test_round_trip_private_file_and_zero(self):
        self.assertIsNone(self.store.load())
        self.store.save(DISPLAY, 0.0)
        self.assertEqual(self.store.load(), (DISPLAY, 0.0))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode) & 0o077, 0)
        self.store.clear()
        self.assertIsNone(self.store.load())

    def test_stale_boot_does_not_restore(self):
        self.store.save(DISPLAY, 0.7)
        other = self.plugin.RecoveryStore(self.path, NEXT_BOOT)
        self.assertIsNone(other.load())
        self.assertFalse(self.path.exists())

    def test_save_never_replaces_pending_record(self):
        self.store.save(DISPLAY, 0.7)
        before = self.path.read_bytes()
        with self.assertRaises(self.plugin.RecoveryError):
            self.store.save(DISPLAY, 0)
        self.assertEqual(self.path.read_bytes(), before)

    def test_malformed_state_is_not_silently_accepted(self):
        self.path.parent.mkdir(parents=True)
        for content in ("{", "[]", "{}"):
            with self.subTest(content=content):
                self.path.write_text(content)
                with self.assertRaises(self.plugin.RecoveryError):
                    self.store.load()

    def test_invalid_values_cannot_be_saved(self):
        for value in (True, False, -0.1, 1.1, math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                with self.assertRaises((ValueError, RuntimeError)):
                    self.store.save(DISPLAY, value)
                self.assertIsNone(self.store.load())

    def test_lock_excludes_second_store(self):
        other = self.plugin.RecoveryStore(self.path, BOOT)
        with self.store.lock(timeout=0.1):
            with self.assertRaises((TimeoutError, RuntimeError)):
                with other.lock(timeout=0.1):
                    self.fail("second lock unexpectedly acquired")


class DriverTests(PluginMixin, unittest.TestCase):
    def setUp(self):
        self.api = Mock(setup_error=None)
        self.api.read_power_state.return_value = (False, False)
        self.controller, self.brightness, self.menu, self.toggle = (Mock() for _ in range(4))
        self.controller.reconcile.return_value = False
        self.driver = self.plugin.Watch(self.api, self.controller, self.brightness,
                                        self.menu, self.toggle)
        self.driver.locked = True

    def test_commands_reread_actual_state_and_report_failure(self):
        self.api.read_power_state.return_value = (False, True)
        self.driver.command("on")
        self.toggle.assert_called_once_with("on")
        self.menu.emit.assert_called_with(True, None, None)
        self.toggle.side_effect = RuntimeError("sudo rejected the change")
        with contextlib.redirect_stderr(io.StringIO()):
            self.driver.command("off")
        self.menu.emit.assert_called_with(True, None, "could not change lid sleep: sudo rejected the change")

    def test_mode_refresh_without_a_subprocess(self):
        self.driver.update(external=True)
        self.menu.emit.assert_called_with(False, None, None)
        self.controller.reconcile.reset_mock()
        self.driver.update(mode_only=True)
        self.controller.reconcile.assert_called_once_with(False, False, restoring_only=True)
        self.api.read_power_state.return_value = (False, True)
        self.driver.update(mode_only=True)
        self.controller.reconcile.assert_called_with(False, True, restoring_only=True)
        self.menu.emit.assert_called_with(True, None, None)
        self.toggle.assert_not_called()

    def test_lock_failure_keeps_toggle_without_permitting_display_access(self):
        self.driver.native_error = "watcher lock unavailable"
        self.driver.locked = False
        self.driver.command("on")
        self.driver.shutdown()
        self.toggle.assert_called_once_with("on")
        self.controller.reconcile.assert_not_called()
        self.brightness.bind.assert_not_called()
        self.menu.emit.assert_called_with(False, "watcher lock unavailable", None)

    def test_failed_registration_never_dims_but_recovers_pending_brightness(self):
        display = FakeAPI(0.0)
        store = FakeStore(("internal-uuid", 0.7))
        self.driver.controller = self.plugin.DisplayController(display, store)
        self.driver.native_error = "registration failed"
        self.api.read_power_state.return_value = (True, True)
        self.driver.update(external=True)
        self.assertEqual(display.writes, [])
        self.api.read_power_state.return_value = (False, True)
        self.driver.update(mode_only=True)
        self.assertEqual(display.level, 0.7)
        self.assertIsNone(store.record)
        self.brightness.bind.assert_not_called()
        self.menu.emit.assert_called_with(True, "registration failed", None)

    def test_slow_open_lid_refresh_restores_after_fast_retries_exhaust(self):
        display = FakeAPI(0.0)
        display.ignore_write = True
        store = FakeStore(("internal-uuid", 0.7))
        self.driver.controller = self.plugin.DisplayController(display, store)
        self.driver.update(external=True)
        with contextlib.redirect_stderr(io.StringIO()):
            for _ in range(self.plugin.MAX_RETRIES):
                self.driver.retry()
        self.assertIsNotNone(store.record)
        self.assertIsNone(self.driver.retry_at)
        self.assertEqual(self.driver.remaining, 0)
        display.ignore_write = False
        self.driver.update(mode_only=True)
        self.assertEqual(display.level, 0.7)
        self.assertIsNone(store.record)
        self.assertEqual(self.driver.remaining, 0)

    def test_bounded_retries_coalesce_notifications_and_rearm_on_topology(self):
        self.controller.reconcile.return_value = True
        self.driver.update(external=True)
        self.assertIsNotNone(self.driver.retry_at)
        for _ in range(4):
            self.driver.update()
        self.assertEqual(self.controller.reconcile.call_count, 1)
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            for _ in range(self.plugin.MAX_RETRIES):
                self.driver.retry()
        self.assertIn("waiting for the built-in display", errors.getvalue())
        self.assertIsNone(self.driver.retry_at)
        count = self.controller.reconcile.call_count
        self.driver.update()
        self.assertEqual(self.controller.reconcile.call_count, count)
        self.controller.reconcile.return_value = False
        self.driver.update(external=True)
        self.controller.reconcile.assert_called_with(False, False, restoring_only=False)
        self.menu.emit.assert_called_with(False, None, None)

    def test_shutdown_checks_fresh_lid_state_and_only_restores(self):
        self.api.read_power_state.return_value = (True, False)
        self.driver.shutdown()
        self.controller.reconcile.assert_called_once_with(True, False, restoring_only=True)

    def test_probe_uses_only_read_methods(self):
        display = (1, DISPLAY)
        self.api.builtin_display.return_value = display
        self.api.get_brightness.return_value = 0.4
        out = io.StringIO()
        self.assertEqual(self.plugin.probe(self.api, out), 0)
        self.assertIn("brightness=0.4", out.getvalue())
        self.assertEqual([call[0] for call in self.api.mock_calls],
                         ["read_power_state", "builtin_display", "get_brightness"])


@unittest.skipUnless(sys.platform == "darwin", "macOS runloop and notifications")
class NativeSmokeTests(PluginMixin, unittest.TestCase):
    def test_event_registrations_and_pipe_read(self):
        plugin = self.plugin
        api = plugin.MacDisplayAPI()
        if api.setup_error:
            self.skipTest(api.setup_error)
        display = api.builtin_display()
        if display is None:
            self.skipTest("no online built-in display")
        loop = plugin.RunLoop(api.cf)
        values = []
        with contextlib.ExitStack() as stack:
            reader, writer = plugin.make_pipe(stack)
            loop.watch_fd(stack, reader, values.append)
            api.watch_power_and_topology(stack, loop, lambda _: None)
            brightness = plugin.BrightnessWatch(api, lambda _: None)
            brightness.bind(display)
            stack.callback(brightness.close)
            os.write(writer, b"on\n")
            for _ in range(5):
                loop.wait(0.03)
                if values:
                    break
        self.assertEqual(values, [b"on\n"])
        self.assertIsNone(brightness.display)

    def test_eof_disarms_only_that_descriptor(self):
        plugin = self.plugin
        loop = plugin.RunLoop(plugin.framework("CoreFoundation"))
        values = []
        with contextlib.ExitStack() as stack:
            reader, writer = os.pipe()
            stack.callback(os.close, reader)
            os.close(writer)
            loop.watch_fd(stack, reader, values.append)
            other_reader, other_writer = plugin.make_pipe(stack)
            loop.watch_fd(stack, other_reader, values.append)
            os.write(other_writer, b"off\n")
            for _ in range(5):
                loop.wait(0.03)
            self.assertEqual(values, [b"off\n"])
            # kCFRunLoopRunTimedOut: an EOF callback was not re-enabled.
            self.assertEqual(loop.run(loop.mode, 0.01, True), 3)


    def test_stream_retains_toggle_and_stops_on_sigterm_after_registration_failure(self):
        # Run the real CF loop in a subprocess so the signal handlers and fd
        # flags never affect the test runner. All display/sleep I/O is fake.
        script = "__name__ = 'lid_caffeine_smoke'\n" + embedded_source() + """
class FakeEventAPI:
    cf = framework('CoreFoundation')
    setup_error = None
    enabled = False

    def read_power_state(self):
        return False, self.enabled

    def watch_power_and_topology(self, *_args):
        raise RuntimeError('synthetic registration failure')

api = FakeEventAPI()
def toggle(command):
    assert command == 'on'
    api.enabled = True
    os.kill(os.getpid(), signal.SIGTERM)

with tempfile.TemporaryDirectory() as temp:
    watch(api, RecoveryStore(Path(temp) / 'brightness.json', 'unused'), toggle=toggle)
"""
        result = subprocess.run([sys.executable, "-B", "-c", script], input="on\n",
                                text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        before, after = result.stdout.split("~~~\n")
        self.assertIn("closed: OFF", before)
        self.assertIn("closed: ON", after)
        self.assertIn("Backlight control unavailable: synthetic registration failure", after)


class ShellActionTests(unittest.TestCase):
    def test_actions_call_only_scoped_sudo_and_propagate_status(self):
        shell = PLUGIN.read_text()
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "calls"
            stub = Path(directory) / "sudo"
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALL_LOG"\nexit "$RESULT"\n')
            stub.chmod(0o755)
            self.assertIn("/usr/bin/sudo -n", shell)
            shell = shell.replace("/usr/bin/sudo", str(stub))
            for action, value, status in (("on", "1", 0), ("off", "0", 0),
                                          ("on", "1", 13)):
                env = dict(os.environ, CALL_LOG=str(log), RESULT=str(status))
                result = subprocess.run(["/bin/bash", "-s", "--", action],
                                        input=shell, text=True, capture_output=True,
                                        env=env, timeout=5)
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(log.read_text().splitlines()[-1],
                                 "-n /usr/bin/pmset -a disablesleep " + value)


if __name__ == "__main__":
    unittest.main()
