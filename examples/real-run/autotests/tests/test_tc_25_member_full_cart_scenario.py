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


def test_tc_25_member_full_cart_scenario(app):
    """TC-25: Сценарий участника клуба от добавления товара до пустой корзины. Covers: R-1, R-3, R-4, R-5, R-6"""
    login = app.setting("member_login")
    if not login:
        pytest.skip("missing input: member_login (see MISSING.md)")
    password = app.setting("member_password")
    if not password:
        pytest.skip("missing input: member_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p8 = app.setting("add_p8")
    if not add_p8:
        pytest.skip("missing input: add_p8 (see MISSING.md)")
    add_p2 = app.setting("add_p2")
    if not add_p2:
        pytest.skip("missing input: add_p2 (see MISSING.md)")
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
    remove = app.setting("remove_button")
    if not remove:
        pytest.skip("missing input: remove_button (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")
    empty_text = app.setting("empty_text")
    if not empty_text:
        pytest.skip("missing input: empty_text (see MISSING.md)")
    checkout = app.setting("checkout_button")
    if not checkout:
        pytest.skip("missing input: checkout_button (see MISSING.md)")

    # Precondition: вход под TEST_MEMBER, корзина пуста (новая сессия)
    app.sign_in(login, password)
    # Step 1: добавить P8, посмотреть «Сумма», «Скидка», «Итого»
    app.goto(catalog_path)
    app.click(add_p8)
    app.goto("/cart")
    p8 = money(app.text(f"{row}:nth-child(1) {price}"))
    if not (20 * p8 < Decimal("5000.00")):
        pytest.skip("test data: цена P8 слишком велика, 20 штук достигают порога 5000,00")
    shown = (money(app.text(total_sel)), money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(p8, True), f"шаг 1: ожидалось {expected(p8, True)}, показано {shown}"
    # Step 2: ввести для P8 количество 20 и подтвердить, посмотреть суммы
    app.fill(f"{row}:nth-child(1) {qty}", "20")
    app.click(confirm)
    shown = (money(app.text(total_sel)), money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(20 * p8, True), f"шаг 2: ожидалось {expected(20 * p8, True)}, показано {shown}"
    # Step 3: добавить P2, посмотреть суммы
    app.goto(catalog_path)
    app.click(add_p2)
    app.goto("/cart")
    p2 = money(app.text(f"{row}:nth-child(2) {price}"))
    if not (20 * p8 + p2 >= Decimal("5000.00")):
        pytest.skip("test data: цена P2 не даёт перехода порога 5000,00")
    shown = (money(app.text(total_sel)), money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(20 * p8 + p2, True), f"шаг 3: ожидалось {expected(20 * p8 + p2, True)}, показано {shown}"
    # Step 4: удалить P2, посмотреть суммы
    app.click(f"{row}:nth-child(2) {remove}")
    shown = (money(app.text(total_sel)), money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(20 * p8, True), f"шаг 4: ожидалось {expected(20 * p8, True)}, показано {shown}"
    # Step 5: удалить P8, посмотреть страницу
    app.click(f"{row}:nth-child(1) {remove}")
    assert "Корзина пуста" in app.text(empty_text), "показан текст «Корзина пуста»"
    assert not app.is_enabled(checkout), "кнопка «Оформить заказ» неактивна"
