# Missing inputs

The requirements did not contain the values below, so the generated tests do not invent them. Each dependent
test reads the value through `app.setting("<name>")` and skips itself with a clear reason while it is empty.

## What to provide

| # | Needed | Used by |
|---|--------|---------|
| 1 | логин тестового пользователя без отметки «Участник клуба» TEST_USER (setting `user_login`) | TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-20, TC-22, TC-23, TC-24 |
| 2 | пароль тестового пользователя TEST_USER (setting `user_password`) | TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-20, TC-22, TC-23, TC-24 |
| 3 | логин тестового пользователя с отметкой «Участник клуба» TEST_MEMBER (setting `member_login`) | TC-16, TC-17, TC-18, TC-21, TC-25 |
| 4 | пароль тестового пользователя TEST_MEMBER (setting `member_password`) | TC-16, TC-17, TC-18, TC-21, TC-25 |
| 5 | помощник `app.sign_in(login, password)`: вход в аккаунт, в требованиях не описан (вход вне границ) | TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-20, TC-21, TC-22, TC-23, TC-24, TC-25 |
| 6 | путь страницы с каталогом товаров (setting `catalog_path`) | TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-24, TC-25 |
| 7 | селектор кнопки «Добавить в корзину» товара P8, 100,00 (setting `add_p8`) | TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-24, TC-25 |
| 8 | селектор кнопки «Добавить в корзину» товара P6, 199,90 (setting `add_p6`) | TC-11, TC-12 |
| 9 | селектор кнопки «Добавить в корзину» товара P7, 50,00 (setting `add_p7`) | TC-11, TC-12 |
| 10 | селектор кнопки «Добавить в корзину» товара P9, 250,00 (setting `add_p9`) | TC-22 |
| 11 | селектор кнопки «Добавить в корзину» товара P1, 4999,99 (setting `add_p1`) | TC-13, TC-16 |
| 12 | селектор кнопки «Добавить в корзину» товара P2, 5000,00 (setting `add_p2`) | TC-14, TC-17, TC-19, TC-25 |
| 13 | селектор кнопки «Добавить в корзину» товара P3, 5000,01 (setting `add_p3`) | TC-15, TC-18 |
| 14 | селектор кнопки «Добавить в корзину» товара P4, 5000,10 (setting `add_p4`) | TC-20 |
| 15 | селектор кнопки «Добавить в корзину» товара P5, 1000,50 (setting `add_p5`) | TC-21 |
| 16 | селектор строки позиции в корзине; строки идут в порядке добавления (setting `cart_row`) | TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-22, TC-24, TC-25 |
| 17 | селектор поля количества внутри строки позиции (setting `qty_input`) | TC-1, TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-22, TC-25 |
| 18 | селектор элемента, подтверждающего ввод количества (кнопка «Обновить» или иной способ; Q-1) (setting `qty_confirm`) | TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10, TC-11, TC-12, TC-22, TC-25 |
| 19 | селектор сообщения о количестве («Не больше 20 штук одного товара» и «Введите целое число от 1 до 20») (setting `qty_message`) | TC-2, TC-3, TC-4, TC-5, TC-6, TC-7, TC-8, TC-9, TC-10 |
| 20 | селектор цены единицы товара внутри строки позиции (setting `item_price`) | TC-11, TC-12, TC-22, TC-25 |
| 21 | селектор кнопки удаления позиции внутри строки (в требованиях не описана; F-3, Q-3) (setting `remove_button`) | TC-12, TC-24, TC-25 |
| 22 | селектор значения «Сумма» (setting `cart_total`) | TC-11, TC-12, TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-25 |
| 23 | селектор значения «Скидка» (setting `cart_discount`) | TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-25 |
| 24 | селектор значения «Итого» (setting `cart_payable`) | TC-13, TC-14, TC-15, TC-16, TC-17, TC-18, TC-19, TC-20, TC-21, TC-22, TC-25 |
| 25 | селектор текста «Корзина пуста» (setting `empty_text`) | TC-23, TC-24, TC-25 |
| 26 | селектор кнопки «Оформить заказ» (setting `checkout_button`) | TC-23, TC-24, TC-25 |
| 27 | проверка «без перезагрузки страницы» через вкладку Network недоступна действиям `app`; в тестах проверяется только то, что путь остаётся `/cart` (при необходимости нужен помощник `app.page_reloaded()`) | TC-11, TC-12 |

## How to provide it

1. Pass a value to `qa-agent-pipeline run-tests` with `--setting name=value`, or in the variable `R2T_SETTING_<NAME>` (better for passwords);
   a test gets it from `app.setting(name)`.
2. Or add the missing facts to the requirements and run the pipeline again.
3. Until then the tests that need a value only skip, and they are not a proof of anything.
