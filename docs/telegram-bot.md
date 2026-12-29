# Telegram bot

`qa-agent-pipeline bot [--provider NAME]` takes requirements in a chat, runs the pipeline and sends the files of every step back.
A chat first chooses its language, Russian or English. What it sends before the choice is kept and handled after it. The messages, the captions and the files are in it, whatever the language of the requirements.

## Setup

| Variable | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from @BotFather |
| `TELEGRAM_ALLOWED_CHATS` | the allow-list, comma-separated: chat ids and user names such as `@ivan_petrov` that may start runs; everybody else is a guest |
| `TELEGRAM_OWNER` | user name of the owner, such as `@ivan_petrov`: guests get a button that opens a chat with this person; empty = no button |
| `TELEGRAM_PUBLISH` | `on` lets the chats create tasks in Jira and cases in Qase with a button; `off` by default |
| `TELEGRAM_TEST_HOSTS` | hosts, comma-separated, on which the bot may run the generated tests at the end of a run; empty = never |
| `TELEGRAM_MAX_PER_MINUTE` | messages, commands and buttons served per chat in a minute, 20 by default |

At the start the bot checks the token and publishes its command menu and its description, which Telegram shows in an empty chat. Stop it with Ctrl+C; a run that is under way ends with it.

To keep everything on your own computer, run the bot on a local model ([providers](providers.md)):

```bash
R2T_OPENAI_MODEL=<local model name> qa-agent-pipeline bot --provider openai-compatible
```

## In the chat

1. Send the requirements as a message or as a `.md` / `.txt` file, or take the example from `/example`. Several messages, for example a file, a
   comment and the address of the site, are joined into one document until the run starts. The bot does not open the site; its address goes into
   the test cases and autotests.
2. Choose how to run them: everything, only up to the test cases, only the review, or step by step. The autotests and their review take most of
   the time of a full run, so the short runs leave them out.
3. One message shows the state of every step and always stays at the end of the chat. The file of a step arrives as soon as the step is done; the
   text under it says what it is and gives its numbers, counted by the program.
4. In the step-by-step mode the bot waits after each step: go on, run the rest without stops, repeat the step or cancel.
5. With `TELEGRAM_PUBLISH=on` the bot asks after the tasks whether to create them in Jira, and after the test cases whether to create them in Qase.
   The next step starts after the decision. Without one for an hour the run goes on and creates nothing.
   One more start button publishes without asking. The tasks go to Jira right after their step and the cases to Qase
   after theirs, and each time the bot sends one picture of the created list. In the step-by-step mode the question after these two steps has a
   button for it. The pictures of the single items are taken in the background and come at the end of the run as `evidence.zip`.
   What was neither created nor declined during the run can be created with a button at its end, also after a failure before the first item. A write
   that broke off half-way is not repeated, because that could make duplicates: the closing message gives the number of confirmed items and asks to check
   the project. It always says what was created in Jira and Qase, or that nothing was. A cancel during this publishing leaves out the targets that have
   not started. While new requirements are being collected, the button waits until they are cancelled; the start of another run closes it.
6. When the site of the requirements is in `TELEGRAM_TEST_HOSTS`, the finished run ends with its tests in a browser: the chat gets the counts, the
   failed tests with up to three pictures and `test-run.md`. Needs Docker and Chrome.
   When the tests sign in, the bot first asks the person for the user name and the password. It deletes the message, keeps the values in memory until
   the tests end and does not use `R2T_SETTING_<NAME>`. After 10 minutes, or with the button, the tests start without them.
   Values that arrive within an hour after the question has closed are deleted too and never become requirements.
7. When a step fails, a button repeats it. After a blocker the bot sends `review.md` and lists the blockers and open questions. They can be answered
   in the chat (see below) or in corrected requirements; another button closes the run.

### Answering the review

After the review the bot shows its open questions and waits three minutes. A person can go on, press the answer button, or simply write a message or send a `.md` / `.txt` file;
when nobody does anything, the bot says that it goes on without answers. The message may answer some of the questions or correct a requirement.

The answers do not change the original text. They are added after it as a section of clarifications together with the questions they name (`Q-1`, `F-1`, "question 1", or a number with a mark or a yes / no at the start of a line, such as "1. yes"), the bot sends the
new document back, and a new run starts from the review with the same choice of steps. The answers pass the same masking, injection scan and intake
check as the requirements; when they are refused, the bot says so and offers to write them again or to go on without them: then the original requirements run once more from the review. The questions are asked once, only a blocker stops the run again.
A blocker is answered the same way but never skipped: without an answer the run stays stopped.
An answer may be a new requirement with gaps of its own ("the cart is kept for 7 days"), so the second review can stop on it; it is answered in the
same way. The page in Confluence is not changed.

