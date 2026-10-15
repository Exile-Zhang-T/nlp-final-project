# dev-extract-02

**Family:** `data_extraction`

## Task
Extract the dataset metadata into `fields.txt`, one `key: value` pair per line, covering: name, size, license.

## Acceptance criteria
- Artifacts: `fields.txt`
- Must contain: 'name:', 'size:', 'license:'
- Minimum non-empty lines: 3

## Metadata
```json
{
  "task_id": "dev-extract-02",
  "family": "data_extraction",
  "description": "Extract the dataset metadata into `fields.txt`, one `key: value` pair per line, covering: name, size, license.",
  "artifacts": [
    "fields.txt"
  ],
  "must_contain": [
    "name:",
    "size:",
    "license:"
  ],
  "min_lines": 3,
  "min_bytes": 1,
  "seed_files": [],
  "notes": "Repeated family: attempt 2 of 4"
}
```
