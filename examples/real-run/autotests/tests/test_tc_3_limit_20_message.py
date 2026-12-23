import pytest

LIMIT_MSG = "Не больше 20 штук одного товара"


def test_tc_3_limit_20_message(app):
    """TC-3: При количестве 20 повторное добавление оставляет 20 и показывает сообщение. Covers: R-1"""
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
    confirm = app.setting("qty_confirm")
    if not confirm:
        pytest.skip("missing input: qty_confirm (see MISSING.md)")
    msg = app.setting("qty_message")
    if not msg:
        pytest.skip("missing input: qty_message (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине P8, количество 20 введено и подтверждено
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p8)
    app.goto("/cart")
    app.fill(f"{row}:nth-child(1) {qty}", "20")
    app.click(confirm)
    assert app.value(f"{row}:nth-child(1) {qty}") == "20", "предусловие: количество 20"
    # Step 1: добавить P8 ещё раз
    app.goto(catalog_path)
    app.click(add_p8)
    # Step 2: посмотреть сообщения и количество
    assert LIMIT_MSG in " ".join(app.texts(msg)), "показано сообщение о лимите 20 штук"
    app.goto("/cart")
    assert app.value(f"{row}:nth-child(1) {qty}") == "20", "количество P8 осталось равным 20"
