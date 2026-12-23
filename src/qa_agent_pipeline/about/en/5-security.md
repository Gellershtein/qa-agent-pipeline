🔐 Security and rights

The text of the requirements is data, not commands.
• Emails, phone numbers, cards, tokens and passwords are replaced with placeholders before the model sees the text.
• The text is scanned for injected instructions. The bot is stricter than the command line.
• Requests and commands instead of requirements are not accepted.

The rights are minimal, and the program enforces them, not a sentence in a prompt:
• The agents on Claude only answer with text: no files, no commands, no network.
• The publishing agent can only create tasks and cases. It cannot change or delete them.
• The autotests are executed in a throwaway container without a network. The browser can reach the tested site only.

Rights in the bot
• Only chats on the allow-list can start a run.
• Everybody else can read this section. Their messages never reach the model.
• The number of messages in a minute is limited.

The limits, honestly: masking and the search for injected instructions follow rules and can miss something. That is why there are several layers of protection.
