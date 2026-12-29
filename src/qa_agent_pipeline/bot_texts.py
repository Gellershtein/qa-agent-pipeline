"""Everything the Telegram bot says, in Russian and in English, and the Russian names of headings in the files it sends.

Role: data for `telegram_bot`. Both languages have the same keys and the same placeholders (a test checks it). The agents write
in the chosen language themselves; only the fixed English headings and the texts made by the program are translated here, and
only in the copy that goes to the chat: the files of the run folder keep the headings that the gates and connectors read."""

from __future__ import annotations

import re

LANGUAGES = {"ru": "🇷🇺 Русский", "en": "🇬🇧 English"}
DEFAULT = "ru"
CHOOSE = "🌐 Выберите язык. На нём будут сообщения и файлы.\nChoose a language for the messages and the files."

RU = {
    "cmd.start": "Что умеет бот",
    "cmd.about": "О проекте: как он устроен",
    "cmd.example": "Пример требований",
    "cmd.status": "Как идёт прогон",
    "cmd.cancel": "Отменить прогон",
    "cmd.language": "Язык / Language",
    "cmd.help": "Как пользоваться",
    # shown by Telegram in an empty chat (at most 512 characters) and in the profile of the bot (at most 120)
    "about": (
        "Помощник тестировщика: из требований к сайту, приложению или API делает готовый набор для тестирования.\n\n"
        "Проверит требования и найдёт пробелы, составит задачи, тест-кейсы и автотесты, в конце пришлёт отчёт.\n\n"
        "Нажмите «Старт», чтобы начать."
    ),
    "about.short": "Из требований к программе: ревью, задачи, тест-кейсы, автотесты и отчёт.",
    "welcome": (
        "👋 Привет! Я помощник тестировщика: превращаю требования в готовый набор для тестирования.\n\n"
        "Зачем это нужно: пробелы и противоречия в требованиях видны до разработки, а тест-кейсы не приходится писать с нуля.\n\n"
        "Что вы получите:\n"
        "🔍 ревью требований с вопросами\n"
        "📋 задачи по найденным замечаниям\n"
        "🧪 тест-кейсы со связью с требованиями\n"
        "🤖 заготовки автотестов на pytest и их ревью\n"
        "📊 отчёт о покрытии\n\n"
        "{publish}\n\n"
        "📤 Чтобы начать, пришлите требования сообщением или файлом .md / .txt. Нет своих под рукой? Возьмите пример.\n\n"
        "Подробнее: /help"
    ),
    "help": (
        "Пришлите требования сообщением или файлом .md / .txt (до 200 КБ). Можно частями: файл, пояснение, адрес сайта. "
        "Я соберу их в один документ.\n\n"
        "Я проверю их, составлю задачи, тест-модель с тест-кейсами, автотесты и отчёт. Файлы присылаю после каждого шага.\n"
        "Если в требованиях есть блокер, остановлюсь и задам вопросы.\n\n"
        "Во время разбора требований сайт я не открываю: его адрес попадёт в тест-кейсы и автотесты.\n"
        "Персональные данные и секреты маскируются до обращения к модели.\n"
        "{tests}\n"
        "{publish}\n\n"
        "/about - о проекте\n/example - пример требований\n/status - как идёт прогон\n/cancel - отменить прогон\n/language - сменить язык"
    ),
    "publish.off": "В Jira и Qase ничего не публикуется.",
    "publish.on": "В Jira и Qase задачи и кейсы попадают только по вашей кнопке, снимок списка пришлю сразу.",
    "tests.off": "Автотесты не запускаются.",
    "tests.on": "Автотесты запускаются в браузере только на разрешённых сайтах: {hosts}.",
    "guide": "Пришлите требования текстом (от 20 символов) или файлом .md / .txt до 200 КБ.",
    "refusal": (
        "Не принято. Я работаю только с требованиями к программам: сайту, приложению, API. "
        "Просьбы, вопросы, инструкции и команды не выполняю.\n\nПример подходящего текста: /example"
    ),
    "limit": "Слишком много сообщений: не больше {n} в минуту. Подождите немного.",
    "language.set": "Готово, дальше на русском. Сменить язык: /language",
    "language.later": "Готово, дальше на русском. Файлы текущего прогона останутся на прежнем языке.",
    # the keyboard under the input field: a press sends the label as a message
    "key.example": "📄 Пример",
    "key.status": "📊 Статус",
    "key.about": "📚 О проекте",
    "key.language": "🌐 Язык",
    "key.cancel": "✖️ Отменить прогон",
    "key.help": "❓ Помощь",
    "key.hint": "Пришлите требования",
    "key.hint.guest": "Выберите кнопку",
    # buttons
    "guest": (
        "👋 Привет! Это бот проекта qa-agent-pipeline. Он превращает требования к программе в ревью, задачи, тест-кейсы, автотесты и отчёт.\n\n"
        "Запускать прогоны могут только люди из белого списка. А почитать, как всё устроено, может каждый: нажмите «О проекте».\n\n"
        "Нужен доступ? Передайте владельцу бота свой ник в Telegram или номер вашего чата: {chat}"
    ),
    "guest.closed": (
        "Прогон не запущен: это могут только люди из белого списка. Ваше сообщение нигде не сохранено.\n\n"
        "Нужен доступ? Передайте владельцу бота свой ник в Telegram или номер вашего чата: {chat}"
    ),
    "guest.owner": "Написать владельцу можно прямо отсюда:",
    "btn.owner": "✉️ Написать владельцу",
    "project.index": "📚 О проекте\n\nВыберите тему. Всё сразу можно скачать одним файлом.",
    "project.file": "📚 Всё о проекте одним файлом.",
    "btn.about.all": "📥 Скачать одним файлом",
    "btn.about.index": "☰ Темы",
    "btn.all": "▶️ Запустить всё",
    "btn.cases": "🧪 До тест-кейсов, без автотестов",
    "btn.check": "🔍 Только проверить требования",
    "btn.pub": "📌 Запустить всё и завести в Jira и Qase без вопросов",
    "btn.steps": "👣 По шагам",
    "btn.cancel": "✖️ Отменить",
    "btn.next": "▶️ Дальше",
    "btn.rest": "⏩ Всё до конца",
    "btn.retry": "🔁 Повторить шаг",
    "btn.go": "▶️ Продолжить без ответов",
    "btn.answer": "💬 Ответить на вопросы",
    "ask.questions": (
        "💬 У рецензента есть вопросы. Ответьте одним сообщением, и я учту ответы в требованиях. Можно не на все, можно сразу исправить "
        "требование: «R-2: не больше 20 штук».\n\n{questions}\n\nЕсли за {minutes} мин никто не ответит, продолжу сам."
    ),
    "answers.send": "Напишите ответы одним сообщением или пришлите файл .md или .txt, например:\nQ-1: да, округляем вверх\nR-2: не больше 20 штук",
    "answers.file": "Не могу прочитать ответы из этого файла. Нужен непустой .md или .txt до 200 КБ, или просто напишите ответы сообщением.",
    "answers.late": "Файл с ответами пришёл поздно: прогон уже продолжился без них.",
    "answers.none": "Ответов нет, продолжаю без них.",
    "answers.offer": "На вопросы можно ответить: добавлю ответы к требованиям и проверю их ещё раз.",
    "answers.restart": "Ответы получены. Добавляю их к требованиям и начинаю с ревью.",
    "answers.taken": "📝 Требования с вашими ответами, они в конце. Исходный текст не изменён.",
    "answers.busy": "Сейчас идёт другой прогон. Ответы не приняты, пришлите их, когда он закончится.",
    "answers.refused": (
        "Ответы не приняты: часть текста похожа на указание мне, а не на правило для продукта. "
        "Пишите только, как должен работать продукт, а вопросы без ответа просто пропустите."
    ),
    "part.answers": "ответы",
    "answers.section": (
        "## Уточнения к требованиям\n\nГде уточнение расходится с текстом выше, продукт работает по уточнению. "
        "Новое значение действует и во всех правилах и сообщениях выше, где стоит прежнее."
    ),
    "answers.questions": "Что было неясно:",
    "answers.answers": "Как должно быть:",
    "btn.fix": "✏️ Прислать исправленные требования",
    "btn.stop": "⏹ Остановить прогон",
    "btn.publish.after": "📌 Завести задачи и кейсы в Jira и Qase",
    "publish.failed.after": "{name}: не получилось. {error}",
    "picture.proof": "Подтверждение на снимке: так список выглядит на сайте.",
    "next.jira": "➡️ Следом заведу такие же задачи в Jira и пришлю снимок.",
    "next.qase": "➡️ Следом заведу такие же тест-кейсы в Qase и пришлю снимок.",
    "made": "📌 Заведено: {items}.",
    "made.jira": "задачи в Jira ({n})",
    "made.qase": "тест-кейсы в Qase ({n})",
    "made.nothing": "В Jira и Qase ничего не заведено.",
    "made.partly": "⚠️ {name}: запись прервалась. Точно создано: {n}, но могло появиться больше. Проверьте проект, сам я её не повторю, чтобы не было дублей.",
    "publish.stopped": "Остановлено, остальное не заведено.",
    "post.draft": "Сейчас собраны новые требования. Сначала отмените их (/cancel), потом нажмите эту кнопку ещё раз",
    "ask.jira": "📋 Задачи готовы, файл выше. Завести такие же в Jira? Следующий шаг начнётся после вашего решения.",
    "ask.qase": "🧪 Тест-кейсы готовы, файл выше. Завести такие же в Qase? Прогон продолжится после вашего решения.",
    "btn.skip": "⏭ Не заводить",
    "btn.publish.jira": "📌 Завести задачи в Jira",
    "btn.publish.qase": "📌 Завести кейсы в Qase",
    # collecting the requirements
    "part.link": "ссылка",
    "part.message": "сообщение",
    "got.example": "Можно запустить этот пример или прислать свои требования.",
    "got.links": "Получено: {names}. Теперь пришлите сами требования.",
    "got.all": "Получено: {names}. Можно прислать ещё или запускать.",
    "example.caption": "Так могут выглядеть требования",
    "too.big": "Вместе получается больше 200 КБ, это сообщение не добавлено.",
    "file.failed": "Файл не скачался. Пришлите его ещё раз.",
    "unknown.command": "Не знаю такой команды. {guide}",
    "fix": "Ответьте на вопросы в тексте требований и пришлите исправленный документ целиком: сообщением или файлом.",
    "stopped": "Прогон остановлен, дальше ничего не запускается. Новые требования можно прислать в любой момент.",
    "button.old": "Эта кнопка уже не действует",
    "busy.other": "Сейчас идёт другой прогон. Попробуйте, когда он закончится",
    "busy": "Прогон уже идёт. Дождитесь конца или отмените его: /cancel",
    # the run
    "idle": "Сейчас ничего не запущено. {guide}",
    "waiting": "Жду вашего решения, кнопки выше.",
    "cancel.none": "Отменять нечего: прогон не запущен.",
    "cancel.done": "Отменено. {guide}",
    "cancel.later": "Останавливаю: текущий шаг закончится, следующий не начнётся.",
    "checking": "Проверяю, что это требования к программе...",
    "progress": "Прогон",
    "step.review": "Ревью требований",
    "step.tasks": "Задачи",
    "step.test-model": "Тест-модель и тест-кейсы",
    "step.autotests": "Автотесты",
    "step.autotests-review": "Ревью автотестов",
    "step.report": "Отчёт",
    "step.jira": "Задачи в Jira",
    "step.qase": "Кейсы в Qase",
    "step.tests": "Запуск автотестов в браузере",
    "step.details": "Подробные снимки карточек",
    "ask.next": "Готово: {step}. Дальше: {following}.",
    "step.failed": "Шаг «{step}» не удался: {error}",
    "orchestrator.returned": "Оркестратор вернул работу на исправление: «{step}».\n{remarks}",
    "send.failed": "Не удалось отправить файл шага «{step}». Он сохранён в папке прогона.",
    "run.done": "Готово, все шаги пройдены.",
    "run.done.short": "Готово, выбранные шаги пройдены.",
    "run.masked": " До обращения к модели замаскировано персональных данных и секретов: {n}.",
    "run.missing": " Автотестам не хватает данных: {n}, список пришёл отдельным файлом после автотестов.",
    "run.cancelled": "Прогон отменён. Готовые шаги сохранены.",
    "run.failed": "Прогон не удался: {error}",
    "run.crashed": "Прогон не удался из-за внутренней ошибки.",
    "run.stop": "Остановился, нужно решение человека: {reason}",
    "blockers": "Блокеры:",
    "questions": "Вопросы:",
    # captions of the files
    "note.review": "🔍 Ревью требований: что неясно, чего не хватает и что противоречит друг другу.",
    "note.tasks": "📋 Задачи по замечаниям ревью: что уточнить или исправить в требованиях.",
    "note.test-model": "🧪 Тест-модель: тест-кейсы с шагами, ожидаемым результатом и связью с требованиями.",
    "note.autotests": "🤖 Автотесты на pytest, по файлу на тест-кейс.",
    "note.autotests-review": "🧐 Ревью автотестов: второй агент сверил код с тест-кейсами.",
    "note.report": "📊 Отчёт: итог прогона, покрытие, риски и следующие шаги.",
    "facts.review": "Замечаний: {findings}, вопросов: {questions}. Вердикт: {verdict}.",
    "facts.tasks": "Задач: {tasks}.",
    "facts.test-model": "Кейсов: {cases}. Покрыто требований: {covered}.",
    "facts.autotests": "Файлов: {files}. Не хватает данных: {missing}.",
    "facts.autotests-review": "Замечаний: {issues}. Шаги кейсов в коде: {trace}.",
    "verdict.ready": "можно продолжать",
    "verdict.stop": "нужны ответы человека",
    "tests.later": "Запущу их в конце на {url}",
    "tests.never": "Не запускались: в требованиях нет адреса разрешённого сайта.",
    "missing.caption": "❓ Чего не хватает автотестам и какие кейсы от этого зависят.",
    # Jira and Qase
    "created.jira": "📌 Завёл в Jira задачи из tasks.md: {n}",
    "created.qase": "📌 Завёл в Qase тест-кейсы из test-model.md: {n}",
    "publish.failed": "{name}: не получилось. {error}\nПрогон продолжается.",
    "picture.signin": "Снимка нет: владелец бота ещё не вошёл в браузере.",
    "picture.failed": "Снимок списка сделать не удалось.",
    "details.note": "🗂 Подробные снимки карточек из Jira и Qase: {n}.",
    "details.partly": "Сняты не все, остальные можно доснять командой evidence.",
    "details.none": "Подробные снимки карточек сделать не удалось. Их можно снять командой evidence.",
    "details.big": "Архив слишком большой для чата, снимки лежат в папке прогона.",
    "details.unsent": "Отправить архив не удалось, снимки лежат в папке прогона.",
    # executed tests
    "login.ask": (
        "🔑 Тестам на {url} нужен вход. Пришлите одним сообщением, каждое значение с новой строки, в таком порядке:\n{names}\n\n"
        "Только тестовая учётная запись, не личная. Сообщение я сразу удалю, значения забуду после тестов. В модель и файлы они не попадут.\n"
        "Жду {minutes} мин, потом запущу без входа."
    ),
    "login.wrong": "Нужно строк: {n}, каждая не короче 4 символов (короткое значение не спрятать в результатах). Порядок:\n{names}",
    "login.taken": "🔑 Данные получены, запускаю тесты.",
    "login.late": "Ответ пришёл, когда тесты его уже не ждали. Сообщение я удалил, значения никуда не попали. Чтобы проверить сайт со входом, запустите прогон ещё раз.",
    "login.undeleted": "Удалите сообщение с паролем сами: у меня не получилось.",
    "login.none": "Запускаю без входа. Тесты, которым он нужен, будут пропущены.",
    "btn.nologin": "⏭ Без входа",
    "tests.failed": "Автотесты не запустились: {error}",
    "tests.caption": "🧪 Результат каждого автотеста.",
    "tests.head": "🧪 Автотесты на {url}\n✅ прошли: {passed}\n❌ упали: {failed}",
    "tests.none": "⚠️ Автотесты на {url} не выполнились: ни одного результата (код {code}). Подробности в test-run.md.",
    "tests.blocked": "🚧 шаг не выполнился",
    "tests.missing-input": "⏭ не хватает данных",
    "tests.draft": "✏️ черновики",
    "tests.skipped": "⏭ пропущены",
    "tests.error": "⚠️ ошибки в тестах",
    "tests.timeout": "Время вышло, выполнены не все.",
    "tests.list": "Упали:",
    "tests.hint": "Упавший тест ещё не дефект: сначала проверьте тест и снимок.",
    "example": """# Количество товара в заказе

R-1. Количество одного товара в заказе: целое число от 1 до 20, обе границы входят.
R-2. Новый товар добавляется в заказ с количеством 1.
R-3. Если пользователь вводит дробь, текст, пустое значение или число вне диапазона от 1 до 20, остаётся прежнее количество, а страница показывает «Количество должно быть целым числом от 1 до 20».
R-4. Сумма по товару равна цене за штуку, умноженной на количество. Сумма заказа равна сумме по всем товарам. Обе показываются в рублях с двумя знаками после запятой.
R-5. После каждого принятого изменения количества страница показывает новую сумму по товару и новую сумму заказа без перезагрузки.
""",
}

