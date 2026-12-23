import pytest


def test_tc_23_empty_cart_on_open(app):
    """TC-23: Пустая корзина при открытии страницы. Covers: R-6"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    empty_text = app.setting("empty_text")
    if not empty_text:
        pytest.skip("missing input: empty_text (see MISSING.md)")
    checkout = app.setting("checkout_button")
    if not checkout:
        pytest.skip("missing input: checkout_button (see MISSING.md)")

    # Precondition: вход под TEST_USER, корзина пуста (новая сессия)
    app.sign_in(login, password)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть текст на странице
    assert "Корзина пуста" in app.text(empty_text), "показан текст «Корзина пуста»"
    # Step 3: кнопка «Оформить заказ» не должна быть доступна для нажатия
    assert not app.is_enabled(checkout), "кнопка «Оформить заказ» неактивна"
