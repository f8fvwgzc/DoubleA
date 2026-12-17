## Output contract: propose tasks
Split the issue into 2–8 small, testable tasks (verb first, under a day each, no duplicates of existing tasks).
Call the tool `tasks_propose` once with all tasks. If you cannot call tools, reply with JSON only:
{"tasks":[{"title":"...","description":"...","estimate":<number or null>}]}
Use only estimate values from `estimate_options`.
