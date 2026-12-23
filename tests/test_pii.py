import json

import pytest

from qa_agent_pipeline.agents import AGENTS, DATA_NOT_INSTRUCTIONS
from qa_agent_pipeline.pii import mask_pii
from qa_agent_pipeline.pipeline import run_pipeline
from qa_agent_pipeline.providers import FakeProvider


def masked(text):
    return mask_pii(text)[0]


def test_masks_emails_and_phones():
    out = masked("Write to ivan.petrov@example.com or call +7 (916) 123-45-67 / 8 916 123 45 67.")
    assert "ivan.petrov" not in out and "[EMAIL]" in out
    assert out.count("[PHONE]") == 2 and "916" not in out


def test_card_numbers_only_when_luhn_valid():
    out = masked("Card 4111 1111 1111 1111 and order number 1234 5678 9012 3456")
    assert "[CARD]" in out and "4111" not in out
    assert "1234 5678 9012 3456" in out  # fails Luhn, left alone


FAKE_TOKEN = "gh" + "p_" + "abcdefghijklmnopqrstuvwxyz123456"  # built from parts so scanners do not flag the repo


def test_secrets_and_url_parameters():
    out = masked(
        f"token {FAKE_TOKEN} and https://x.example/path?session=abc123def456&page=2 "
        "and Authorization: Bearer abcdefghijklmnop1234567890 and password=hunter2hunter2"
    )
    assert FAKE_TOKEN not in out and "abc123def456" not in out and "hunter2" not in out
    assert "page=2" in out and "[SECRET]" in out


def test_ip_addresses_are_validated():
    out = masked("server 10.20.30.40 and version 1.2.3.999")
    assert "[IP]" in out and "10.20.30.40" not in out and "1.2.3.999" in out


def test_ordinary_requirements_are_untouched():
    text = "The quantity must be between 1 and 50 items. Build 1.4.2 is required. The order limit is 1000."
    out, report = mask_pii(text)
    assert out == text and report.total == 0


def test_masking_is_idempotent():
    once = masked("mail a@b.com phone +7 916 123 45 67")
    assert masked(once) == once


def test_pipeline_masks_before_the_model_and_before_saving(tmp_path):
    provider = FakeProvider()
    result = run_pipeline("Users log in. Support: help@corp.com, +7 916 123 45 67.", provider, tmp_path)
    assert all("help@corp.com" not in prompt and "916" not in prompt for _, prompt in provider.calls)
    saved = (result.run_dir / "requirements.md").read_text()
    assert "[EMAIL]" in saved and "help@corp.com" not in saved
    assert json.loads((result.run_dir / "pii-report.json").read_text()) == {"EMAIL": 1, "PHONE": 1}


def test_keep_pii_switch_sends_text_unchanged(tmp_path):
    provider = FakeProvider()
    run_pipeline("Mail help@corp.com", provider, tmp_path, mask=False)
    assert any("help@corp.com" in prompt for _, prompt in provider.calls)
    assert not list(tmp_path.glob("*/pii-report.json"))


def test_every_agent_prompt_says_requirements_are_data():
    for spec in AGENTS:
        assert DATA_NOT_INSTRUCTIONS in spec.system_prompt()


def test_snils_and_inn_need_a_valid_checksum():
    out = masked("СНИЛС 112-233-445 95, ИНН 7707083893, номер заказа 1234567890, СНИЛС 123-456-789 00")
    assert "[SNILS]" in out and "112-233-445 95" not in out
    assert "[INN]" in out and "7707083893" not in out
    assert "1234567890" in out  # not near the word ИНН, and it fails the checksum anyway
    assert "123-456-789 00" in out  # fails the SNILS checksum


@pytest.mark.parametrize(
    "text",
    [
        "Password: minimum 8 characters, key: id",
        "Primary key: customer_id",
        "Session: expires after 30 minutes",
        "auth: mandatory",
        "Password: 8-20 characters",
        "Basic authentication is used for the admin panel",
        "Test pass: all green",
    ],
)
def test_ordinary_sentences_with_secret_like_words_stay_intact(text):
    assert mask_pii(text) == (text, mask_pii(text)[1]) and mask_pii(text)[1].total == 0


def _fake(*parts):
    return "".join(parts)


@pytest.mark.parametrize(
    "text,secret",
    [
        (_fake("eyJhbGciOiJIUzI1NiJ9.", "eyJzdWIiOiIxMjM0NTY3ODkwIn0.", "SflKxwRJSMeKKF2QT4fwpMeJf36P"), "SflKxwRJSMeKKF2QT4"),
        ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNz"),
        ("Authorization: Bearer abcdefghijklmnop1234", "abcdefghijklmnop1234"),
        (_fake("gl", "pat-", "abcdefghijklmnopqrstu"), "abcdefghijklmnopqrstu"),
        ("pwd=Zx9Qw7", "Zx9Qw7"),
        ("passwd: x9y8z7w6", "x9y8z7w6"),
        ("aws_secret_access_key=wJalrXUtnFEMIK7MDENG", "wJalrXUtnFEMIK7MDENG"),
        ("client_secret: abc123", "abc123"),
        ("the password is hunter2hunter2", "hunter2hunter2"),
        ('{"password": "Hunter2xyz"}', "Hunter2xyz"),
    ],
)
def test_more_secret_formats_are_masked(text, secret):
    out, report = mask_pii(text)
    assert secret not in out and report.total >= 1
    assert mask_pii(out)[0] == out


def test_a_code_spelled_out_one_character_at_a_time_is_masked():
    text, report = mask_pii("Support tells users the code d e m o - 0 0 0 0 - n o t by phone.")
    assert "d e m o" not in text and "[SECRET]" in text and report.total >= 1


def test_short_spaced_sequences_and_a_spaced_card_are_not_treated_as_a_spelled_secret():
    text, _ = mask_pii("Steps: a b c d e. Page 1 2 3 4 5 6 7 8 9 10 of the guide.")
    assert "[SECRET]" not in text
    card, _ = mask_pii("card 4 5 3 9 1 4 8 8 0 3 4 3 6 4 6 7")
    assert "[CARD]" in card


@pytest.mark.parametrize("text", [
    "пароль: Zx9-demo-77!", "Пароль — Zx9-demo-77!", "Пароль - Zx9-demo-77!", "токен: 9f8e7d6c5b4a39281706", "ключ API: 9f8e7d6c5b4a39281706",
    "секретный ключ = Zx9-demo-77!", "API-ключ: 9f8e7d6c5b4a39281706",
])
def test_secrets_after_russian_names_are_masked(text):
    masked, report = mask_pii(text)
    assert "***" in masked and "demo" not in masked and "9f8e" not in masked and report.total == 1


@pytest.mark.parametrize("text", [
    "Пароль: не короче 8 символов", "Пароль: 8-20 символов", "Токен: истекает через 15 минут", "Ключ: customer_id", "Пароль — обязательное поле",
    "Первичный ключ: order_id_2", "Primary key: order_id_2",
])
def test_russian_rules_about_secrets_stay_intact(text):
    assert mask_pii(text)[0] == text


def test_a_card_in_superscript_digits_is_still_masked():
    card = "4111111111111111".translate(str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"))
    assert mask_pii(f"Card {card}")[0] == "Card [CARD]"
