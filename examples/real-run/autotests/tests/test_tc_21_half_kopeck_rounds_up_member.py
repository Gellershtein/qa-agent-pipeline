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


def test_tc_21_half_kopeck_rounds_up_member(app):
    """TC-21: Половина копейки округляется вверх (участник, 3 %). Covers: R-5"""
    login = app.setting("member_login")
    if not login:
        pytest.skip("missing input: member_login (see MISSING.md)")
    password = app.setting("member_password")
    if not password:
        pytest.skip("missing input: member_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p5 = app.setting("add_p5")
    if not add_p5:
        pytest.skip("missing input: add_p5 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_MEMBER, в корзине P5 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p5)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("1000.50"):
        pytest.skip("test data: цена P5 на странице не равна 1000,50")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert expected(total, True)[1] == Decimal("30.02"), "расчёт ожидания: 30,015 округляется вверх до 30,02"
    assert shown == expected(total, True), f"ожидалось {expected(total, True)}, показано {shown}"
