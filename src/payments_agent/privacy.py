"""Privacy masking: the gate every piece of free text passes before anyone sees it.

The agent reads dark-web text that can hold customer emails, card numbers and passwords. None of
that may reach the model's summary, the terminal, `report.md` or `report.html`. `scrub` masks it;
`find_violations` is the independent check the renderers and tests run on finished output.
Masking keeps the shape an analyst needs (`a***@shopwave.example`) and drops the secret part.
"""

import re
from collections.abc import Callable

ONION_RE = re.compile(r"\b[a-z2-7]{56}\.onion\b", re.IGNORECASE)
EMAIL_RE = re.compile(
    r"(?<![\w.%+-])([A-Za-z0-9][A-Za-z0-9._%+-]*)@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)"
)
UPI_RE = re.compile(r"(?<![\w.%+-])([A-Za-z0-9][A-Za-z0-9._-]+)@([A-Za-z]{2,20})\b(?![.@\w])")
COMBO_RE = re.compile(
    r"(?<![\w.%+-])([A-Za-z0-9][A-Za-z0-9._%+-]*@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)\s*([:;|])\s*(\S+)"
)
CRED_WORDS = r"password|passwd|pwd|pass|passcode|pin|secret|token|api[_-]?key|apikey|otp"
CRED_RE = re.compile(rf"\b({CRED_WORDS})\s*[:=]\s*\S+", re.IGNORECASE)
CRED_LEFT_RE = re.compile(rf"\b({CRED_WORDS})[ \t]*[:=][ \t]*(?!\[)[^\s│┃|]\S*", re.IGNORECASE)
CVV_RE = re.compile(r"\b(cvv2?|cvc2?|cid|csc)\b\s*[:=]?\s*\d{3,4}\b", re.IGNORECASE)
EXPIRY_RE = re.compile(
    r"\b(exp|expiry|expires|valid thru)\b\s*[:=]?\s*\d{1,2}\s*/\s*\d{2,4}", re.IGNORECASE
)
SECRET_RES = (
    re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{8,}"),
    re.compile(r"\brzp_(?:live|test)_[A-Za-z0-9]{8,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}"),
)
_VALUE = r"(?=\S*[\d!#$%^&*@])\S{4,}"  # a word that looks like a secret: has a digit or symbol
# Words that commonly follow "password" in ordinary talk, so they are not taken as one.
_TALK = (
    "reuse|reused|reset|resets|leak|leaks|leaked|manager|managers|policy|policies|change|"
    "changed|changes|list|lists|field|fields|protected|hash|hashes|hashed|dump|dumps|dumped|"
    "file|files|rotation|length|strength|requirement|requirements|rules|was|were|are|for|from|"
    "with|and|that|this|have|has|had|been|into|less|based|only|login|logins|attempt|attempts|"
    "recovery|expired|expiry|update|updated|updates|security|hint|hints|spray|spraying|cracking|"
    "cracked|breach|breaches|database|stealer|combo|combos|again|once|every|each|after|before|"
    "when|where|which|while|will|would|should|could|must|also|then|than|they|them|their|there|"
    "here|your|same|weak|strong|default|sharing|shared|prompt|prompts|form|forms|page|pages|"
    "field|box|entry|holder|holders|sprayed|protection|guessing|less|wall|walls|alone|itself|"
    "usage|used|using|stuffing|works|worked|matters|travels|leaks"
)
_WORD_VALUE = rf"(?:{_VALUE}|(?!(?:{_TALK})\b)[A-Za-z]{{4,}}\b)"
WORD_CRED_RE = re.compile(
    rf"\b(?:password|passwd|pwd|passcode)\b(?:\s+is)?(?:\s*[-–—]\s*|\s+)(?!\[)({_WORD_VALUE})"
    rf"|\bpass\b(?:\s*[-–—]\s*|\s+)(?!\[)({_VALUE})",
    re.IGNORECASE,
)
LOGIN_PAIR_RE = re.compile(
    r"\b(logins?|creds?|credentials?|acc(?:ount)?s?|user(?:name)?)\b\s*[:=]?\s*"
    r"([^\s/:\[]{2,64})\s*/\s*([^\s/]{3,})",
    re.IGNORECASE,
)
REVERSE_CRED_RE = re.compile(
    rf"(?<!\S)({_VALUE})\s+is\s+(?:the|my|our)\s+(?:password|pass|pwd|passcode)\b",
    re.IGNORECASE,
)
IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
INDIAN_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
CARD_RE = re.compile(r"(?<![\w])(?:\d[ .-]?){12,18}\d(?![\w])")
IPV4_RE = re.compile(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])")
LONG_NUMBER_RE = re.compile(r"(?<![\w+])\+?\d[\d ().-]{8,}\d(?![\w])")
DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
TOKEN_RE = re.compile(r"\b(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{32,}\b")

