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


def test_tc_20_half_kopeck_rounds_up_non_member(app):
    """TC-20: Половина копейки округляется вверх (не участник). Covers: R-5"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p4 = app.setting("add_p4")
    if not add_p4:
        pytest.skip("missing input: add_p4 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине P4 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p4)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("5000.10"):
        pytest.skip("test data: цена P4 на странице не равна 5000,10")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert expected(total, False)[1] == Decimal("250.01"), "расчёт ожидания: 250,005 округляется вверх до 250,01"
    assert shown == expected(total, False), f"ожидалось {expected(total, False)}, показано {shown}"
