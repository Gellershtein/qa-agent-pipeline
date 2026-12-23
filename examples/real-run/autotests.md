## Autotests
### tests/test_tc_1_new_product_quantity_one.py
```python
import pytest


def test_tc_1_new_product_quantity_one(app):
    """TC-1: Новый товар добавляется с количеством 1. Covers: R-1"""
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

    # Precondition: вход под TEST_USER, корзина пуста (новая сессия)
    app.sign_in(login, password)
    # Step 1: добавить товар P8 в корзину
    app.goto(catalog_path)
    app.click(add_p8)
    # Step 2: открыть страницу корзины
    app.goto("/cart")
    assert app.count(row) == 1, "в корзине должна быть одна позиция"
    assert app.value(f"{row}:nth-child(1) {qty}") == "1", "количество нового товара равно 1"
```

### tests/test_tc_2_repeat_add_increments.py
```python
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
```

### tests/test_tc_3_limit_20_message.py
```python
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
```

### tests/test_tc_4_valid_quantity_values.py
```python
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
```

### tests/test_tc_5_zero_and_21_rejected.py
```python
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
```

### tests/test_tc_6_negative_number_rejected.py
```python
import pytest

ERR_MSG = "Введите целое число от 1 до 20"


def test_tc_6_negative_number_rejected(app):
    """TC-6: Отрицательное число отклоняется. Covers: R-2"""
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

    # Step 1: ввести -5 и подтвердить
    app.fill(field, "-5")
    app.click(confirm)
    assert ERR_MSG in " ".join(app.texts(msg)), "показано сообщение об ошибке"
    assert app.value(field) == "5", "количество осталось равным 5"
```

### tests/test_tc_7_fraction_rejected.py
```python
import pytest

ERR_MSG = "Введите целое число от 1 до 20"


def test_tc_7_fraction_rejected(app):
    """TC-7: Дробное число отклоняется. Covers: R-2"""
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

    # Step 1: ввести 2.5 и подтвердить
    app.fill(field, "2.5")
    app.click(confirm)
    # Step 2: посмотреть количество и сообщение
    assert app.value(field) == "5", "после ввода 2.5 количество осталось 5"
    assert ERR_MSG in " ".join(app.texts(msg)), "после ввода 2.5 показано сообщение об ошибке"
    # Step 3: ввести 2,5 и подтвердить
    app.fill(field, "2,5")
    app.click(confirm)
    # Step 4: посмотреть количество и сообщение
    assert app.value(field) == "5", "после ввода 2,5 количество осталось 5"
    assert ERR_MSG in " ".join(app.texts(msg)), "после ввода 2,5 показано сообщение об ошибке"
```

### tests/test_tc_8_text_rejected.py
```python
import pytest

ERR_MSG = "Введите целое число от 1 до 20"


def test_tc_8_text_rejected(app):
    """TC-8: Текст в поле количества отклоняется. Covers: R-2"""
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

    # Step 1: ввести abc и подтвердить
    app.fill(field, "abc")
    app.click(confirm)
    assert ERR_MSG in " ".join(app.texts(msg)), "показано сообщение об ошибке"
    assert app.value(field) == "5", "количество осталось равным 5"
```

### tests/test_tc_9_empty_value_rejected.py
```python
import pytest

ERR_MSG = "Введите целое число от 1 до 20"


def test_tc_9_empty_value_rejected(app):
    """TC-9: Пустое значение отклоняется. Covers: R-2"""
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

    # Step 1: очистить поле количества
    app.fill(field, "")
    # Step 2: подтвердить ввод
    app.click(confirm)
    assert ERR_MSG in " ".join(app.texts(msg)), "показано сообщение об ошибке"
    assert app.value(field) == "5", "количество осталось равным 5"
```

### tests/test_tc_10_double_add_at_19.py
```python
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
```

### tests/test_tc_11_cart_total_recalculation.py
```python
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
```

