import pytest


def test_tc_1_new_product_quantity_one(app):
    """TC-1: Новый товар добавляется с количеством 1. Covers: R-1"""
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
    qty = app.setting("qty_input")
    if not qty:
        pytest.skip("missing input: qty_input (see MISSING.md)")

    # Precondition: вход под TEST_USER, корзина пуста (новая сессия)
    app.sign_in(login, password)
    # Step 1: добавить товар P8 в корзину
    app.goto(catalog_path)
    app.click(add_p8)
    # Step 2: открыть страницу корзины
    app.goto("/cart")
    assert app.count(row) == 1, "в корзине должна быть одна позиция"
    assert app.value(f"{row}:nth-child(1) {qty}") == "1", "количество нового товара равно 1"
