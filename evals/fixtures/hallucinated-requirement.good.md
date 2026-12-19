@@ review
## Summary
R-3 points to a requirement that is not there.

## Findings
- F-1 [major] (R-3) "described in R-7": R-7 is not defined in the requirements; the discount rule is missing

## Open questions
- Q-1: none

## Verdict
NEEDS_CLARIFICATION

@@ tasks
## Tasks
1. Ask for the missing discount rule - R-3

@@ test-model
## Test model
Feature under test.

## Test cases
### TC-1: Total is shown
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-1

### TC-2: One code can be applied
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-2

## Coverage
R-1: TC-1
R-2: TC-2

