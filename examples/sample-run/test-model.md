## Test model
Feature: login. Partitions: valid, invalid, locked.

## Test cases
### TC-1: Valid credentials open the dashboard
- Preconditions: user exists and is active
- Steps:
  1. Open the login page
  2. Enter valid email and password
  3. Press Sign in
- Expected: the dashboard opens
- Postconditions: sign the user out
- Covers: R-3

### TC-2: Wrong password shows an error
- Preconditions: user exists
- Steps:
  1. Open the login page
  2. Enter a wrong password
  3. Press Sign in
- Expected: an error message is shown and the user stays on the login page
- Postconditions: none
- Covers: R-1

## Coverage
R-1: TC-2
R-3: TC-1