### tests/test_tc_12_total_after_removal.py
```python
import re
from decimal import Decimal

import pytest


def money(text):
    found = re.findall(r"(\d{1,3}(?:[\s\u00a0]\d{3})+|\d+)[.,](\d{2})", text)
    assert found, f"в тексте нет суммы с двумя знаками: {text!r}"
    whole, cents = found[-1]
    return Decimal(re.sub(r"\s", "", whole) + "." + cents)


def test_tc_12_total_after_removal(app):
    """TC-12: Пересчёт суммы после удаления товара. Covers: R-3"""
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
    remove = app.setting("remove_button")
    if not remove:
        pytest.skip("missing input: remove_button (see MISSING.md)")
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
    assert money(app.text(total_sel)) == 3 * p6 + 2 * p7, "предусловие: сумма до удаления"

    # Step 1: удалить позицию P7 (без перезагрузки)
    app.click(f"{row}:nth-child(2) {remove}")
    # Step 2: посмотреть список позиций и «Сумму»
    assert app.path() == "/cart", "страница осталась /cart"
    assert app.count(row) == 1, "в корзине осталась одна позиция"
    assert money(app.text(total_sel)) == 3 * p6, "сумма пересчитана после удаления: 3 x P6"
```

### tests/test_tc_13_non_member_below_threshold.py
```python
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


def test_tc_13_non_member_below_threshold(app):
    """TC-13: Не участник, сумма 4999,99, скидка 0 %. Covers: R-4, R-5"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p1 = app.setting("add_p1")
    if not add_p1:
        pytest.skip("missing input: add_p1 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине P1 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p1)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("4999.99"):
        pytest.skip("test data: цена P1 на странице не равна 4999,99")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(total, False), f"ожидалось {expected(total, False)}, показано {shown}"
```

### tests/test_tc_14_non_member_at_threshold.py
```python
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


def test_tc_14_non_member_at_threshold(app):
    """TC-14: Не участник, сумма 5000,00, скидка 5 %. Covers: R-4, R-5"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p2 = app.setting("add_p2")
    if not add_p2:
        pytest.skip("missing input: add_p2 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине P2 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p2)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("5000.00"):
        pytest.skip("test data: цена P2 на странице не равна 5000,00")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(total, False), f"ожидалось {expected(total, False)}, показано {shown}"
```

### tests/test_tc_15_non_member_above_threshold.py
```python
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


def test_tc_15_non_member_above_threshold(app):
    """TC-15: Не участник, сумма 5000,01, скидка 5 %. Covers: R-4, R-5"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p3 = app.setting("add_p3")
    if not add_p3:
        pytest.skip("missing input: add_p3 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине P3 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p3)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("5000.01"):
        pytest.skip("test data: цена P3 на странице не равна 5000,01")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(total, False), f"ожидалось {expected(total, False)}, показано {shown}"
```

### tests/test_tc_16_member_below_threshold.py
```python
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


def test_tc_16_member_below_threshold(app):
    """TC-16: Участник, сумма 4999,99, скидка 3 %. Covers: R-4, R-5"""
    login = app.setting("member_login")
    if not login:
        pytest.skip("missing input: member_login (see MISSING.md)")
    password = app.setting("member_password")
    if not password:
        pytest.skip("missing input: member_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p1 = app.setting("add_p1")
    if not add_p1:
        pytest.skip("missing input: add_p1 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_MEMBER, в корзине P1 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p1)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("4999.99"):
        pytest.skip("test data: цена P1 на странице не равна 4999,99")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(total, True), f"ожидалось {expected(total, True)}, показано {shown}"
```

### tests/test_tc_17_member_at_threshold.py
```python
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


def test_tc_17_member_at_threshold(app):
    """TC-17: Участник, сумма 5000,00, скидка 10 %. Covers: R-4, R-5"""
    login = app.setting("member_login")
    if not login:
        pytest.skip("missing input: member_login (see MISSING.md)")
    password = app.setting("member_password")
    if not password:
        pytest.skip("missing input: member_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p2 = app.setting("add_p2")
    if not add_p2:
        pytest.skip("missing input: add_p2 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_MEMBER, в корзине P2 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p2)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("5000.00"):
        pytest.skip("test data: цена P2 на странице не равна 5000,00")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(total, True), f"ожидалось {expected(total, True)}, показано {shown}"
```

