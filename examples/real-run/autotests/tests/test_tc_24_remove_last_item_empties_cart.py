import pytest


def test_tc_24_remove_last_item_empties_cart(app):
    """TC-24: Удаление последнего товара переводит корзину в состояние «пусто». Covers: R-3, R-6"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p8 = app.setting("add_p8")
    if not add_p8:
        pytest.skip("missing input: add_p8 (see MISSING.md)")
    row = app.setting("cart_row")
    if not row:
        pytest.skip("missing input: cart_row (see MISSING.md)")
    remove = app.setting("remove_button")
    if not remove:
        pytest.skip("missing input: remove_button (see MISSING.md)")
    empty_text = app.setting("empty_text")
    if not empty_text:
        pytest.skip("missing input: empty_text (see MISSING.md)")
    checkout = app.setting("checkout_button")
    if not checkout:
        pytest.skip("missing input: checkout_button (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине только P8 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p8)
    app.goto("/cart")
    assert app.count(row) == 1, "предусловие: в корзине одна позиция"
    # Step 1: удалить позицию P8
    app.click(f"{row}:nth-child(1) {remove}")
    # Step 2: посмотреть текст на странице и кнопку «Оформить заказ»
    assert "Корзина пуста" in app.text(empty_text), "показан текст «Корзина пуста»"
    assert app.count(row) == 0, "позиций в списке нет"
    assert not app.is_enabled(checkout), "кнопка «Оформить заказ» неактивна"
