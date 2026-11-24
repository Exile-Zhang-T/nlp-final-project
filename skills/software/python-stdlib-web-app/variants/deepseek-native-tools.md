Use one native tool call at a time. After the implementation and end-to-end
check pass, register each required source, test and instruction file
immediately. Do not spend later turns copying already verified files.
For files longer than roughly 6,000 characters, write the first chunk with
`write_file` and append subsequent chunks with `append_file` so the tool-call
JSON is not truncated.
