# Inspector validation report
Task: msg_73cfa092-821f-4734-9c89-cf231ee38c98_1
Checked at: 2026-12-14T00:45:11Z by inspector (independent re-execution in fresh SQLite 3.33.0)

| Check | Result | Detail |
|---|---|---|
| worksheet.sql exists and is non-empty | PASS | 507 bytes |
| index.html exists and is non-empty | PASS | 5939 bytes |
| dataset matches the six task rows in the brief | PASS | [('search', 'agent', 75), ('resume', 'agent', 60), ('setup', 'agent', 120), ('practice', 'human', 55), ('rehearsal', 'human', 35), ('review', 'human', 15)] |
| three reference queries present | PASS | 3 |
| reference answers = 360 / 255 / 105 (acceptance criteria) | PASS | [360, 255, 105] |
| challenge 1: +notes(10) -> total 370 | PASS |  |
| challenge 2: setup=90 -> agent 225, total 330 | PASS | [330, 225, 105] |
| challenge 3a: 'Human' typo -> total 380, human 105 | PASS | [380, 255, 105] |
| challenge 3b: fixed -> human 125, parts sum to total | PASS | [380, 255, 125] |
| HTML parses; title + 3 exercise sections | PASS | sections=3 |
| all links are local and resolve | PASS | ['worksheet.sql'] |
| page states human practice is retained | PASS |  |
| no personal data, emails, phone numbers or external URLs | PASS | [] |

**Verdict: VERIFIED** (13/13 checks passed)
