# dev-extract-03

**Family:** `data_extraction`

## Task
Extract the model metadata into `fields.txt`, one `key: value` pair per line, covering: name, parameters, task.

## Acceptance criteria
- Artifacts: `fields.txt`
- Must contain: 'name:', 'parameters:', 'task:'
- Minimum non-empty lines: 3

## Metadata
```json
{
  "task_id": "dev-extract-03",
  "family": "data_extraction",
  "description": "Extract the model metadata into `fields.txt`, one `key: value` pair per line, covering: name, parameters, task.",
  "artifacts": [
    "fields.txt"
  ],
  "must_contain": [
    "name:",
    "parameters:",
    "task:"
  ],
  "min_lines": 3,
  "min_bytes": 1,
  "seed_files": [],
  "notes": "Repeated family: attempt 3 of 4"
}
```
