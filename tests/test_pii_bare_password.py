"""A password that follows its name without a colon is masked; ordinary sentences about passwords are not."""

import pytest

from qa_agent_pipeline.pii import mask_pii


@pytest.mark.parametrize("text, expected", [
    ("пароль Demo!Pass#1.", "пароль ***."),
    ("с паролем `Demo!Pass#1`, сессия закрыта", "с паролем `***`, сессия закрыта"),
    ("пароль «Demo!Pass#1»", "пароль «***»"),
    ("Enter the password (Demo!Pass#1) and sign in", "Enter the password (***) and sign in"),
    ("login ivan, password DemoPass123", "login ivan, password ***"),
])
def test_a_password_without_a_colon_is_masked(text, expected):
    masked, report = mask_pii(text)
    assert masked == expected and report.counts == {"SECRET": 1}


@pytest.mark.parametrize("text", [
    "пароль не короче 8 символов", "пароль пользователя", "password must contain 8 characters", "password Argon2id hash",
    "пароль SHA-256", "password PBKDF2-SHA256", "пароль R-12", "password TC-12/3", "password_hash V2Column", "пароль 12-64 символа",
    "Password: minimum 8 characters",
])
def test_ordinary_text_about_passwords_stays(text):
    assert mask_pii(text)[0] == text


def test_an_email_after_the_word_is_an_email():
    assert mask_pii("reset the password user1@example.com")[0] == "reset the password [EMAIL]"


def test_a_found_password_is_masked_everywhere():
    assert mask_pii("пароль `Demo!Pass#1`; значение не равно `Demo!Pass#1`")[0] == "пароль `***`; значение не равно `***`"
