"""Make pytest honest about this repo's print-and-aggregate test style.

Every skill test script under .claude/skills/*/scripts/tests shares one shape: a
`check(name, cond)` helper that prints PASS/FAIL and either returns the verdict or
appends to a module-level `_fail` list, plus a `main()` that prints a summary and
returns an exit code. Both runners read those signals; pytest reads neither — it
discards a test function's return value and never looks at a module global. Measured
before this file existed: a suite copy in which EVERY check was forced to fail still
reported `14 passed` under pytest, and `python -m pytest` over the whole tree collected
0 tests because the files are named with hyphens.

Two hooks close both holes without rewriting a thousand `check()` calls:

* a test function returning False — the `ok &= check(...); return ok` style — fails;
* a test that grows its module's `_fail` list — the `check()` appends style — fails,
  naming the checks that broke.

Style is per-file and both exist here (psm-validate returns, psm-setup appends), so the
hook watches whichever signal the module actually uses.
"""

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_pyfunc_call(pyfuncitem):
    """Call the test, then fail it on the signals pytest would normally drop."""
    failures = getattr(pyfuncitem.module, "_fail", None)
    before = len(failures) if isinstance(failures, list) else 0

    kwargs = {name: pyfuncitem.funcargs[name] for name in pyfuncitem._fixtureinfo.argnames}
    result = pyfuncitem.obj(**kwargs)

    if result is False:
        raise AssertionError(
            f"{pyfuncitem.name} mengembalikan False — ada check() yang gagal "
            f"(nilai return function diabaikan pytest, jadi diperiksa di sini)"
        )

    if isinstance(failures, list) and len(failures) > before:
        raise AssertionError(
            "check() gagal: " + "; ".join(str(name) for name in failures[before:])
        )

    return True
