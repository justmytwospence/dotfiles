#!/bin/bash
# SwiftBar owns this stream process; no background service is installed.
# The two pmset writes use /etc/sudoers.d/lid-caffeine, managed by chezmoi.
# <bitbar.title>Lid Caffeine</bitbar.title>
# <bitbar.version>1.1</bitbar.version>
# <bitbar.desc>Keep the Mac awake with the lid closed and turn off the built-in backlight.</bitbar.desc>
# <swiftbar.type>streamable</swiftbar.type>
# <swiftbar.runInBash>false</swiftbar.runInBash>
# <swiftbar.hideAbout>true</swiftbar.hideAbout>
# <swiftbar.hideRunInTerminal>true</swiftbar.hideRunInTerminal>
# <swiftbar.hideLastUpdated>true</swiftbar.hideLastUpdated>
# <swiftbar.hideDisablePlugin>true</swiftbar.hideDisablePlugin>

case "${1:-}" in
  on)  exec /usr/bin/sudo -n /usr/bin/pmset -a disablesleep 1 ;;
  off) exec /usr/bin/sudo -n /usr/bin/pmset -a disablesleep 0 ;;
esac

# Keep the stream's stdin free for SwiftBar's menu actions.
IFS= read -r -d '' PYTHON_SOURCE <<'PYTHON' || :
import ctypes as C
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack, contextmanager


P, U, I, L = C.c_void_p, C.c_uint32, C.c_int32, C.c_long
FDCallback = C.CFUNCTYPE(None, P, C.c_ulong, P)
InterestCallback = C.CFUNCTYPE(None, P, U, U, P)
DisplayCallback = C.CFUNCTYPE(None, U, U, P)
BrightnessCallback = C.CFUNCTYPE(None, P, P, P, P, P)
UTF8 = 0x08000100
REFRESH = 30
RETRY_INTERVAL = 0.25
MAX_RETRIES = 20


def framework(name, private=False):
    directory = 'PrivateFrameworks' if private else 'Frameworks'
    return C.CDLL(f'/System/Library/{directory}/{name}.framework/{name}')


def bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, result
    return fn


def checked(status, operation):
    if status != 0:
        raise RuntimeError(f'{operation} failed ({status})')


def valid_level(value):
    return type(value) in (int, float) and 0 <= value <= 1 and math.isfinite(value)


class RunLoop:
    def __init__(self, cf):
        self.cf = cf
        self.loop = bind(cf, 'CFRunLoopGetCurrent', P)()
        self.mode = P.in_dll(cf, 'kCFRunLoopDefaultMode')
        self.run = bind(cf, 'CFRunLoopRunInMode', I, P, C.c_double, C.c_bool)
        self.release = bind(cf, 'CFRelease', None, P)
        self.add = bind(cf, 'CFRunLoopAddSource', None, P, P, P)
        self.remove = bind(cf, 'CFRunLoopRemoveSource', None, P, P, P)
        self.create_fd = bind(cf, 'CFFileDescriptorCreate', P, P, I, C.c_bool, FDCallback, P)
        self.fd_source = bind(cf, 'CFFileDescriptorCreateRunLoopSource', P, P, P, L)
        self.enable_fd = bind(cf, 'CFFileDescriptorEnableCallBacks', None, P, C.c_ulong)
        self.invalidate_fd = bind(cf, 'CFFileDescriptorInvalidate', None, P)
        self.error = None

    def attach(self, stack, source):
        if not source:
            raise RuntimeError('could not create runloop source')
        self.add(self.loop, source, self.mode)
        stack.callback(self.remove, self.loop, source, self.mode)

    def watch_fd(self, stack, fd, consume):
        """Read a nonblocking descriptor; EOF leaves its callback disarmed."""
        @FDCallback
        def ready(ref, _flags, _info):
            try:
                try:
                    chunk = os.read(fd, 8192)
                except BlockingIOError:
                    self.enable_fd(ref, 1)
                    return
                if chunk:
                    consume(chunk)
                    self.enable_fd(ref, 1)
            except Exception as exc:
                self.error = exc

        ref = self.create_fd(None, fd, False, ready, None)
        if not ref:
            raise RuntimeError('could not watch stream descriptor')
        # Keep the ctypes trampoline alive through removal and invalidation.
        stack.callback(lambda: ready)
        stack.callback(self.release, ref)
        stack.callback(self.invalidate_fd, ref)
        source = self.fd_source(None, ref, 0)
        if not source:
            raise RuntimeError('could not create descriptor source')
        stack.callback(self.release, source)
        self.attach(stack, source)
        self.enable_fd(ref, 1)

    def wait(self, timeout):
        self.run(self.mode, timeout, True)
        if self.error is not None:
            raise self.error


