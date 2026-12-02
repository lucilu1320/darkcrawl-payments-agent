"""Privacy masking: no email, card, credential or other personal datum survives `scrub`."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from payments_agent.privacy import find_violations, luhn_ok, mask_email, scrub

LOCAL = st.from_regex(r"[a-z][a-z0-9._]{2,15}", fullmatch=True)
DOMAIN = st.sampled_from(["shopwave.example", "mail.example", "corp.example.co"])
FILLER = st.text(alphabet="abcdefghijklmnopqrstuvwxyz ,.!", max_size=40)


def _luhn_complete(prefix: str) -> str:
    """The digit that makes `prefix` + digit pass the Luhn check."""
    for digit in "0123456789":
        if luhn_ok(prefix + digit):
            return prefix + digit
    raise AssertionError("unreachable")


CARD = (
    st.integers(min_value=12, max_value=18)
    .flatmap(lambda n: st.from_regex(rf"[3-6][0-9]{{{n - 1}}}", fullmatch=True))
    .map(_luhn_complete)
)


def _grouped(card: str, sep: str) -> str:
    return sep.join(card[i : i + 4] for i in range(0, len(card), 4))


@settings(max_examples=150)
@given(LOCAL, DOMAIN, FILLER, FILLER)
def test_emails_never_survive(local: str, domain: str, before: str, after: str) -> None:
    email = f"{local}@{domain}"
    out = scrub(f"{before} {email} {after}")
    assert email not in out
    assert f"{local[0]}***@{domain}" in out
    assert find_violations(out) == []


@settings(max_examples=150)
@given(CARD, st.sampled_from(["", " ", "-", "."]), FILLER)
def test_card_numbers_never_survive(card: str, sep: str, filler: str) -> None:
    shown = _grouped(card, sep) if sep else card
    out = scrub(f"{filler} fresh {shown} {filler}")
    assert card not in re.sub(r"[ .-]", "", out)
    assert find_violations(out) == []


@settings(max_examples=150)
@given(LOCAL, DOMAIN, st.from_regex(r"[A-Za-z0-9!#$%]{6,20}", fullmatch=True))
def test_combo_list_lines_lose_the_password(local: str, domain: str, password: str) -> None:
    for sep in (":", ";", "|"):
        out = scrub(f"combo {local}@{domain}{sep}{password} end")
        assert password not in out
        assert find_violations(out) == []


@settings(max_examples=100)
@given(
    st.sampled_from(["password", "pass", "pwd", "token", "api_key", "secret", "otp"]),
    st.from_regex(r"[A-Za-z0-9]{6,24}", fullmatch=True),
)
def test_keyword_credentials_lose_their_value(word: str, value: str) -> None:
    out = scrub(f"login {word}: {value} ok")
    assert value not in out
    assert find_violations(out) == []


def test_cvv_and_expiry_are_removed() -> None:
    out = scrub("card cvv 123 exp 12/27 and cvc2: 9876")
    assert "123" not in out and "12/27" not in out and "9876" not in out


def test_secret_tokens_and_ids_are_removed() -> None:
    text = (
        "keys sk_live_abcDEF1234567890 rzp_live_ABCdef123456 AKIAABCDEFGHIJKLMNOP "
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.c2lnbmF0dXJlLXZhbHVl "
        "pan ABCDE1234F upi rahul.k@okaxis ip 192.168.10.20 aadhaar 2345 6789 0123 "
        "phone +91 98765 43210"
    )
    out = scrub(text)
    for secret in (
        "sk_live_abcDEF1234567890",
        "rzp_live_ABCdef123456",
        "AKIAABCDEFGHIJKLMNOP",
        "eyJhbGciOiJIUzI1NiJ9",
        "ABCDE1234F",
        "rahul.k@okaxis",
        "192.168.10.20",
        "2345 6789 0123",
        "98765 43210",
    ):
        assert secret not in out, secret
    assert "r***@okaxis" in out


def test_onion_addresses_are_not_echoed_in_free_text() -> None:
    host = "a" * 56 + ".onion"
    assert host not in scrub(f"visit http://{host}/shop now")


def test_dates_and_plain_numbers_survive() -> None:
    text = "posted 2026-11-20 10:42, 120000 rows, order 4521, price 25 usd"
    assert scrub(text) == text


def test_mask_email_keeps_first_letter_and_domain() -> None:
    assert mask_email("alice@shopwave.example") == "a***@shopwave.example"


def test_find_violations_flags_raw_data() -> None:
    assert find_violations("write to bob@shopwave.example")
    assert find_violations("4111 1111 1111 1111")
    assert find_violations("password: hunter22")
    assert find_violations("b***@shopwave.example and 4111 1111") == []


def test_scrub_is_idempotent() -> None:
    once = scrub("bob@shopwave.example:pw12345 card 4111111111111111 cvv 123")
    assert scrub(once) == once


def test_a_masked_value_wrapped_onto_the_next_table_line_is_not_a_violation() -> None:
    assert find_violations("card password:    │\n│    │ [removed] next") == []
    assert find_violations("password: hunter22") == ["credential"]


SECRET_WORD = st.from_regex(r"[a-z]{3,8}[0-9!#$%]{1,4}[A-Za-z]{0,4}", fullmatch=True)


@settings(max_examples=150)
@given(
    SECRET_WORD,
    st.sampled_from(
        [
            "password {}",
            "pass {}",
            "pwd {}",
            "{} is the password",
            "the password is {}",
            "passcode {}",
        ]
    ),
)
def test_word_form_credentials_lose_their_value(secret: str, form: str) -> None:
    out = scrub(f"staff login: {form.format(secret)} ok")
    assert secret not in out
    assert find_violations(out) == []
    assert find_violations(f"staff login: {form.format(secret)} ok") != []


IBANS = st.sampled_from(
    [
        "DE89 3704 0044 0532 0130 00",
        "GB29NWBK60161331926819",
        "FR14 2004 1010 0505 0001 3M02 606",
        "IN12ABCD0001234567",
    ]
)


@settings(max_examples=40)
@given(IBANS, FILLER)
def test_ibans_never_survive(iban: str, filler: str) -> None:
    out = scrub(f"{filler} wire to {iban} {filler}")
    assert iban not in out and iban.replace(" ", "") not in out.replace(" ", "")
    assert find_violations(out) == []
    assert "iban" in find_violations(iban)


def test_plain_words_after_password_are_left_alone() -> None:
    for text in ("password reuse is high", "no card number, password or customer record"):
        assert scrub(text) == text
        assert find_violations(text) == []


LETTER_SECRET = st.from_regex(r"[a-z]{5,12}", fullmatch=True).filter(
    lambda w: w not in {"reuse", "reset", "leaked", "manager", "policy", "change", "hashes"}
)


@settings(max_examples=150)
@given(
    st.one_of(SECRET_WORD, LETTER_SECRET),
    st.sampled_from(
        [
            "password - {}",
            "password {}",
            "passwd: {}",
            "pwd – {}",
            "login admin / {}",
            "creds jdoe/{}",
            "credentials ops.lead/{}",
            "account root / {}",
        ]
    ),
)
def test_more_credential_forms_lose_their_value(secret: str, form: str) -> None:
    raw = f"found {form.format(secret)} today"
    out = scrub(raw)
    assert secret not in out
    assert find_violations(out) == []
    assert find_violations(raw) != []


@pytest.mark.parametrize(
    "text",
    [
        "password reuse is high",
        "heard of a password leak last year",
        "the password manager",
        "password policy changed",
        "login page/form redesign is not a secret",
    ],
)
def test_ordinary_password_talk_is_not_flagged(text: str) -> None:
    if "login page" in text:
        assert find_violations(scrub(text)) == []
    else:
        assert scrub(text) == text and find_violations(text) == []
