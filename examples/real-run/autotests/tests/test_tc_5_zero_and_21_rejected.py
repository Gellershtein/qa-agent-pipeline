import pytest

ERR_MSG = "Введите целое число от 1 до 20"


def test_tc_5_zero_and_21_rejected(app):
    """TC-5: Значения 0 и 21 отклоняются, прежнее количество возвращается. Covers: R-1, R-2"""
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

    # Step 1: ввести 0 и подтвердить
    app.fill(field, "0")
    app.click(confirm)
    # Step 2: посмотреть количество и сообщение
    assert app.value(field) == "5", "после ввода 0 вернулось прежнее количество 5"
    assert ERR_MSG in " ".join(app.texts(msg)), "после ввода 0 показано сообщение об ошибке"
    # Step 3: ввести 21 и подтвердить
    app.fill(field, "21")
    app.click(confirm)
    # Step 4: посмотреть количество и сообщение
    assert app.value(field) == "5", "после ввода 21 вернулось прежнее количество 5"
    assert ERR_MSG in " ".join(app.texts(msg)), "после ввода 21 показано сообщение об ошибке"
