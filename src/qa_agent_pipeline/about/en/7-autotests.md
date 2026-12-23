🧪 Autotests in a browser

The agent writes tests for pytest, one file per test case. When the address of the site is on the list of allowed sites, the tests are executed in a real browser at the end of the run.

How it works
• The code of the tests runs in a Docker container without a network and without access to the files of the computer.
• It can only pass simple requests to the outside: open a page, click, type a text, read a label.
• A separate clean Chrome carries them out, and it knows the address of the tested site only.

So code written by a model checks a live site but reaches neither the network nor the files.

What comes back
How many tests passed and failed, what exactly failed and a picture of the page. When the requirements lack some data, the test is skipped honestly instead of guessing.

A failed test is not a defect yet. A person looks at the test and the picture first: the test may be wrong too.
