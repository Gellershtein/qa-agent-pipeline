import pytest

LIMIT_MSG = "Не больше 20 штук одного товара"


def test_tc_10_double_add_at_19(app):
    """TC-10: Двойной клик на добавлении при количестве 19. Covers: R-1"""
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

    field = f"{row}:nth-child(1) {qty}"
    # Precondition: вход под TEST_USER, в корзине P8 с количеством 19
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p8)
    app.goto("/cart")
    app.fill(field, "19")
    app.click(confirm)
    assert app.value(field) == "19", "предусловие: количество 19"

    # Step 1: два нажатия «Добавить в корзину» подряд для P8
    app.goto(catalog_path)
    app.click(add_p8)
    app.click(add_p8)
    # Step 2: посмотреть сообщения и количество
    assert LIMIT_MSG in " ".join(app.texts(msg)), "показано сообщение о лимите 20 штук"
    app.goto("/cart")
    assert app.value(field) == "20", "количество P8 равно 20, а не 21"