| Command | What it does |
|---|---|
| `/start` | greets, says what the bot is for and what it returns |
| `/help` | explains how to use it |
| `/about` | opens the pages about the project: idea, run, agents, gates, security, integrations, browser tests, evals, technology |
| `/example` | sends sample requirements that can be run at once |
| `/status` | shows the state of the run |
| `/language` | asks for the language again; the files of a run that is under way keep the old one |
| `/cancel` | ends the run; a model call that is under way finishes first. Without a run it drops the collected requirements or stops waiting for answers |

The same actions are on a keyboard under the input field; the icon next to the field folds it. A guest has two keys there, the project and the language.
The buttons that start or steer a run stay under their message, because they belong to one document.

The bot serves one run at a time. While it runs, new requirements are refused, not queued. A run that waits an hour for a button is cancelled.
Documents that have not started yet are kept in memory only and are gone after a restart. The language of a chat is kept in `bot-languages.json` in
the folder of the runs.

The agents write in the chosen language; quotes from the requirements and texts of the product stay as they are. The fixed English headings, which the
gates and connectors read, are translated only in the copy that goes to a Russian chat; the files in the run folder keep them. `qa-agent-pipeline run
--language ru` does the same for the command line.

## Guests

A person who is not on the allow-list chooses a language, gets a greeting with the number of the chat to pass to the owner, and can read the pages
about the project or download them as one file. The pages are `about/<language>/*.md` in the package; the first line of a file is its title.

A guest cannot start a run, take the example or press the button of somebody else: the check stands before everything else in `Bot.handle`. What a guest
sends is not stored, not downloaded and not shown to the model; requirements get a short answer that no run was started. Only the language of a guest
is remembered, in memory until a restart. A guest gets at most 15 answers in a minute and all guests together 90; the rest is
dropped without an answer. Groups get no answer at all. With `TELEGRAM_OWNER` the greeting is followed by a button that opens a chat with the owner;
the bot itself passes nothing on, and every guest sees this user name. To let a person in, add the user name or the chat id to
`TELEGRAM_ALLOWED_CHATS` and restart the bot.

A user name works once, like an invitation: at the first message the bot remembers the chat id (`bot-people.json` in the folder of the runs), and from
then on only this chat has the access. Otherwise a stranger could take a name that its owner gave up. Until the first message the name is all there is,
so a chat id is the safer entry. A name removed from the list loses its access at the next start.
When `bot-people.json` is damaged, the bot says so in its console and lets no new user name in until the file is repaired or deleted; chat ids of the
list work as before. After a deletion every listed name can be used once more.

## Safety defaults

- The bot refuses to start with an empty allow-list. Other chats only get the pages about the project.
- Requirements go through the same masking, gates and stops as in `qa-agent-pipeline run`. No button skips a gate or a blocker.
- Only requirements are accepted. An intake check refuses orders, questions, guides and other texts before any agent works, and
  requirements with a line that tries to steer the review.
- With `R2T_ORCHESTRATOR=ai` a model also checks the content of every answer; the chat gets a message when an answer is sent back
  ([the AI orchestrator](architecture.md#the-ai-orchestrator)).
- Injection policy is `strict` for the bot: findings of medium severity and above end the run before any model call. `TELEGRAM_ON_INJECTION`
  sets `stop` or `flag` instead, and a wrong value stops the start; `R2T_ON_INJECTION` is for the command line and does not change the bot.
- A request that lost its connection is sent again after 1 and 3 seconds, so a message or a file may arrive twice.
- Requirements are limited to 200 KB, checked on the reported size and on the downloaded bytes.
- Every text file is masked for personal data and secrets again before it is sent.
- Generated tests are sent as `autotests.zip`. They are executed only when the owner lists the host of the tested site in `TELEGRAM_TEST_HOSTS`
  and the requirements contain its https address; the test code runs in a container without a network ([security](security.md)).
- The bot publishes to Jira and Qase only with `TELEGRAM_PUBLISH=on` and only after a button. The checks are those of `qa-agent-pipeline publish` (no blocker in
  the review, unchanged files), except that the later steps of the run are still under way. If one of them fails, the created items stay;
  `qa-agent-pipeline cleanup` removes them.
- Publishing uses the default connectors, an agent with MCP tools ([connectors](connectors.md)), also when the bot itself runs on a local model.
- A picture of a list cannot be masked. It shows the page as the signed-in person sees it, with names; allow only chats that may see that.
  Pictures need the sign-in of `qa-agent-pipeline evidence --sign-in`.
