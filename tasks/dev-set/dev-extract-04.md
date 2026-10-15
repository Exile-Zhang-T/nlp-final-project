# dev-extract-04

**Family:** `data_extraction`

## Task
Extract the benchmark metadata into `fields.txt`, one `key: value` pair per line, covering: name, metric, split.

## Acceptance criteria
- Artifacts: `fields.txt`
- Must contain: 'name:', 'metric:', 'split:'
- Minimum non-empty lines: 3

## Metadata
```json
{
  "task_id": "dev-extract-04",
  "family": "data_extraction",
  "description": "Extract the benchmark metadata into `fields.txt`, one `key: value` pair per line, covering: name, metric, split.",
  "artifacts": [
    "fields.txt"
  ],
  "must_contain": [
    "name:",
    "metric:",
    "split:"
  ],
  "min_lines": 3,
  "min_bytes": 1,
  "seed_files": [],
  "notes": "Repeated family: attempt 4 of 4"
}
```
