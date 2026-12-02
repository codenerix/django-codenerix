"""Upper bounds on dependencies, read from the installed django-codenerix metadata.

uv.lock pins exact versions, so a bound removed from pyproject.toml leaves the
locked environment unchanged: only the metadata shows it.
"""

import pyotp
from packaging.requirements import Requirement

from codenerix.tests.dist_metadata import installed_distribution


def _requirement(name: str) -> Requirement:
    requires = [Requirement(r) for r in installed_distribution("django-codenerix").requires or []]
    found = [r for r in requires if r.name == name]
    assert len(found) == 1, [str(r) for r in found]
    return found[0]


def test_pyotp_below_2_12() -> None:
    # pyotp 2.12 refuses an interval above 120 s; the mail OTP uses OTP_BYMAIL_INTERVAL (300)
    specifier = _requirement("pyotp").specifier
    assert not specifier.contains("2.12.0")
    assert specifier.contains("2.10.0")


def test_installed_pyotp_accepts_the_mail_interval() -> None:
    assert pyotp.TOTP(pyotp.random_base32(), interval=300).now().isdigit()
