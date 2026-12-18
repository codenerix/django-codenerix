"""Metadata of the distributions installed in the running environment.

Not a test module (no test_ prefix): shared by test files that must not import
each other's optional dependencies, such as ldap3.
"""

import importlib.metadata
import sysconfig


def installed_distribution(name: str) -> importlib.metadata.Distribution:
    # The metadata installed in the running environment (what pip and uv read),
    # not the first match on sys.path: "" and the editable .pth put the checkout
    # there, where an old setup.py develop may have left a stale *.egg-info
    paths = sorted({sysconfig.get_paths()["purelib"], sysconfig.get_paths()["platlib"]})
    found = list(importlib.metadata.distributions(name=name, path=paths))
    assert len(found) == 1, (
        f"expected one installed distribution of {name} in {paths}, found "
        f"{len(found)}: {[d.metadata['Version'] for d in found]}"
    )
    return found[0]
