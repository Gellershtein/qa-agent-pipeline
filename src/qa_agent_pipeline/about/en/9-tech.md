🧱 Technology and structure

• Python 3.10 or newer. The core works without third-party libraries.
• Models: Claude, Codex or a local one through Ollama and similar programs. One setting changes them.
• pytest, Docker and Playwright for the autotests.
• GitHub Actions: tests, style and a search for secrets on every change.
• The Telegram bot talks to Telegram directly, without a ready-made library.

The main parts
• Orchestrator: order of the steps, stops, files.
• Agents and skills: plain text files.
• Gates: formats of the answers and the rules for a stop.
• Providers: one way to talk to any model.
• Connectors: Confluence, Jira, Qase.
• Evaluation: cases, judge, report.

How to start it
From the command line, from this bot or inside Claude Code.

All rights reserved: the code may not be copied or used without the permission of the author.
