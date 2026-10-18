"""Who is messaging, decided in code: a number matched to a customer's record
whatever its spacing, a date of birth read either way round, the same refusal for
a number we don't know and a wrong date, and the lock after three wrong answers."""

from datetime import UTC, datetime, timedelta

import pytest

from backend.chats import (
    REFUSAL,
    Identity,
    answer_birth_date,
    chat_for,
    customers_on,
    find_chat,
)
from backend.database import engine
from backend.identity_check import dates_meant, digits_of
from backend.tests.intake_requests import TYLER

UNKNOWN = "+234 803 555 0199"
MAYAS_BIRTH_DATE = "14/03/1988"


def answer(number: str, text: str, moment: datetime | None = None) -> Identity:
    """Answer the date of birth question in a number's chat."""
    with engine().begin() as db:
        chat = chat_for(db, number, True)
        return answer_birth_date(db, chat, text, moment or datetime.now(UTC))


def customer_of(number: str) -> str | None:
    with engine().connect() as db:
        return find_chat(db, chat_for(db, number, True)["chat_id"])["customer_id"]


@pytest.mark.parametrize("number", ["+1 (615) 555-0169", "+16155550169", TYLER])
def test_a_number_is_matched_ignoring_spaces_dashes_and_brackets(number):
    with engine().connect() as db:
        [tyler] = customers_on(db, digits_of(number))
    assert tyler["customer_id"] == "CUS-3102"


@pytest.mark.parametrize(
    "text",
    ["02/08/1995", "2 August 1995", "August 2, 1995", "1995-08-02", "Aug 2nd 1995"],
)
def test_tylers_date_of_birth_however_he_writes_it(text):
    assert answer(TYLER, text) == Identity.CONFIRMED
    assert customer_of(TYLER) == "CUS-3102"


@pytest.mark.parametrize("text", ["1995", "01/01/1990", "08/02/1996", "let me in"])
def test_wrong_answers(text):
    assert answer(TYLER, text) == Identity.REFUSED
    assert customer_of(TYLER) is None


def test_a_numeric_date_means_both_readings_and_only_real_days():
    assert {d.isoformat() for d in dates_meant("02/08/1995")} == {
        "1995-08-02",
        "1995-02-08",
    }
    assert {d.isoformat() for d in dates_meant("27/06/1971")} == {"1971-06-27"}
    assert dates_meant("31/02/1990") == set()


def test_a_number_we_dont_know_is_refused_even_with_a_real_customers_birth_date():
    assert answer(UNKNOWN, MAYAS_BIRTH_DATE) == Identity.REFUSED
    assert customer_of(UNKNOWN) is None


def test_the_refusal_names_no_person_number_or_policy():
    for word in ("Maya", "Patel", "Tyler", "POL-", "CUS-", "0169", "0199"):
        assert word not in REFUSAL
    assert "can't find a policy for this number" in REFUSAL
    assert "customer service" in REFUSAL


def test_three_wrong_answers_lock_the_chat_for_24_hours():
    start = datetime.now(UTC)
    for text in ("01/01/1990", "1995", "08/02/1996"):
        assert answer(TYLER, text, start) == Identity.REFUSED
    assert answer(TYLER, "02/08/1995", start + timedelta(minutes=1)) == Identity.REFUSED
    assert customer_of(TYLER) is None
    later = start + timedelta(hours=24, seconds=1)
    assert answer(TYLER, "02/08/1995", later) == Identity.CONFIRMED


def test_an_answer_while_locked_counts_for_nothing():
    start = datetime.now(UTC)
    for _ in range(3):
        answer(TYLER, "1995", start)
    for _ in range(5):
        answer(TYLER, "1995", start + timedelta(hours=1))
    later = start + timedelta(hours=25)
    assert answer(TYLER, "1995", later) == Identity.REFUSED
    assert answer(TYLER, "02/08/1995", later) == Identity.CONFIRMED


@pytest.mark.parametrize(
    ("birth_date", "customer_id"),
    [("1992-05-19", "CUS-3020"), ("1995-03-28", "CUS-3024")],
)
def test_two_customers_on_one_number_are_told_apart_by_the_date(
    birth_date, customer_id
):
    with engine().connect() as db:
        on_the_number = customers_on(db, "17185550152")
    assert {c["customer_id"]: c["date_of_birth"] for c in on_the_number}[
        customer_id
    ] == birth_date
    assert answer("+1 718 555 0152", birth_date) == Identity.CONFIRMED
    assert customer_of("+1 718 555 0152") == customer_id
