"""Generate BMC passwords following NIST SP 800-63B.

NIST asks for length over composition rules, so the default is long, random
(``secrets``) and drawn from a wide set. We still guarantee one character from
each class because iDRAC/iLO password policies commonly demand it. Symbols are
limited to ones every BMC web form and Redfish payload accepts (no quotes,
backslash, angle brackets, space).

Length limits differ per BMC: iDRAC accepts up to 20 characters (iDRAC9),
iLO up to 39. The default of 20 works on both.
"""

import secrets
import string

LOWER = string.ascii_lowercase
UPPER = string.ascii_uppercase
DIGITS = string.digits
SYMBOLS = "!#$%&*+-=?@^_"

MIN_LENGTH = 12  # NIST minimum is 8 (15 for single-factor); BMC admin accounts get more
DEFAULT_LENGTH = 20
MAX_LENGTH = 39  # iLO limit; iDRAC callers should keep to 20


def generate_password(length: int = DEFAULT_LENGTH, symbols: bool = True) -> str:
    if not MIN_LENGTH <= length <= MAX_LENGTH:
        raise ValueError(f"length must be between {MIN_LENGTH} and {MAX_LENGTH}")
    classes = [LOWER, UPPER, DIGITS] + ([SYMBOLS] if symbols else [])
    alphabet = "".join(classes)
    chars = [secrets.choice(c) for c in classes]
    chars += [secrets.choice(alphabet) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)
