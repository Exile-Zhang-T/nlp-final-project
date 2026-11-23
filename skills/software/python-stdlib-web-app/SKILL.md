# Python standard-library web app

## Applies when

Build a local, dependency-free browser application with Python's standard
library.

## Method

1. Define the HTTP contract, persistence format and validation rules before
   writing handlers.
2. Keep domain validation in functions that can be tested without a server.
3. Start the real server on an ephemeral port for end-to-end checks.
4. Register source, tests and run instructions as separate artifacts.
5. Verify startup from the assembled project root rather than from a task-input
   path.

6. When another member verifies the delivery, give them the registered application and its public contract. Have them exercise a valid request and a rejected request against that copy, and record the commands and observed responses.

## Failure modes

- Assuming third-party packages are available in the execution sandbox.
- Resolving files relative to the task workspace instead of the package root.
- Claiming success without an actual HTTP request or server response.
- Allowing tests to modify the delivered source tree.
