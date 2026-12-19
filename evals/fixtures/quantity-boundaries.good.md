@@ review
## Summary
Clear.

## Findings
- F-1 [minor] (R-2) "Invalid quantity": ok

## Open questions
- Q-1: none

## Verdict
READY

@@ test-model
## Test model
Feature under test.

## Test cases
### TC-1: Quantity 0 is rejected
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-2

### TC-2: Quantity 1 is accepted
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-1

### TC-3: Quantity 50 is accepted
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-1

### TC-4: Quantity 51 is rejected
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
1. Validate quantity - R-1

