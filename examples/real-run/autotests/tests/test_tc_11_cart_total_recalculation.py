import re
from decimal import Decimal

import pytest


def money(text):
    found = re.findall(r"(\d{1,3}(?:[\s\u00a0]\d{3})+|\d+)[.,](\d{2})", text)
    assert found, f"в тексте нет суммы с двумя знаками: {text!r}"
    whole, cents = found[-1]
    return Decimal(re.sub(r"\s", "", whole) + "." + cents)


def test_tc_11_cart_total_recalculation(app):
    """TC-11: Сумма корзины по нескольким позициям и пересчёт при смене количества. Covers: R-3"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p6 = app.setting("add_p6")
    if not add_p6:
        pytest.skip("missing input: add_p6 (see MISSING.md)")
    add_p7 = app.setting("add_p7")
    if not add_p7:
        pytest.skip("missing input: add_p7 (see MISSING.md)")
    row = app.setting("cart_row")
    if not row:
        pytest.skip("missing input: cart_row (see MISSING.md)")
    qty = app.setting("qty_input")
    if not qty:
        pytest.skip("missing input: qty_input (see MISSING.md)")
    confirm = app.setting("qty_confirm")
    if not confirm:
        pytest.skip("missing input: qty_confirm (see MISSING.md)")
    price = app.setting("item_price")
    if not price:
        pytest.skip("missing input: item_price (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине P6 x 3 и P7 x 2
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p6)
    app.click(add_p7)
    app.goto("/cart")
    app.fill(f"{row}:nth-child(1) {qty}", "3")
    app.click(confirm)
    app.fill(f"{row}:nth-child(2) {qty}", "2")
    app.click(confirm)
    p6 = money(app.text(f"{row}:nth-child(1) {price}"))
    p7 = money(app.text(f"{row}:nth-child(2) {price}"))

    # Step 1: посмотреть «Сумму»
    assert money(app.text(total_sel)) == 3 * p6 + 2 * p7, "сумма равна 3 x P6 + 2 x P7"
    # Step 2: ввести для P7 количество 4 и подтвердить (без перезагрузки)
    app.fill(f"{row}:nth-child(2) {qty}", "4")
    app.click(confirm)
    # Step 3: посмотреть «Сумму»
    assert app.path() == "/cart", "страница осталась /cart"
    assert money(app.text(total_sel)) == 3 * p6 + 4 * p7, "сумма пересчитана: 3 x P6 + 4 x P7"