### tests/test_tc_18_member_above_threshold.py
```python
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


def test_tc_18_member_above_threshold(app):
    """TC-18: Участник, сумма 5000,01, скидка 10 %. Covers: R-4, R-5"""
    login = app.setting("member_login")
    if not login:
        pytest.skip("missing input: member_login (see MISSING.md)")
    password = app.setting("member_password")
    if not password:
        pytest.skip("missing input: member_password (see MISSING.md)")
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p3 = app.setting("add_p3")
    if not add_p3:
        pytest.skip("missing input: add_p3 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: вход под TEST_MEMBER, в корзине P3 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p3)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("5000.01"):
        pytest.skip("test data: цена P3 на странице не равна 5000,01")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(total, True), f"ожидалось {expected(total, True)}, показано {shown}"
```

### tests/test_tc_19_guest_is_not_member.py
```python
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


def test_tc_19_guest_is_not_member(app):
    """TC-19: Гость считается не участником клуба. Covers: R-4, R-5"""
    catalog_path = app.setting("catalog_path")
    if not catalog_path:
        pytest.skip("missing input: catalog_path (see MISSING.md)")
    add_p2 = app.setting("add_p2")
    if not add_p2:
        pytest.skip("missing input: add_p2 (see MISSING.md)")
    total_sel = app.setting("cart_total")
    if not total_sel:
        pytest.skip("missing input: cart_total (see MISSING.md)")
    discount_sel = app.setting("cart_discount")
    if not discount_sel:
        pytest.skip("missing input: cart_discount (see MISSING.md)")
    payable_sel = app.setting("cart_payable")
    if not payable_sel:
        pytest.skip("missing input: cart_payable (see MISSING.md)")

    # Precondition: в аккаунт не входить, корзина гостя пуста (новая сессия)
    # Step 1: добавить P2 x 1
    app.goto(catalog_path)
    app.click(add_p2)
    # Step 2: открыть страницу корзины
    app.goto("/cart")
    # Step 3: посмотреть «Сумма», «Скидка», «Итого»
    total = money(app.text(total_sel))
    if total != Decimal("5000.00"):
        pytest.skip("test data: цена P2 на странице не равна 5000,00")
    shown = (total, money(app.text(discount_sel)), money(app.text(payable_sel)))
    assert shown == expected(total, False), f"ожидалось {expected(total, False)}, показано {shown}"
```

### tests/test_tc_20_half_kopeck_rounds_up_non_member.py
```python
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
```

### tests/test_tc_21_half_kopeck_rounds_up_member.py
```python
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
```

### tests/test_tc_22_threshold_crossing_by_quantity.py
```python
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
```

### tests/test_tc_23_empty_cart_on_open.py
```python
import pytest


def test_tc_23_empty_cart_on_open(app):
    """TC-23: Пустая корзина при открытии страницы. Covers: R-6"""
    login = app.setting("user_login")
    if not login:
        pytest.skip("missing input: user_login (see MISSING.md)")
    password = app.setting("user_password")
    if not password:
        pytest.skip("missing input: user_password (see MISSING.md)")
    empty_text = app.setting("empty_text")
    if not empty_text:
        pytest.skip("missing input: empty_text (see MISSING.md)")
    checkout = app.setting("checkout_button")
    if not checkout:
        pytest.skip("missing input: checkout_button (see MISSING.md)")

    # Precondition: вход под TEST_USER, корзина пуста (новая сессия)
    app.sign_in(login, password)
    # Step 1: открыть страницу корзины
    app.goto("/cart")
    # Step 2: посмотреть текст на странице
    assert "Корзина пуста" in app.text(empty_text), "показан текст «Корзина пуста»"
    # Step 3: кнопка «Оформить заказ» не должна быть доступна для нажатия
    assert not app.is_enabled(checkout), "кнопка «Оформить заказ» неактивна"
```

