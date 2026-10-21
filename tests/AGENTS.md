# Keep the tests lean

Keep the smallest suite that protects important current behavior. Review the
tests affected by each change against these rules:

- Before adding a case, name the concrete failure it catches and explain why
  an existing test would miss it. A new function or file alone is not a reason.
- Prefer a useful assertion in an existing scenario. Combine checks that
  belong to the same conversation or failure; keep unrelated scenarios separate.
- Remove duplicate scenarios and tests that only repeat a configurable default,
  check incidental wording, or re-test Python or a library's own behavior.
- Keep distinct checks for permissions, spending, stopping, and likely failures.
  Remove one only when another test protects the same behavior or the behavior
  has deliberately been removed from the product.
- Add variants only when they exercise a different rule or a plausible bug that
  existing examples would miss. Count each parameterized example as a test case.
- Use focused checks during work when useful. Before handing off code or test
  changes, run the full free suite. Paid live checks still follow the root
  AGENTS.md approval rules.
- Briefly report the case count before and after, why new cases are needed, and
  any protection lost through deletion. Do not lower the count by skipping tests,
  hiding examples in loops, or combining unrelated cases.

There is no fixed quota. Growth must buy useful protection. This file instructs
the coding agent to review tests; it does not run or delete anything itself.