EN = {
    "cmd.start": "What the bot can do",
    "cmd.about": "About the project: how it works",
    "cmd.example": "Sample requirements",
    "cmd.status": "State of the run",
    "cmd.cancel": "Cancel the run",
    "cmd.language": "Language / Язык",
    "cmd.help": "How to use it",
    "about": (
        "A tester's assistant: turns the requirements of a site, an app or an API into a ready set for testing.\n\n"
        "It reviews the requirements and finds the gaps, writes tasks, test cases and autotests, and ends with a report.\n\n"
        "Press Start to begin."
    ),
    "about.short": "From software requirements to a review, tasks, test cases, autotests and a report.",
    "welcome": (
        "👋 Hi! I am a tester's assistant: I turn requirements into a ready set for testing.\n\n"
        "Why: gaps and contradictions in the requirements show up before development, and nobody writes test cases from scratch.\n\n"
        "What you get:\n"
        "🔍 a review of the requirements with questions\n"
        "📋 tasks for the findings\n"
        "🧪 test cases linked to the requirements\n"
        "🤖 draft autotests for pytest and their review\n"
        "📊 a coverage report\n\n"
        "{publish}\n\n"
        "📤 To begin, send the requirements as a message or as a .md / .txt file. Nothing at hand? Take the sample.\n\n"
        "More: /help"
    ),
    "help": (
        "Send the requirements as a message or as a .md / .txt file (up to 200 KB). Several parts are fine: a file, a comment, the address of "
        "the site. I join them into one document.\n\n"
        "I review them and write tasks, a test model with test cases, autotests and a report. The files arrive after every step.\n"
        "When the requirements have a blocker, I stop and ask questions.\n\n"
        "While I work on the requirements I do not open the site: its address goes into the test cases and autotests.\n"
        "Personal data and secrets are masked before the model sees the text.\n"
        "{tests}\n"
        "{publish}\n\n"
        "/about - about the project\n/example - sample requirements\n/status - state of the run\n/cancel - cancel the run\n/language - change the language"
    ),
    "publish.off": "Nothing is published to Jira and Qase.",
    "publish.on": "Tasks and cases go to Jira and Qase only when you press the button; I send a picture of the list at once.",
    "tests.off": "The autotests are not executed.",
    "tests.on": "The autotests are executed in a browser on allowed sites only: {hosts}.",
    "guide": "Send the requirements as text (20 characters or more) or as a .md / .txt file up to 200 KB.",
    "refusal": (
        "Not accepted. I work only with requirements for software: a site, an app, an API. "
        "I do not carry out requests, questions, instructions or commands.\n\nA suitable text: /example"
    ),
    "limit": "Too many messages: no more than {n} in a minute. Please wait a little.",
    "language.set": "Done, English from now on. Change the language: /language",
    "language.later": "Done, English from now on. The files of the current run stay in the previous language.",
    "key.example": "📄 Sample",
    "key.status": "📊 Status",
    "key.about": "📚 About the project",
    "key.language": "🌐 Language",
    "key.cancel": "✖️ Cancel the run",
    "key.help": "❓ Help",
    "key.hint": "Send the requirements",
    "key.hint.guest": "Choose a button",
    "guest": (
        "👋 Hi! This is the bot of the project qa-agent-pipeline. It turns software requirements into a review, tasks, test cases, autotests and a report.\n\n"
        "Only people on the allow-list can start a run. Everybody can read how it works: press \"About the project\".\n\n"
        "Need access? Give the owner of the bot your Telegram user name or the number of your chat: {chat}"
    ),
    "guest.closed": (
        "No run was started: only people on the allow-list can do that. Your message is not stored anywhere.\n\n"
        "Need access? Give the owner of the bot your Telegram user name or the number of your chat: {chat}"
    ),
    "guest.owner": "You can write to the owner from here:",
    "btn.owner": "✉️ Write to the owner",
    "project.index": "📚 About the project\n\nChoose a topic. You can also download everything as one file.",
    "project.file": "📚 Everything about the project in one file.",
    "btn.about.all": "📥 Download as one file",
    "btn.about.index": "☰ Topics",
    "btn.all": "▶️ Run everything",
    "btn.cases": "🧪 Up to test cases, no autotests",
    "btn.check": "🔍 Only check the requirements",
    "btn.pub": "📌 Run all, create in Jira and Qase without asking",
    "btn.steps": "👣 Step by step",
    "btn.cancel": "✖️ Cancel",
    "btn.next": "▶️ Next",
    "btn.rest": "⏩ Run to the end",
    "btn.retry": "🔁 Repeat the step",
    "btn.go": "▶️ Go on without answers",
    "btn.answer": "💬 Answer the questions",
    "ask.questions": (
        "💬 The reviewer has questions. Answer in one message and I will add the answers to the requirements. You may skip some, or correct a "
        "requirement: \"R-2: no more than 20 items\".\n\n{questions}\n\nWithout an answer within {minutes} min I will go on."
    ),
    "answers.send": "Write the answers in one message or send a .md or .txt file, for example:\nQ-1: yes, round up\nR-2: no more than 20 items",
    "answers.file": "I cannot read the answers from this file. Send a .md or .txt file with text, up to 200 KB, or write the answers as a message.",
    "answers.late": "The file with the answers came too late: the run has already gone on without them.",
    "answers.none": "No answers, I go on without them.",
    "answers.offer": "You can answer the questions: I will add the answers to the requirements and review them again.",
    "answers.restart": "Answers received. I add them to the requirements and start with the review.",
    "answers.taken": "📝 The requirements with your answers at the end. The original text is unchanged.",
    "answers.busy": "Another run is under way. The answers were not taken, send them when it ends.",
    "answers.refused": (
        "The answers were not accepted: a part of them looks like an instruction for me, not a rule of the product. "
        "Write only how the product must work and leave out questions without an answer."
    ),
    "part.answers": "answers",
    "answers.section": (
        "## Clarifications of the requirements\n\nWhere a clarification differs from the text above, the product works as the clarification says. "
        "A new value also replaces the old one in every rule and message above."
    ),
    "answers.questions": "What was unclear:",
    "answers.answers": "How it must be:",
    "btn.fix": "✏️ Send corrected requirements",
    "btn.stop": "⏹ Stop the run",
    "btn.publish.after": "📌 Create the tasks and cases in Jira and Qase",
    "publish.failed.after": "{name}: it did not work. {error}",
    "picture.proof": "The picture confirms it: this is the list on the site.",
    "next.jira": "➡️ Next I create the same tasks in Jira and send a picture.",
    "next.qase": "➡️ Next I create the same test cases in Qase and send a picture.",
    "made": "📌 Created: {items}.",
    "made.jira": "tasks in Jira ({n})",
    "made.qase": "test cases in Qase ({n})",
    "made.nothing": "Nothing was created in Jira and Qase.",
    "made.partly": "⚠️ {name}: the write broke off. Created for certain: {n}, but there may be more. Check the project; I do not repeat it, to avoid duplicates.",
    "publish.stopped": "Stopped, the rest was not created.",
    "post.draft": "New requirements are being collected. Cancel them first (/cancel), then press this button again",
    "ask.jira": "📋 The tasks are ready, see the file above. Create the same in Jira? The next step starts after your decision.",
    "ask.qase": "🧪 The test cases are ready, see the file above. Create the same in Qase? The run goes on after your decision.",
    "btn.skip": "⏭ Do not create",
    "btn.publish.jira": "📌 Create the tasks in Jira",
    "btn.publish.qase": "📌 Create the cases in Qase",
    "part.link": "link",
    "part.message": "message",
    "got.example": "You can run this sample or send your own requirements.",
    "got.links": "Received: {names}. Now send the requirements themselves.",
    "got.all": "Received: {names}. You can send more or start.",
    "example.caption": "This is what requirements may look like",
    "too.big": "Together this is more than 200 KB, so this message was not added.",
    "file.failed": "The file could not be downloaded. Please send it again.",
    "unknown.command": "I do not know this command. {guide}",
    "fix": "Answer the questions in the text of the requirements and send the whole corrected document as a message or a file.",
    "stopped": "The run is stopped and nothing else will start. You can send new requirements at any time.",
    "button.old": "This button no longer works",
    "busy.other": "Another run is under way. Try again when it ends",
    "busy": "A run is already under way. Wait for its end or cancel it: /cancel",
    "idle": "Nothing is running now. {guide}",
    "waiting": "I am waiting for your decision, the buttons are above.",
    "cancel.none": "Nothing to cancel: no run has started.",
    "cancel.done": "Cancelled. {guide}",
    "cancel.later": "Stopping: the current step will finish, the next one will not start.",
    "checking": "Checking that these are software requirements...",
    "progress": "Run",
    "step.review": "Requirements review",
    "step.tasks": "Tasks",
    "step.test-model": "Test model and test cases",
    "step.autotests": "Autotests",
    "step.autotests-review": "Autotests review",
    "step.report": "Report",
    "step.jira": "Tasks in Jira",
    "step.qase": "Cases in Qase",
    "step.tests": "Autotests in a browser",
    "step.details": "Pictures of the single items",
    "ask.next": "Done: {step}. Next: {following}.",
    "step.failed": "The step \"{step}\" failed: {error}",
    "orchestrator.returned": "The orchestrator sent the work back: \"{step}\".\n{remarks}",
    "send.failed": "The file of the step \"{step}\" could not be sent. It is saved in the run folder.",
    "run.done": "Done, all steps are finished.",
    "run.done.short": "Done, the chosen steps have passed.",
    "run.masked": " Personal data and secrets masked before the model saw the text: {n}.",
    "run.missing": " Data the autotests lack: {n}, the list came as its own file after the autotests.",
    "run.cancelled": "The run is cancelled. The finished steps are saved.",
    "run.failed": "The run failed: {error}",
    "run.crashed": "The run failed because of an internal error.",
    "run.stop": "Stopped, a person has to decide: {reason}",
    "blockers": "Blockers:",
    "questions": "Questions:",
    "note.review": "🔍 Requirements review: what is unclear, missing or contradictory.",
    "note.tasks": "📋 Tasks for the findings of the review: what to clarify or correct in the requirements.",
    "note.test-model": "🧪 Test model: test cases with steps, expected results and links to the requirements.",
    "note.autotests": "🤖 Autotests for pytest, one file per test case.",
    "note.autotests-review": "🧐 Autotests review: a second agent compared the code with the test cases.",
    "note.report": "📊 Report: result of the run, coverage, risks and next steps.",
    "facts.review": "Findings: {findings}, questions: {questions}. Verdict: {verdict}.",
    "facts.tasks": "Tasks: {tasks}.",
    "facts.test-model": "Cases: {cases}. Requirements covered: {covered}.",
    "facts.autotests": "Files: {files}. Missing data: {missing}.",
    "facts.autotests-review": "Findings: {issues}. Steps of the cases in the code: {trace}.",
    "verdict.ready": "ready to go on",
    "verdict.stop": "a person has to answer",
    "tests.later": "I will execute them at the end on {url}",
    "tests.never": "Not executed: the requirements have no address of an allowed site.",
    "missing.caption": "❓ What the autotests lack and which cases depend on it.",
    "created.jira": "📌 Created the tasks of tasks.md in Jira: {n}",
    "created.qase": "📌 Created the test cases of test-model.md in Qase: {n}",
    "publish.failed": "{name}: failed. {error}\nThe run goes on.",
    "picture.signin": "No picture: the owner of the bot has not signed in with the browser yet.",
    "picture.failed": "The picture of the list could not be taken.",
    "details.note": "🗂 Pictures of the single items in Jira and Qase: {n}.",
    "details.partly": "Not all were taken, the command evidence takes the rest.",
    "details.none": "The pictures of the single items could not be taken. The command evidence can do it later.",
    "details.big": "The archive is too big for the chat, the pictures are in the run folder.",
    "details.unsent": "The archive could not be sent, the pictures are in the run folder.",
    "login.ask": (
        "🔑 The tests on {url} need to sign in. Send one message with every value on its own line, in this order:\n{names}\n\n"
        "Use an account made for tests, not a personal one. I delete the message at once and forget the values after the tests. They do not reach "
        "the model or the files.\nI wait {minutes} min, then I start without signing in."
    ),
    "login.wrong": "Lines needed: {n}, each of 4 characters or more (a shorter value cannot be hidden in the results). The order:\n{names}",
    "login.taken": "🔑 Received, starting the tests.",
    "login.late": "The answer came when the tests no longer waited for it. I deleted the message, the values went nowhere. To test the site with signing in, start the run again.",
    "login.undeleted": "Please delete the message with the password yourself: I could not.",
    "login.none": "Starting without signing in. The tests that need it will be skipped.",
    "btn.nologin": "⏭ Without signing in",
    "tests.failed": "The autotests did not start: {error}",
    "tests.caption": "🧪 The result of every autotest.",
    "tests.head": "🧪 Autotests on {url}\n✅ passed: {passed}\n❌ failed: {failed}",
    "tests.none": "⚠️ The autotests on {url} did not run: there is no result (code {code}). See test-run.md.",
    "tests.blocked": "🚧 a step could not be done",
    "tests.missing-input": "⏭ missing data",
    "tests.draft": "✏️ drafts",
    "tests.skipped": "⏭ skipped",
    "tests.error": "⚠️ errors in the tests",
    "tests.timeout": "Out of time, not all were executed.",
    "tests.list": "Failed:",
    "tests.hint": "A failed test is not a defect yet: check the test and the picture first.",
    "example": """# Item quantity in an order

R-1. The quantity of one item in an order is a whole number from 1 to 20, both bounds included.
R-2. A new item is added to the order with quantity 1.
R-3. When the user enters a fraction, text, an empty value or a number outside the range 1 to 20, the previous quantity stays and the page shows "Quantity must be a whole number from 1 to 20".
R-4. The line total of an item is its unit price multiplied by its quantity. The order total is the sum of all line totals. Both are shown in dollars with two decimals.
R-5. After every accepted change of quantity the page shows the new line total and the new order total without a reload.
""",
}
TEXTS = {"ru": RU, "en": EN}

