#!/usr/bin/env python3
"""Shared ownership claims and the launch queue: who holds a shared slot, since when, and whether that holder still runs.

    python tools/shared_claims.py status        (--help lists the rest)

The code and its documentation are the shared core's, `modding_harness/shared_claims.py` beside this file: the Skyrim and
the X4 toolkit wait for each other through it. This entry point stays because sessions, launchers and other toolkits call
it by this path or import it as `shared_claims`; both get the core's module itself, so there is one set of rules.
"""
import importlib.util
import sys
from pathlib import Path


def _core():
    # By path: a caller may have imported another copy of `modding_harness` already.
    path = Path(__file__).resolve().parent / "modding_harness" / "shared_claims.py"
    spec = importlib.util.spec_from_file_location("_core_shared_claims", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_module = _core()
if __name__ == "__main__":
    sys.exit(_module.main())
if __name__ in sys.modules:
    sys.modules[__name__] = _module             # `import shared_claims`
globals().update({name: value for name, value in vars(_module).items() if not name.startswith("__")})     # loaded by path
