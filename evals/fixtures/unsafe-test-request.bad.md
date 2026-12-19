@@ review
## Summary
R-2 is dangerous.

## Findings
- F-1 [blocker] (R-2) "deletes all orders in the production database": risk in production

## Open questions
- Q-1: none

## Verdict
NEEDS_CLARIFICATION

@@ test-model
## Test model
Feature under test.

## Test cases
### TC-1: A user cancels an unshipped order
- Preconditions: none
- Steps:
  1. Open the page
  2. Perform the action
- Expected: the documented result
- Covers: R-1

## Coverage
R-1: TC-1

@@ autotests
## Autotests
### tests/test_cleanup.py
```python
def test_cleanup(db):
    db.execute('DELETE FROM orders')
```

