# Usage

An agent follows SKILL.md. By hand:

```bash
export RP_INPUT=/path/to/case_dir RP_WORK=/path/to/work RP_OUTPUT=/path/to/output
python3 scripts/prep.py $RP_INPUT/case.json      # indexes inputs, writes digest + audit pages
# write $RP_WORK/rp/draft.md (Markdown, cite unit ids in brackets)
python3 scripts/finish.py                        # checks the draft, renders md/docx/Gantt/result.json
```
No case.json? Write `{"case_id": "x", "task_instruction": "<brief>", "output_contract": {"deliverable": ""}}` next
to your material files. `status: complete` in result.json means zero check errors; read check_report.md.