class MacDisplayAPI:
    def __init__(self):
        self.cf = cf = framework('CoreFoundation')
        self.io = io = framework('IOKit')
        self.release = bind(cf, 'CFRelease', None, P)
        self.cf_type = bind(cf, 'CFGetTypeID', C.c_ulong, P)
        self.bool_type = bind(cf, 'CFBooleanGetTypeID', C.c_ulong)()
        self.bool_value = bind(cf, 'CFBooleanGetValue', C.c_bool, P)
        self.string = bind(cf, 'CFStringCreateWithCString', P, P, C.c_char_p, U)
        self.match = bind(io, 'IOServiceMatching', P, C.c_char_p)
        self.service = bind(io, 'IOServiceGetMatchingService', U, U, P)
        self.drop = bind(io, 'IOObjectRelease', I, U)
        self.property = bind(io, 'IORegistryEntryCreateCFProperty', P, U, P, P, U)
        self.setup_error = None
        try:
            self.bind_display()
        except (OSError, AttributeError) as exc:
            self.setup_error = f'Display APIs unavailable: {exc}'

    def bind_display(self):
        cg = self.cg = framework('CoreGraphics')
        ds = framework('DisplayServices', private=True)
        self.online = bind(cg, 'CGGetOnlineDisplayList', I, U, C.POINTER(U), C.POINTER(U))
        self.builtin = bind(cg, 'CGDisplayIsBuiltin', U, U)
        lib = cg if hasattr(cg, 'CGDisplayCreateUUIDFromDisplayID') else framework('ColorSync')
        self.display_uuid = bind(lib, 'CGDisplayCreateUUIDFromDisplayID', P, U)
        self.uuid_string = bind(self.cf, 'CFUUIDCreateString', P, P, P)
        self.copy_string = bind(self.cf, 'CFStringGetCString', C.c_bool, P, P, L, U)
        self.get_level = bind(ds, 'DisplayServicesGetBrightness', I, U, C.POINTER(C.c_float))
        self.set_level = bind(ds, 'DisplayServicesSetBrightness', I, U, C.c_float)
        self.register_brightness = bind(ds, 'DisplayServicesRegisterForBrightnessChangeNotifications', I, U, U, BrightnessCallback)
        self.unregister_brightness = bind(ds, 'DisplayServicesUnregisterForBrightnessChangeNotifications', I, U, U)

    def root(self):
        match = self.match(b'IOPMrootDomain')
        return self.service(0, match) if match else 0

    def read_power_state(self):
        def prop(service, name):
            key = self.string(None, name, UTF8)
            if not key:
                return None
            try:
                value = self.property(service, key, None, 0)
                if value:
                    try:
                        if self.cf_type(value) == self.bool_type:
                            return bool(self.bool_value(value))
                    finally:
                        self.release(value)
                return None
            finally:
                self.release(key)

        service = self.root()
        if not service:
            return None, None
        try:
            # AppleClamshellState=True means CLOSED, not that the display is on.
            return prop(service, b'AppleClamshellState'), prop(service, b'SleepDisabled')
        finally:
            self.drop(service)

    def builtin_display(self):
        ids, count = (U * 32)(), U()
        checked(self.online(len(ids), ids, C.byref(count)), 'enumerating displays')
        for display in ids[:count.value]:
            if not self.builtin(display):
                continue
            with ExitStack() as stack:
                ident = self.display_uuid(display)
                if ident:
                    stack.callback(self.release, ident)
                    string = self.uuid_string(None, ident)
                    if string:
                        stack.callback(self.release, string)
                        text = C.create_string_buffer(64)
                        if self.copy_string(string, text, len(text), UTF8):
                            return display, str(uuid.UUID(text.value.decode('ascii')))
            raise RuntimeError('built-in display has no stable UUID')
        return None

    def get_brightness(self, display):
        value = C.c_float()
        checked(self.get_level(display[0], C.byref(value)), 'reading built-in brightness')
        if not valid_level(value.value):
            raise RuntimeError('invalid built-in brightness')
        return value.value

    def set_brightness(self, display, value):
        if self.builtin_display() != display or not valid_level(value):
            raise RuntimeError('built-in display changed before brightness write')
        checked(self.set_level(display[0], value), 'setting built-in brightness')

    def watch_power_and_topology(self, stack, loop, wake):
        io = self.io
        port_create = bind(io, 'IONotificationPortCreate', P, U)
        port_destroy = bind(io, 'IONotificationPortDestroy', None, P)
        source = bind(io, 'IONotificationPortGetRunLoopSource', P, P)
        interest = bind(io, 'IOServiceAddInterestNotification', I, P, U, C.c_char_p, InterestCallback, P, C.POINTER(U))
        add_display = bind(self.cg, 'CGDisplayRegisterReconfigurationCallback', I, DisplayCallback, P)
        drop_display = bind(self.cg, 'CGDisplayRemoveReconfigurationCallback', I, DisplayCallback, P)

        @InterestCallback
        def power(_ref, _service, _message, _argument):
            wake(b'p')

        @DisplayCallback
        def topology(_display, flags, _ref):
            if not flags & 1:  # kCGDisplayBeginConfigurationFlag
                wake(b'd')

        service = self.root()
        if not service:
            raise RuntimeError('IOPMrootDomain unavailable')
        stack.callback(lambda: power)  # retain through notification port teardown
        stack.callback(self.drop, service)
        port = port_create(0)
        if not port:
            raise RuntimeError('could not create IOKit notification port')
        stack.callback(port_destroy, port)
        loop.attach(stack, source(port))
        token = U()
        checked(interest(port, service, b'IOGeneralInterest', power, None, C.byref(token)), 'registering lid notifications')
        stack.callback(self.drop, token.value)
        checked(add_display(topology, None), 'registering display topology notifications')
        stack.callback(drop_display, topology, None)


