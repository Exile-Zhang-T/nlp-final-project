# Independent Python testing

Read the acceptance criteria and the registered upstream implementation in the review workspace. Confirm which module the tests import. Derive expected results from the contract before inspecting implementation details.

Use unittest to cover ordinary behavior, boundaries and plausible regressions. For a word-based classifier these might include case, negation, empty input and substrings inside longer words. Use the requested case count when specified and give each case a distinct purpose.

Run the suite against the delivered code in the intended environment. Capture the command, actual test count and failures. A successful discovery command that ran zero tests provides no coverage. If the implementation fails, report the smallest failing input with expected and actual behavior. Keep the upstream snapshot intact and hand off the tests and findings for repair and rerun.