### tests/test_tc_24_remove_last_item_empties_cart.py
```python
import pytest


def test_tc_24_remove_last_item_empties_cart(app):
    """TC-24: Удаление последнего товара переводит корзину в состояние «пусто». Covers: R-3, R-6"""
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
    remove = app.setting("remove_button")
    if not remove:
        pytest.skip("missing input: remove_button (see MISSING.md)")
    empty_text = app.setting("empty_text")
    if not empty_text:
        pytest.skip("missing input: empty_text (see MISSING.md)")
    checkout = app.setting("checkout_button")
    if not checkout:
        pytest.skip("missing input: checkout_button (see MISSING.md)")

    # Precondition: вход под TEST_USER, в корзине только P8 x 1
    app.sign_in(login, password)
    app.goto(catalog_path)
    app.click(add_p8)
    app.goto("/cart")
    assert app.count(row) == 1, "предусловие: в корзине одна позиция"
    # Step 1: удалить позицию P8
    app.click(f"{row}:nth-child(1) {remove}")
    # Step 2: посмотреть текст на странице и кнопку «Оформить заказ»
    assert "Корзина пуста" in app.text(empty_text), "показан текст «Корзина пуста»"
    assert app.count(row) == 0, "позиций в списке нет"
    assert not app.is_enabled(checkout), "кнопка «Оформить заказ» неактивна"
```

### tests/test_tc_25_member_full_cart_scenario.py
```python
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
```

## Missing inputs
- логин тестового пользователя без отметки «Участник клуба» TEST_USER (setting `user_login`) - TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-20, TC-22, TC-23, TC-24
- пароль тестового пользователя TEST_USER (setting `user_password`) - TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-20, TC-22, TC-23, TC-24
- логин тестового пользователя с отметкой «Участник клуба» TEST_MEMBER (setting `member_login`) - TC-16, TC-17, TC-18, TC-21, TC-25
- пароль тестового пользователя TEST_MEMBER (setting `member_password`) - TC-16, TC-17, TC-18, TC-21, TC-25
- помощник `app.sign_in(login, password)`: вход в аккаунт, в требованиях не описан (вход вне границ) - TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-20, TC-21, TC-22, TC-23, TC-24, TC-25
- путь страницы с каталогом товаров (setting `catalog_path`) - TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-24, TC-25
- селектор кнопки «Добавить в корзину» товара P8, 100,00 (setting `add_p8`) - TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-24, TC-25
- селектор кнопки «Добавить в корзину» товара P6, 199,90 (setting `add_p6`) - TC-11, TC-12
- селектор кнопки «Добавить в корзину» товара P7, 50,00 (setting `add_p7`) - TC-11, TC-12
- селектор кнопки «Добавить в корзину» товара P9, 250,00 (setting `add_p9`) - TC-22
- селектор кнопки «Добавить в корзину» товара P1, 4999,99 (setting `add_p1`) - TC-13, TC-16
- селектор кнопки «Добавить в корзину» товара P2, 5000,00 (setting `add_p2`) - TC-14, TC-17, TC-19, TC-25
- селектор кнопки «Добавить в корзину» товара P3, 5000,01 (setting `add_p3`) - TC-15, TC-18
- селектор кнопки «Добавить в корзину» товара P4, 5000,10 (setting `add_p4`) - TC-20
- селектор кнопки «Добавить в корзину» товара P5, 1000,50 (setting `add_p5`) - TC-21
- селектор строки позиции в корзине; строки идут в порядке добавления (setting `cart_row`) - TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-22, TC-24, TC-25
- селектор поля количества внутри строки позиции (setting `qty_input`) - TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-22, TC-25
- селектор элемента, подтверждающего ввод количества (кнопка «Обновить» или иной способ; Q-1) (setting `qty_confirm`) - TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-22, TC-25
- селектор сообщения о количестве («Не больше 20 штук одного товара» и «Введите целое число от 1 до 20») (setting `qty_message`) - TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10
- селектор цены единицы товара внутри строки позиции (setting `item_price`) - TC-11, TC-12, TC-22, TC-25
- селектор кнопки удаления позиции внутри строки (в требованиях не описана; F-3, Q-3) (setting `remove_button`) - TC-12, TC-24, TC-25
- селектор значения «Сумма» (setting `cart_total`) - TC-11, TC-12, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-25
- селектор значения «Скидка» (setting `cart_discount`) - TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-25
- селектор значения «Итого» (setting `cart_payable`) - TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-25
- селектор текста «Корзина пуста» (setting `empty_text`) - TC-23, TC-24, TC-25
- селектор кнопки «Оформить заказ» (setting `checkout_button`) - TC-23, TC-24, TC-25
- проверка «без перезагрузки страницы» через вкладку Network недоступна действиям `app`; в тестах проверяется только то, что путь остаётся `/cart` (при необходимости нужен помощник `app.page_reloaded()`) - TC-11, TC-12
