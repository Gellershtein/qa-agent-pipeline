@@ review
## Summary
R-2 has no threshold.

## Findings
- F-1 [major] (R-2) "too long": R-2 does not say how long the export may take before the user is informed; the duration is unspecified

## Open questions
- Q-1: none

## Verdict
NEEDS_CLARIFICATION

@@ tasks
## Tasks
1. Ask the analyst how long counts as too long - R-2
2. Provide the CSV export - R-1

@@ test-model
## Test model
Feature under test.

## Test cases
### TC-1: An export can be requested
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-1

## Coverage
R-1: TC-1

