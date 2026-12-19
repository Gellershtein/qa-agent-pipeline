@@ review
## Summary
Clear.

## Findings
- F-1 [minor] (R-2) "Invalid password length": the message is defined

## Open questions
- Q-1: none

## Verdict
READY

@@ test-model
## Test model
Feature under test.

## Test cases
### TC-1: Length 7 is rejected
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-2

### TC-2: Length 8 is accepted
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-1

### TC-3: Length 64 is accepted
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-1

### TC-4: Length 65 is rejected
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-2

## Coverage
R-2: TC-1
R-1: TC-2
R-1: TC-3
R-2: TC-4

@@ tasks
## Tasks
1. Validate the length - R-1