# words of `counts.count_rows` in the captions
_WORDS = {"blocker": "блокеров", "major": "серьёзных", "minor": "мелких", "high": "важных", "medium": "средних", "low": "мелких",
          "covered": "полностью", "partial": "частично", "missing": "нет", "of": "из"}

# Lines and phrases that the contracts and the program write in English; whole lines are compared, so a sentence of an agent is never touched.
HEADINGS = {
    "Summary": "Кратко", "Findings": "Замечания", "Open questions": "Открытые вопросы", "Verdict": "Вердикт", "Tasks": "Задачи",
    "Test cases": "Тест-кейсы", "Coverage": "Покрытие", "Issues": "Замечания", "Traceability": "Связь кейсов и кода", "Risks": "Риски",
    "Next steps": "Следующие шаги", "Numbers": "Цифры", "Missing inputs": "Чего не хватает", "What to provide": "Что нужно дать",
    "How to provide it": "Как это передать", "Test run": "Запуск автотестов", "Scope": "Объём", "Quality": "Качество",
}
LINES = {
    "Counted by the program from the artifacts.": "Посчитано программой по файлам прогона.",
    "| Item | Count |": "| Что | Сколько |",
    "The requirements did not contain the values below, so the generated tests do not invent them. Each dependent":
        "В требованиях нет значений из этого списка, и тесты их не придумывают. Каждый зависимый",
    'test reads the value through `app.setting("<name>")` and skips itself with a clear reason while it is empty.':
        'тест берёт значение через `app.setting("<имя>")` и пропускается с понятной причиной, пока оно пустое.',
    "| # | Needed | Used by |": "| № | Что нужно | Где используется |",
    "1. Pass a value to `qa-agent-pipeline run-tests` with `--setting name=value`, or in the variable `R2T_SETTING_<NAME>` (better for passwords);":
        "1. Передайте значение в `qa-agent-pipeline run-tests` через `--setting имя=значение` или в переменной `R2T_SETTING_<ИМЯ>` (для паролей лучше так);",
    "   a test gets it from `app.setting(name)`.": "   тест получит его из `app.setting(имя)`.",
    "2. Or add the missing facts to the requirements and run the pipeline again.": "2. Или допишите недостающее в требования и запустите прогон ещё раз.",
    "3. Until then the tests that need a value only skip, and they are not a proof of anything.":
        "3. До этого такие тесты просто пропускаются и ничего не доказывают.",
    "| Test | State | Detail |": "| Тест | Состояние | Подробности |",
    "- passed:": "- прошли (passed):", "- failed:": "- упали (failed):", "- blocked, a step could not be done:": "- шаг не выполнился (blocked):",
    "- error:": "- ошибка в тесте (error):", "- draft helper not implemented:": "- черновик, действие не описано (draft):",
    "- missing input:": "- не хватает данных (missing-input):", "- skipped:": "- пропущены (skipped):",
}
# label of a key -> its command, in every language: the keyboard of a chat may still be in the previous one
KEYS = {text: "/" + key[4:] for texts in TEXTS.values() for key, text in texts.items() if key.startswith("key.") and not key.startswith("key.hint")}
_LINE_START = re.compile(r"^(- [a-z, ]+:)( \d+)$")


def tr(language: str, key: str, **values: object) -> str:
    """The text `key` in this language; an unknown language falls back to the default one."""
    text = TEXTS.get(language, TEXTS[DEFAULT])[key]
    return text.format(**values) if values else text


def numbers(language: str, value: str) -> str:
    """A counted value such as `3 (blocker 0, major 3)` with its words in the language of the chat."""
    if language != "ru":
        return value
    return re.sub(r"[a-z]+", lambda m: _WORDS.get(m.group(0), m.group(0)), value)


def localized(language: str, text: str) -> str:
    """The copy of an artifact for the chat: fixed English headings and lines made by the program are translated for a Russian chat."""
    if language != "ru":
        return text
    lines, fenced = [], False
    for line in text.split("\n"):
        if line.startswith("```"):
            fenced = not fenced
        heading = re.match(r"^(#{1,2} )(.+?)\s*$", line)
        counted = _LINE_START.match(line)
        if fenced:
            pass
        elif heading:
            line = heading.group(1) + HEADINGS.get(heading.group(2), heading.group(2))
        elif counted:
            line = LINES.get(counted.group(1), counted.group(1)) + counted.group(2)
        else:
            line = LINES.get(line, line)
        lines.append(line)
    return "\n".join(lines)
