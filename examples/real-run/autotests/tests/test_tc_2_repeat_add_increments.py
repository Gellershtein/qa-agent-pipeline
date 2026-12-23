import pytest


def test_tc_2_repeat_add_increments(app):
    """TC-2: Повторное добавление увеличивает количество на 1. Covers: R-1"""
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
    msg = app.setting("qty_message")
    if not msg:
        pytest.skip("missing input: qty_message (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине P8 с количеством 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p8)
    # Step 1: добавить товар P8 ещё раз
    app.goto(catalog_path)
    app.click(add_p8)
    # Step 2: открыть страницу корзины
    app.goto("/cart")
    assert app.count(row) == 1, "позиция P8 одна, дубликатов нет"
    assert app.value(f"{row}:nth-child(1) {qty}") == "2", "количество P8 равно 2"
    shown = [t for t in app.texts(msg) if t.strip()]
    assert not shown, f"сообщений быть не должно, показано: {shown}"
