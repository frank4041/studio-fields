# SPDX-License-Identifier: GPL-3.0-or-later
"""Runs inside Blender, started by tests/run.ps1.

Enables the copy of Studio Fields that run.ps1 placed in a throwaway user-resources folder,
runs the test_* functions of the given files (plus wtest_* ones when a window is open),
appends one line per result to --out, then exits with 0 (all passed) or 1.
"""
import importlib.util
import os
import sys
import time
import traceback

ARGS = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []


def _opt(name, default=None):
    if name in ARGS:
        i = ARGS.index(name)
        return ARGS[i + 1] if i + 1 < len(ARGS) else default
    return default


OUT = _opt('--out')
ONLY = _opt('--only')  # substring filter on "file::test"
WINDOW = '--window' in ARGS
FILES = []
if '--tests' in ARGS:
    for a in ARGS[ARGS.index('--tests') + 1:]:
        if a.startswith('--'):
            break
        FILES.append(a)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # tests can `import sfh`


def log(line):
    print(line, flush=True)
    if OUT:
        with open(OUT, 'a', encoding='utf-8') as f:
            f.write(line + '\n')


def finish(code):
    log(f'SFTEST EXIT {code}')
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


def _in_window(fn):
    """Run fn with the main window as context (window runs only). A test that opens and closes a
    window can leave bpy.context without one: later tests then lose active_object and
    selected_objects, and some property updates crash Blender. So each test gets the main window,
    looked up fresh."""
    import bpy
    wins = list(bpy.context.window_manager.windows) if WINDOW else []
    if not wins:
        return fn()
    with bpy.context.temp_override(window=wins[0], screen=wins[0].screen):
        return fn()


def main():
    import bpy
    import sfh
    try:
        sfh.enable()
    except Exception:
        log('SFTEST FAIL harness::enable\n' + traceback.format_exc())
        return finish(1)
    log(f'SFTEST INFO blender {bpy.app.version_string}, package {sfh.PKG}, window={WINDOW}')
    passed = failed = skipped = 0
    queue = []
    for path in FILES:
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:
            failed += 1
            log(f'SFTEST FAIL {name}::<import>\n' + traceback.format_exc())
            continue
        tests = [(k, v) for k, v in vars(mod).items()
                 if callable(v) and getattr(v, '__module__', None) == mod.__name__
                 and (k.startswith('test_') or k.startswith('wtest_'))]
        tests.sort(key=lambda kv: kv[1].__code__.co_firstlineno)  # definition order
        queue += [(f'{name}::{tname}', tname, fn) for tname, fn in tests]
    # Window tests open and close windows: run them after all the others.
    queue.sort(key=lambda t: t[1].startswith('wtest_'))
    for label, tname, fn in queue:
        if ONLY and ONLY not in label:
            continue
        if tname.startswith('wtest_') and not WINDOW:
            skipped += 1
            log(f'SFTEST SKIP {label}: needs a window (run.ps1 -Window)')
            continue
        t0 = time.perf_counter()
        try:
            _in_window(lambda: (sfh.fresh(), fn()))
            passed += 1
            log(f'SFTEST PASS {label} ({(time.perf_counter() - t0) * 1000:.0f} ms)')
        except sfh.Skip as s:
            skipped += 1
            log(f'SFTEST SKIP {label}: {s}')
        except Exception:
            failed += 1
            log(f'SFTEST FAIL {label}\n' + traceback.format_exc())
    try:
        _in_window(lambda: (sfh.fresh(), sfh.disable()))
        log('SFTEST PASS harness::unregister')
    except Exception:
        failed += 1
        log('SFTEST FAIL harness::unregister\n' + traceback.format_exc())
    log(f'SFTEST SUMMARY passed={passed} failed={failed} skipped={skipped}')
    finish(1 if failed else 0)


def _guarded():
    try:
        main()
    except Exception:
        log('SFTEST FAIL harness::crash\n' + traceback.format_exc())
        finish(1)
    return None


if WINDOW:
    import bpy
    bpy.app.timers.register(_guarded, first_interval=2.0)  # after the window is up
else:
    _guarded()
