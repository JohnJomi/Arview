# Labelling papers for the classifier

A tool suggests which research area (subdomain) a submitted paper belongs to. While it is new, an editor
reviews every suggestion and corrects it where needed. To teach it, we need management papers that experts
have already classified.

## What to send
A spreadsheet saved as **CSV (UTF-8)**, one row per paper. See `template.csv`.

| Column | Required | What to put |
|---|---|---|
| `title` | yes | The paper's title |
| `abstract` | yes | The abstract, as published |
| `subdomains` | yes | One or more of the areas below. Separate several with `;` |
| `year` | no | Publication year (lets us test on newer papers) |
| `labeller` | no | Who labelled it |
| `subdomains2` | no | A **second expert's** labels, for about 50 papers (see below) |
| `labeller2` | no | Who the second expert is |
| `notes` | no | Anything unusual |

## The areas
Organizational Behavior · Human Resource Management · Strategy · Entrepreneurship · International Business

Use these names exactly (capital letters do not matter). If this list does not fit, tell us **before**
labelling: changing it afterwards means labelling again.

## How many
- Minimum to try: 30 per area, about 150 papers.
- A good first model: 50 to 100 per area, 250 to 500 papers.
- More is better. Papers that cover two areas should list both.

## Second expert
Have a second person independently label about 50 of the same papers (their labels go in `subdomains2`).
It shows how much experts agree with each other, which is the best accuracy any model can reach.

## Check the file
`cd backend && .venv/bin/python -m training.check_labels yourfile.csv` lists problems, counts per area and
expert agreement. Delete the three example rows in the template first.

Papers stay on our own servers and are never sent to an outside AI service.
