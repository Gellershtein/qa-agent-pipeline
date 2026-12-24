"""Secrets in Markdown marks and tables are masked; rules about passwords written in the same shapes are not."""

import time

import pytest

from qa_agent_pipeline.pii import mask_pii

SECRET = "Zx9-demo-77!"
TABLE = "| Login | Password | Role |\n|---|---|---|\n| ivan | {} | buyer |\n| anna | {} | admin |"


@pytest.mark.parametrize("text", [
    "**Password:** {}", "**Password**: {}", "__Password__: {}", "*Password*: {}", "`password`: {}", "**Password:** `{}`", "**Пароль:** {}",
    "**Пароль**: {}", "- **Test user password:** {}", "**Password** - {}", "**Password:**\n{}", "**API key:** {}",
    "| Password | {} |", "| **Пароль** | `{}` |", "| Login | ivan |\n|---|---|\n| Password | {} |", "| 1 | Test password | {} | expires |",
    "| Password | {} (test account) |", "Login/password: demo / {}", "Логин/пароль: demo1 / {}",
])
def test_a_secret_in_markup_is_masked(text):
    masked, report = mask_pii(text.format(SECRET))
    assert "Zx9" not in masked and "demo-77" not in masked and "***" in masked and report.total >= 1
    assert mask_pii(masked)[0] == masked


def test_a_column_of_passwords_is_masked_and_the_table_stays_a_table():
    masked, report = mask_pii(TABLE.format(SECRET, "hunter2hunter2") + f"\n\nSign in as ivan with {SECRET}.")
    assert masked == TABLE.format("***", "***") + "\n\nSign in as ivan with ***." and report.counts == {"SECRET": 2}


def test_a_number_from_a_table_is_not_replaced_elsewhere():
    assert mask_pii("| PIN password | 123456 |\n\nThe order 123456 is shown.")[0] == "| PIN password | *** |\n\nThe order 123456 is shown."


@pytest.mark.parametrize("text", [
    "**Password:** at least 8 characters", "**Password:** 8-20 characters", "**Password:** required", "**Password:** *required*", "**Password:** **required**",
    "**Password:** UTF-8 characters", "**Password:** a-zA-Z0-9 only", "**Password:** min8, max64", "**Password:** 8-64chars", "**Password**: SHA-256 hash",
    "**Password:** R-12 describes it", "`password`: string, required", "`password` = empty", "**Пароль:** не короче 8 символов", "**Пароль**: 8–20 символов",
    "**Password**\n- R-12: at least 8 characters", "## Password\n- R-12: at least 8 characters", "## Password\n- UTF-8 symbols are allowed", "## Password\n\nR-1: at least 8 characters",
    "| Password | 8-20 characters |", "| Password | required |", "| Password | R-12 |", "| Password | min8 |", "| Password | a-zA-Z0-9!@# |", "| Password | SHA-256 |", "| password | varchar(255) | R-1 |",
    "| Password | #password-input |", "| Password | //input[@id='password1'] |", "| Password | input[name=password1] |", "| Primary key | order_id_2 |", "| Token | string |",
    "| Field | Password | Email |\n|---|---|---|\n| Length | 8-64 | 254 |\n| Required | yes | yes |\n| Rule | R-12 | R-13 |",
    "| Field | Rule |\n|---|---|\n| Password | at least 8 characters, 1 digit |\n| Login | user1 |", "| Password | |\n|---|---|\n| | |",
    "Login/password: required / at least 8 characters",
])
def test_rules_about_passwords_in_markup_stay(text):
    assert mask_pii(text) == (text, mask_pii(text)[1]) and mask_pii(text)[1].total == 0


@pytest.mark.parametrize("token", [
    "7012345678:" + "AAH" + "x1Y2z3W4" * 4, "https://hooks." + "slack.com/services/" + "T0000/B0000/" + "abcd1234" * 3, "AI" + "za" + "Sy0-abcd" * 4 + "abc",
])
def test_tokens_of_known_services_are_masked(token):
    masked, report = mask_pii(f"The staging bot uses {token}, see the wiki.")
    assert masked == "The staging bot uses [SECRET], see the wiki." and report.counts == {"SECRET": 1}


@pytest.mark.parametrize("text", ["a-" * 100_000, "a_" * 100_000, "a." * 100_000, "password" * 5_000, "**" * 20_000, "|" * 40_000, "| password " * 4_000, "password/" * 4_000])
def test_a_long_repeated_text_does_not_hang_the_run(text):
    start = time.monotonic()
    mask_pii(text)
    assert time.monotonic() - start < 2


def test_a_secret_name_with_many_parts_is_still_masked():
    name = "a_b_c_d_e_f_g_h_client_secret"
    assert mask_pii(f"{name}=wJalrXUtnFEMI") == (f"{name}=***", mask_pii(f"{name}=wJalrXUtnFEMI")[1])