CARD_MARK = "[card number removed]"
NUMBER_MARK = "[number removed]"
SECRET_MARK = "[secret removed]"


def luhn_ok(digits: str) -> bool:
    """The Luhn checksum every real card number passes."""
    if not digits.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2 == 1:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def mask_email(email: str) -> str:
    """`alice@shopwave.example` -> `a***@shopwave.example`: the domain stays, the person goes."""
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}"


def _digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _card(match: re.Match[str]) -> str:
    return CARD_MARK if 13 <= len(_digits(match.group(0))) <= 19 else match.group(0)


def _long_number(match: re.Match[str]) -> str:
    text = match.group(0)
    if DATE_PREFIX_RE.match(text) or not 10 <= len(_digits(text)) <= 15:
        return text
    return NUMBER_MARK


def _value_removed(match: re.Match[str]) -> str:
    group = 1 if match.group(1) is not None else 2
    whole, start = match.group(0), match.start(group) - match.start(0)
    return whole[:start] + "[removed]" + whole[start + len(match.group(group)) :]


def _pair_removed(match: re.Match[str]) -> str:
    return f"{match.group(1)} [credentials removed]"


def _combo(match: re.Match[str]) -> str:
    return f"{mask_email(match.group(1))}{match.group(2)}[password removed]"


_STEPS: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    (ONION_RE, "[onion address]"),
    (COMBO_RE, _combo),
    (CRED_RE, r"\1: [removed]"),
    (LOGIN_PAIR_RE, _pair_removed),
    (WORD_CRED_RE, _value_removed),
    (REVERSE_CRED_RE, _value_removed),
    (IBAN_RE, "[IBAN removed]"),
    (CVV_RE, r"\1 [removed]"),
    (EXPIRY_RE, r"\1 [removed]"),
    *((pattern, SECRET_MARK) for pattern in SECRET_RES),
    (EMAIL_RE, lambda m: mask_email(m.group(0))),
    (UPI_RE, lambda m: mask_email(m.group(0))),
    (INDIAN_PAN_RE, "[ID removed]"),
    (CARD_RE, _card),
    (IPV4_RE, "[IP removed]"),
    (LONG_NUMBER_RE, _long_number),
    (TOKEN_RE, "[token removed]"),
)


def scrub(text: str) -> str:
    """Mask personal data and secrets in free text. Idempotent: scrubbing twice changes nothing."""
    out = text
    for pattern, replacement in _STEPS:
        out = pattern.sub(replacement, out)
    return out


def _cards_in(text: str) -> bool:
    return any(
        13 <= len(_digits(m.group(0))) <= 19 and luhn_ok(_digits(m.group(0)))
        for m in CARD_RE.finditer(text)
    )


def find_violations(text: str) -> list[str]:
    """The kinds of raw personal data still present (never the values themselves)."""
    checks: tuple[tuple[str, bool], ...] = (
        ("email", EMAIL_RE.search(text) is not None),
        ("upi_handle", UPI_RE.search(text) is not None),
        ("card_number", _cards_in(text)),
        (
            "credential",
            any(
                p.search(text) for p in (CRED_LEFT_RE, WORD_CRED_RE, REVERSE_CRED_RE, LOGIN_PAIR_RE)
            ),
        ),
        ("iban", IBAN_RE.search(text) is not None),
        ("secret_token", any(p.search(text) for p in SECRET_RES)),
        ("cvv", CVV_RE.search(text) is not None),
    )
    return [name for name, found in checks if found]
