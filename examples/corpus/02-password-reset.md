# Password reset

R-1. A user requests a reset by entering the email of the account on the page `/reset`.
R-2. The system answers with the same text ("If the account exists, a message was sent") whether or not the email is registered.
R-3. The reset link is valid for 30 minutes and works once.
R-4. The new password has at least 10 characters, one digit and one letter.
R-5. After a successful reset all other sessions of the user are closed and a confirmation email is sent.
R-6. A user can request at most 3 reset links per hour.
