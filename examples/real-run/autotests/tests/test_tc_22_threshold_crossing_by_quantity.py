import re
from decimal import Decimal, ROUND_HALF_UP

import pytest


def money(text):
    found = re.findall(r"(\d{1,3}(?:[\s\u00a0]\d{3})+|\d+)[.,](\d{2})", text)
    assert found, f"в тексте нет суммы с двумя знаками: {text!r}"
    whole, cents = found[-1]
    return Decimal(re.sub(r"\s", "", whole) + "." + cents)


def expected(total, member):
    if total >= Decimal("5000.00"):
        rate = Decimal("0.10") if member else Decimal("0.05")
    else:
        rate = Decimal("0.03") if member else Decimal("0")
    discount = (total * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return total, discount, total - discount


def test_tc_22_threshold_crossing_by_quantity(app):
    """TC-22: Переход порога 5000,00 при смене количества. Covers: R-3, R-4, R-5"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p9 = app.setting("add_p9")
    if not add_p9:
        pytest.skip("missing input: add_p9 (see MISSING.md)")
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
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    field = f"{row}:nth-child(1) {qty}"
    # Precondition: вход под TEST_USER, в корзине P9 x 19
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p9)
    app.goto("/cart")
    p9 = money(app.text(f"{row}:nth-child(1) {price}"))
    if not (19 * p9 < Decimal("5000.00") <= 20 * p9):
        pytest.skip("test data: цена P9 не даёт переход порога 5000,00 между 19 и 20 штуками")
    app.fill(field, "19")
    app.click(confirm)

    # Step 1: посмотреть «Сумма», «Скидка», «Итого»
    shown = (money(app.text(total_sel)), money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(19 * p9, False), f"при 19 шт ожидалось {expected(19 * p9, False)}, показано {shown}"
    # Step 2: ввести количество 20 и подтвердить
    app.fill(field, "20")
    app.click(confirm)
    # Step 3: посмотреть «Сумма», «Скидка», «Итого»
    shown = (money(app.text(total_sel)), money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(20 * p9, False), f"при 20 шт ожидалось {expected(20 * p9, False)}, показано {shown}"
    # Step 4: ввести количество 19 и подтвердить
    app.fill(field, "19")
    app.click(confirm)
    # Step 5: посмотреть «Сумма», «Скидка», «Итого»
    shown = (money(app.text(total_sel)), money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(19 * p9, False), f"после возврата к 19 шт ожидалось {expected(19 * p9, False)}, показано {shown}"
