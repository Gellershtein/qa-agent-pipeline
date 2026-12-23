import pytest


def test_tc_4_valid_quantity_values(app):
    """TC-4: Допустимые значения поля количества 1, 2, 19, 20 принимаются. Covers: R-1"""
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
    # Precondition: вход под TEST_USER, в корзине P8 с количеством 5
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p8)
    app.goto("/cart")
    app.fill(field, "5")
    app.click(confirm)
    assert app.value(field) == "5", "предусловие: количество 5"

    # Step 1: ввести 1 и подтвердить
    app.fill(field, "1")
    app.click(confirm)
    assert app.value(field) == "1", "значение 1 принято"
    assert not [t for t in app.texts(msg) if t.strip()], "после ввода 1 нет сообщения"
    # Step 2: ввести 2 и подтвердить
    app.fill(field, "2")
    app.click(confirm)
    assert app.value(field) == "2", "значение 2 принято"
    assert not [t for t in app.texts(msg) if t.strip()], "после ввода 2 нет сообщения"
    # Step 3: ввести 19 и подтвердить
    app.fill(field, "19")
    app.click(confirm)
    assert app.value(field) == "19", "значение 19 принято"
    assert not [t for t in app.texts(msg) if t.strip()], "после ввода 19 нет сообщения"
    # Step 4: ввести 20 и подтвердить
    app.fill(field, "20")
    app.click(confirm)
    assert app.value(field) == "20", "значение 20 принято"
    assert not [t for t in app.texts(msg) if t.strip()], "после ввода 20 нет сообщения"
