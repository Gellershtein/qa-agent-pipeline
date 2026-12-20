# Sign-in form

Web page `/login` of the shop account.

R-1. The page has the fields "Email" and "Password" and the button "Sign in".
R-2. The email must be a valid address; an invalid one shows the message "Enter a valid email" under the field and no request is sent.
R-3. A correct email and password open the account page `/account`.
R-4. A wrong password shows the message "Wrong email or password"; the message is the same for an unknown email.
R-5. After 5 wrong attempts in a row the form is locked for 15 minutes and shows "Too many attempts, try again later".
R-6. The password field masks the input; the link "Show password" toggles the masking.
R-7. The link "Forgot password?" opens the page `/reset`.