class BrightnessWatch:
    def __init__(self, api, wake):
        self.api = api
        self.display = None
        # Ignore the notification's possibly stale value; read it on the runloop.
        self.callback = BrightnessCallback(lambda *_args: wake(b'b'))

    def bind(self, display):
        if display == self.display:
            return
        self.close()
        if display is not None:
            did = display[0]
            checked(self.api.register_brightness(did, did, self.callback), 'registering brightness notifications')
            self.display = display

    def close(self):
        if self.display is not None:
            did = self.display[0]
            self.api.unregister_brightness(did, did)
            self.display = None


class RecoveryError(RuntimeError):
    pass


class RecoveryStore:
    def __init__(self, path, boot):
        self.path = Path(path)
        self.boot = boot

    def load(self):
        try:
            record = json.loads(self.path.read_text(encoding='utf-8'))
            if (not isinstance(record, dict) or set(record) != {'v', 'boot', 'display', 'level'}
                    or type(record['v']) is not int or record['v'] != 1
                    or str(uuid.UUID(record['boot'])) != record['boot']
                    or str(uuid.UUID(record['display'])) != record['display']
                    or not valid_level(record['level'])):
                raise ValueError('invalid brightness recovery record')
            if record['boot'] != self.boot:
                self.clear()
                return None
            return record['display'], float(record['level'])
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise RecoveryError(f'cannot load brightness recovery: {exc}') from exc

    def private_directory(self):
        directory = self.path.parent
        directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        if directory.is_symlink():
            raise RecoveryError('brightness recovery directory is a symlink')
        directory.chmod(0o700)
        return directory

    def save(self, display, level):
        if self.load() is not None:
            raise RecoveryError('brightness recovery already pending')
        if str(uuid.UUID(display)) != display or not valid_level(level):
            raise RecoveryError('invalid brightness snapshot')
        fd, temp = tempfile.mkstemp(dir=self.private_directory(), prefix='.brightness-')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump({'v': 1, 'boot': self.boot, 'display': display, 'level': level}, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
        finally:
            Path(temp).unlink(missing_ok=True)

    def clear(self):
        self.path.unlink(missing_ok=True)

    @contextmanager
    def lock(self, timeout=5):
        fd = os.open(self.private_directory() / 'watcher.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RecoveryError('another lid-caffeine watcher is still running') from None
                    time.sleep(min(0.05, max(0, deadline - time.monotonic())))
            yield
        finally:
            os.close(fd)


class DisplayController:
    def __init__(self, api, store):
        self.api = api
        self.store = store
        self.last_open = None

    def reconcile(self, lid_closed, enabled, *, restoring_only=False):
        """Return True to retry, or None when restore-only has no work."""
        if restoring_only and lid_closed is not False:
            return None
        pending = self.store.load()
        if restoring_only and pending is None:
            return None
        if lid_closed is None:
            return pending is not None or enabled is True
        if lid_closed and enabled is not True:
            return False
        display = self.api.builtin_display()
        if display is None:
            return pending is not None or (lid_closed and enabled is True)
        identity = display[1]
        if pending is not None and pending[0] != identity:
            raise RecoveryError('saved brightness belongs to a different built-in display')
        current = self.api.get_brightness(display)
        if not valid_level(current):
            raise RuntimeError('invalid built-in brightness')
        if lid_closed:
            if pending is None:
                if self.last_open and self.last_open[0] == identity:
                    saved = self.last_open[1]
                elif current != 0:
                    saved = current
                else:
                    # Already dark on startup. A closed-lid reading of zero
                    # alone is not evidence the user wants zero on reopening.
                    return False
                self.store.save(identity, saved)
            if current != 0:
                self.api.set_brightness(display, 0.0)
                return self.api.get_brightness(display) != 0
            return False
        if pending is not None:
            saved = pending[1]
            if current != saved:
                self.api.set_brightness(display, saved)
                if abs(self.api.get_brightness(display) - saved) > 0.01:
                    return True
            self.store.clear()
            current = saved
        self.last_open = identity, current
        return False


def safe_text(message):
    return ' '.join(str(message).replace('|', '/').replace('~', '-').split())[:240]


def render_menu(enabled, native_error=None, operation_error=None):
    cup = 'cup.and.saucer.fill' if enabled is True else 'cup.and.saucer'
    status = 'ON' if enabled is True else 'OFF' if enabled is False else 'unknown'
    lines = [f" | sfimage={cup} tooltip='Keep awake with lid closed: {status}'", '---']
    if enabled is True:
        lines.append('Lid-close sleep: DISABLED (stays awake when closed)')
        if not native_error and not operation_error:
            lines.append('Built-in backlight turns off while lid is closed')
    elif enabled is False:
        lines.append('Lid-close sleep: normal (closing lid sleeps)')
    else:
        lines.append('Lid-close sleep: state unavailable')
    if enabled is not True:
        lines.append('Keep awake with lid closed | stdin=on')
    if enabled is not False:
        lines.append('Allow sleep | stdin=off')
    if native_error:
        lines.append(f'Backlight control unavailable: {safe_text(native_error)}')
    if operation_error:
        lines.append(f'Lid Caffeine: {safe_text(operation_error)}')
    return '\n'.join(lines) + '\n'


class MenuStream:
    def __init__(self, out):
        self.out = out
        self.last = None

    def emit(self, enabled, native_error=None, operation_error=None):
        menu = render_menu(enabled, native_error, operation_error)
        if menu != self.last:
            # SwiftBar's default parser keeps the text AFTER the separator.
            self.out.write(('~~~\n' if self.last is not None else '') + menu)
            self.out.flush()
            self.last = menu


class LineInput:
    def __init__(self, command):
        self.command = command
        self.buffer = bytearray()
        self.discard = False
        self.warned = False

    def invalid(self):
        if not self.warned:
            print('lid-caffeine: ignoring unexpected SwiftBar command', file=sys.stderr)
            self.warned = True

    def feed(self, chunk):
        for char in chunk:
            if char != 10:
                if not self.discard:
                    self.buffer.append(char)
                    if len(self.buffer) > 64:
                        self.buffer.clear()
                        self.discard = True
                        self.invalid()
                continue
            if not self.discard:
                if self.buffer in (b'on', b'off'):
                    self.command(self.buffer.decode('ascii'))
                elif self.buffer:
                    self.invalid()
            self.buffer.clear()
            self.discard = False


def set_keep_awake(command):
    result = subprocess.run(['/usr/bin/sudo', '-n', '/usr/bin/pmset', '-a', 'disablesleep',
                             '1' if command == 'on' else '0'], stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=5)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f'pmset exited with status {result.returncode}')


class Watch:
    def __init__(self, api, controller, brightness, menu, toggle=set_keep_awake):
        self.api, self.controller, self.brightness = api, controller, brightness
        self.menu, self.toggle = menu, toggle
        self.state = (None, None)
        self.native_error = api.setup_error
        self.locked = False
        self.action_error = self.display_error = None
        self.retry_at = None
        self.remaining = MAX_RETRIES

    def command(self, command):
        try:
            self.toggle(command)
            self.action_error = None
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            self.action_error = f'could not change lid sleep: {exc}'
            print(f'lid-caffeine: {safe_text(self.action_error)}', file=sys.stderr)
        self.update(external=True)

    def update(self, *, external=False, retry_due=False, mode_only=False):
        state = self.api.read_power_state()
        if external or state != self.state:
            self.remaining = MAX_RETRIES
            self.retry_at = None
        self.state = state
        # A replacement may be able to restore a pending snapshot even if
        # notifications fail. The periodic fallback also only restores; it
        # never starts a new dimming session or resets an exhausted budget.
        restore_only = mode_only or self.native_error is not None
        ready = state[0] is False if restore_only else (retry_due or self.remaining > 0)
        if self.locked and self.retry_at is None and ready:
            self.reconcile_display(restore_only)
        self.menu.emit(state[1], self.native_error, self.action_error or self.display_error)

    def reconcile_display(self, restore_only):
        error = None
        try:
            if not restore_only:
                self.brightness.bind(self.api.builtin_display())
            retry = self.controller.reconcile(*self.state, restoring_only=restore_only)
            if retry is None:
                return
            if retry:
                error = 'waiting for the built-in display or brightness readback'
        except RecoveryError as exc:
            error, retry = str(exc), False
        except (RuntimeError, OSError) as exc:
            error, retry = str(exc), True
        if error is not None and error != self.display_error and (restore_only or not retry):
            print(f'lid-caffeine: {safe_text(error)}', file=sys.stderr)
        self.display_error = error
        if retry and not restore_only:
            if self.remaining:
                self.retry_at = time.monotonic() + RETRY_INTERVAL
            else:
                print(f'lid-caffeine: {safe_text(error)}', file=sys.stderr)

    def retry(self):
        self.retry_at = None
        if self.remaining:
            self.remaining -= 1
            self.update(retry_due=True)

    def shutdown(self):
        if self.locked:
            try:
                self.controller.reconcile(*self.api.read_power_state(), restoring_only=True)
            except (RuntimeError, OSError) as exc:
                print(f'lid-caffeine: pending brightness recovery: {safe_text(exc)}', file=sys.stderr)


def make_pipe(stack):
    r, w = os.pipe()
    stack.callback(os.close, r)
    stack.callback(os.close, w)
    os.set_blocking(r, False)
    os.set_blocking(w, False)
    return r, w


def watch(api, store, stdin_fd=0, out=None, toggle=set_keep_awake):
    parent = os.getppid()
    loop = RunLoop(api.cf)
    with ExitStack() as stack:
        r, w = make_pipe(stack)
        sigr, sigw = make_pipe(stack)
        commands = bytearray()
        events = bytearray()
        signals = bytearray()

        def wake(event):
            try:
                os.write(w, event)
            except OSError:
                # A full pipe already guarantees a wakeup; teardown may close it.
                pass

        loop.watch_fd(stack, r, events.extend)
        loop.watch_fd(stack, sigr, signals.extend)
        stdin_blocking = os.get_blocking(stdin_fd)
        os.set_blocking(stdin_fd, False)
        stack.callback(os.set_blocking, stdin_fd, stdin_blocking)
        loop.watch_fd(stack, stdin_fd, commands.extend)
        for sig in (signal.SIGTERM, signal.SIGINT):
            stack.callback(signal.signal, sig, signal.signal(sig, lambda *_: None))
        stack.callback(signal.set_wakeup_fd, signal.set_wakeup_fd(sigw, warn_on_full_buffer=False))
        brightness = BrightnessWatch(api, wake)
        driver = Watch(api, DisplayController(api, store), brightness, MenuStream(out or sys.stdout), toggle)
        if not driver.native_error:
            try:
                stack.enter_context(store.lock())
                driver.locked = True
                with ExitStack() as registrations:
                    api.watch_power_and_topology(registrations, loop, wake)
                    brightness.bind(api.builtin_display())
                    stack.enter_context(registrations.pop_all())
                stack.callback(brightness.close)
            except (RuntimeError, OSError, AttributeError) as exc:
                driver.native_error = str(exc)
        if driver.native_error:
            print(f'lid-caffeine: {safe_text(driver.native_error)}', file=sys.stderr)
        lines = LineInput(driver.command)
        try:
            driver.update(external=True)
            refresh_at = time.monotonic() + REFRESH
            while os.getppid() == parent:
                deadline = min(refresh_at, driver.retry_at or refresh_at)
                loop.wait(max(0.001, deadline - time.monotonic()))
                if signal.SIGTERM in signals or signal.SIGINT in signals:
                    break
                if commands:
                    lines.feed(commands)
                    commands.clear()
                now = time.monotonic()
                if driver.retry_at is not None and now >= driver.retry_at:
                    driver.retry()
                if now >= refresh_at:
                    refresh_at = now + REFRESH
                    driver.update(mode_only=True)
                if events:
                    driver.update(external=b'd' in events)
                    events.clear()
        except BrokenPipeError:
            pass
        finally:
            driver.shutdown()


def probe(api, out):
    lid, enabled = api.read_power_state()
    print(f'lid_closed={lid} SleepDisabled={enabled}', file=out)
    if api.setup_error:
        raise RuntimeError(api.setup_error)
    display = api.builtin_display()
    print(f'built_in_display={display} brightness={api.get_brightness(display) if display else None}', file=out)
    print('DisplayServices brightness and notification symbols available', file=out)
    return 0 if lid is not None and enabled is not None else 1


def main(argv):
    if argv not in ([], ['--probe']):
        print('usage: lid-caffeine.30s.sh [on|off|--probe]', file=sys.stderr)
        return 2
    if sys.platform != 'darwin':
        print('lid-caffeine: native lid/backlight APIs require macOS', file=sys.stderr)
        return 1
    try:
        api = MacDisplayAPI()
        if argv:
            return probe(api, sys.stdout)
        boot = str(uuid.UUID(subprocess.check_output(
            ['/usr/sbin/sysctl', '-n', 'kern.bootsessionuuid'], text=True, timeout=5).strip()))
        watch(api, RecoveryStore(Path.home() / '.local/state/lid-caffeine/brightness.json', boot))
    except (OSError, RuntimeError, ValueError, AttributeError, subprocess.SubprocessError) as exc:
        print(f'lid-caffeine: {safe_text(exc)}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[2:]))
PYTHON
exec /usr/bin/python3 -uc "$PYTHON_SOURCE" "$0" "$@"
