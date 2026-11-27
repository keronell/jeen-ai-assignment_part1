# Jeen AI Solution: Document Indexing & Retrieval (Part 1)

A Python module that indexes PDF and DOCX files for semantic search. It extracts clean text, splits it
into chunks with one of three strategies, embeds each chunk with Google's `gemini-embedding-001`, and
stores the chunks in PostgreSQL with `pgvector`. A second command finds the passages closest in meaning
to a natural-language query.

```bash
python index_documents.py --file ./docs/support-guide.pdf --strategy paragraph
python search.py --query "I forgot my credentials"
```

## Contents

- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Environment variables](#environment-variables)
- [Usage](#usage)
- [Example run](#example-run)
- [Chunking strategies](#chunking-strategies)
- [Database schema](#database-schema)
- [Re-indexing and versions](#re-indexing-and-versions)
- [Error handling and exit codes](#error-handling-and-exit-codes)
- [Retrieval quality](#retrieval-quality)
- [Design decisions](#design-decisions)
- [Tests](#tests)
- [Project structure](#project-structure)

## How it works

![Indexing: a PDF or DOCX is split into passages, each embedded by Gemini and stored in PostgreSQL with pgvector. Search: the query is embedded and compared with the stored passages by cosine similarity, returning ranked results.](assets/architecture.png)

Step by step:

```
index_documents.py
  file ─▶ validate ─▶ extract text ─▶ clean ─▶ chunk ─▶ cap at 1,500 chars
        ─▶ connect to PostgreSQL + version check ─▶ embed (Gemini, RETRIEVAL_DOCUMENT)
        ─▶ write all chunks in one transaction

search.py
  query ─▶ connect + check there is something to search ─▶ embed (Gemini, RETRIEVAL_QUERY)
        ─▶ ORDER BY embedding <=> query (cosine distance) ─▶ ranked passages
```

The scripts connect to PostgreSQL before calling Gemini. A failed initial connection uses no
embedding quota. Indexing also skips the call when the requested strategy is already current.
A database write or search can still fail after the embedding request.

## Requirements

- **Python 3.11+**. 3.11 is the minimum required by `google-genai`. The full test suite passes on 3.12, 3.13, 3.14, and 3.15.
- **Docker** with Docker Compose, to run PostgreSQL with pgvector. Any other PostgreSQL server
  with the `vector` extension available also works; see [`POSTGRES_URL`](#environment-variables).
- A **Gemini API key** from [Google AI Studio](https://aistudio.google.com/apikey)

## Installation

**macOS / Linux**

```bash
git clone https://github.com/keronell/jeen-ai-assignment.git
cd jeen-ai-assignment
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp .env.example .env
# Edit .env: set GEMINI_API_KEY, and choose a POSTGRES_PASSWORD (use it in POSTGRES_URL too).
docker compose up -d --wait
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/keronell/jeen-ai-assignment.git
cd jeen-ai-assignment
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env: set GEMINI_API_KEY, and choose a POSTGRES_PASSWORD (use it in POSTGRES_URL too).
docker compose up -d --wait
```

`docker compose up -d --wait` starts PostgreSQL 17 with pgvector on `127.0.0.1:5432` and waits until
it is healthy. Data is kept in a named Docker volume, so it survives restarts. Stop the database with
`docker compose stop`. Delete it and its data with `docker compose down -v`.

The scripts create the `vector` extension and the `document_chunks` table themselves on first
connection, so no manual SQL step is needed. `sql/init.sql` contains the same schema for reference.

## Environment variables

All configuration comes from `.env` in the project root (see `.env.example`). Real environment
variables take precedence over `.env`. Secrets are never printed: error messages describe the
problem without echoing the key or the connection string, and the key, the connection string and
its password are removed from every error message, including text quoted from Gemini or PostgreSQL.
A value shorter than 4 characters, such as a 3-character password, is removed wherever no letter or
digit touches it, so it does not blank out parts of ordinary words; inside a longer word it stays.

| Variable | Used by | Description |
|---|---|---|
| `GEMINI_API_KEY` | Python scripts | Gemini API key for `gemini-embedding-001` |
| `POSTGRES_URL` | Python scripts | PostgreSQL connection string, e.g. `postgresql://jeen:<password>@127.0.0.1:5432/jeen_rag` |
| `POSTGRES_USER` | Docker Compose | Database user created on first start |
| `POSTGRES_PASSWORD` | Docker Compose | Password for that user |
| `POSTGRES_DB` | Docker Compose | Database created on first start |
| `POSTGRES_PORT` | Docker Compose | Host port, default `5432` (change it if 5432 is in use, and update `POSTGRES_URL`) |

`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, and `POSTGRES_PORT` configure the bundled
Compose database. The Python scripts use `POSTGRES_URL` to connect. To use your own PostgreSQL
server, set that URL and make the `vector` extension available on the server.

## Usage

### Index a document

```
python index_documents.py --file FILE --strategy {fixed,sentence,paragraph} [--source-root DIR]
```

| Option | Description |
|---|---|
| `--file` | Path to a `.pdf` or `.docx` file (case-insensitive extension) |
| `--strategy` | `fixed`, `sentence`, or `paragraph`; see [Chunking strategies](#chunking-strategies) |
| `--source-root` | Folder used to derive the document's stable ID. Default: the repository root. Use one source root per database; see [Re-indexing and versions](#re-indexing-and-versions). |

### Search

```
python search.py --query TEXT [--top-k N] [--min-score S] [--strategy NAME] [--filename NAME]
```

| Option | Description |
|---|---|
| `--query` | Natural-language query (must not be blank) |
| `--top-k` | Number of passages to return, a positive integer. Default `3`. |
| `--min-score` | Optional. Only return passages with cosine similarity ≥ `S`, a number from `-1` to `1`. Without it, the nearest passages are always returned. |
| `--strategy` | Optional. Only search chunks made with this strategy. |
| `--filename` | Optional. Only search chunks from this file name, e.g. `billing-faq.docx`. |

When a document is indexed with several strategies, the same passage exists more than once. Search
skips a result whose words mostly (≥ 60%) repeat a higher-ranked result from the same document made
with a different strategy, so each passage is shown once, from the best-scoring strategy. Results
from the same strategy are skipped only when their text is identical, so similar passages with
different answers, such as two rows of a refund table, are both shown. If skipped duplicates leave fewer than
`--top-k` results, search looks further down the ranking, so fewer are shown only when fewer
distinct passages match. Use `--strategy` to compare strategies.

Each result shows its rank, cosine similarity, file name, page (for PDFs), strategy, chunk
position, row ID, and passage text. A similarity of 1 means the query and passage embeddings
point in the same direction.

### Sample documents

`docs/` contains three small documents for trying the system:

- `support-guide.pdf`: password recovery, invoices, and cancellation
- `billing-faq.docx`: payment methods, refunds (including a refund table), failed payments, and VAT
  invoices
- `product-handbook.pdf`: a 3-page handbook on workspaces, roles, storage and backups, integrations,
  security, and troubleshooting. It has a running header and page numbers, a picture with a
  caption, bulleted lists, and a paragraph that continues across a page break, so it exercises the
  PDF cleaning rules below.

They are generated by `python scripts/make_sample_docs.py`, which requires `requirements-dev.txt`. The
script skips existing files unless `--force` is given, because regenerated files have new bytes
and would be indexed as new versions.

## Example run

Real output from a fresh clone and an empty database, running the commands below in order. It was
recorded against a separate database, `jeen_rag_example`; with the default `.env` the same commands
use `jeen_rag`.

**1. Search before anything is indexed:**

```text
$ python search.py --query "I forgot my credentials"
No documents are indexed yet. Run index_documents.py first, e.g.:
  python index_documents.py --file ./docs/support-guide.pdf --strategy paragraph
```

**2. Index the PDF with the paragraph strategy:**

```text
$ python index_documents.py --file ./docs/support-guide.pdf --strategy paragraph
Embedding 3 chunk(s) from support-guide.pdf using 'paragraph' strategy...
Indexed support-guide.pdf (docs/support-guide.pdf): 3 chunk(s) committed, strategy 'paragraph'.
```

**3. Search by meaning.** "Credentials" appears nowhere in the documents, yet the password-recovery
passage ranks first:

```text
$ python search.py --query "I forgot my credentials"
Top 3 result(s) for "I forgot my credentials":

#1  similarity 0.6891  |  support-guide.pdf, page 1  |  strategy=paragraph  chunk=0  id=1
    Acme Cloud Customer Support Guide Signing In and Password Recovery If you cannot sign in because
    you no longer remember your password, open the sign-in page and select the Forgot password link
    below the login form. Enter the email address registered to your account and we will send a
    reset link that stays valid for thirty minutes. Follow the link, choose a new password of at
    least twelve characters, and sign in again. If the reset email does not arrive within five
    minutes, check your spam folder before contacting support.

#2  similarity 0.5885  |  support-guide.pdf, page 1  |  strategy=paragraph  chunk=1  id=2
    Invoices and Billing History Every invoice we issue is stored in the Billing section of your
    account dashboard. Open Settings, choose Billing, and select Invoice history to see a list of
    all past statements ordered by month. Each statement can be downloaded as a PDF for your
    accounting team. Invoices are generated on the first business day of each month and are also
    emailed to the billing contact on file.

#3  similarity 0.5492  |  support-guide.pdf, page 1  |  strategy=paragraph  chunk=2  id=3
    Cancelling Your Subscription You can end your plan at any time without calling us. Go to
    Settings, select Subscription, and click Cancel plan. Your workspace remains fully available
    until the end of the current billing period, after which it switches to read-only mode. We keep
    your data for ninety days after cancellation, so you can export it or reactivate the plan
    without losing anything.
```

**4. Index more documents and strategies:**

```text
$ python index_documents.py --file ./docs/billing-faq.docx --strategy sentence
Embedding 4 chunk(s) from billing-faq.docx using 'sentence' strategy...
Indexed billing-faq.docx (docs/billing-faq.docx): 4 chunk(s) committed, strategy 'sentence'.

$ python index_documents.py --file ./docs/support-guide.pdf --strategy fixed
Embedding 3 chunk(s) from support-guide.pdf using 'fixed' strategy...
Indexed support-guide.pdf (docs/support-guide.pdf): 3 chunk(s) committed, strategy 'fixed'.
```

**5. Search only the sentence-strategy chunks:**

```text
$ python search.py --query "my card was declined, what now?" --strategy sentence --top-k 2
Top 2 result(s) for "my card was declined, what now?":

#1  similarity 0.6380  |  billing-faq.docx  |  strategy=sentence  chunk=2  id=6
    When a card payment fails we retry it automatically three times over the following week, and
    each retry is announced by email to the billing contact so that someone on your team has the
    chance to update the card details, confirm that the bank has not blocked the charge, or switch
    to a bank transfer before the final attempt, because after the third failed attempt the
    workspace is moved to read-only mode until the outstanding balance is paid in full and the
    account is reactivated by our billing team, which usually happens within one business day of the
    payment arriving. Can I get invoices with my company's VAT number? Yes.

#2  similarity 0.6036  |  billing-faq.docx  |  strategy=sentence  chunk=1  id=5
    Plan: Annual | Cancel within: 14 days of purchase | Refund: The whole annual charge Plan: Annual
    | Cancel within: After 14 days | Refund: None; the plan stays active until the term ends What
    happens when a payment fails?
```

Result #2 comes from the FAQ's refund table. Each row is labelled with its column headers; table
rows have no sentence punctuation, so the sentence strategy groups them with the next heading.

**6. Empty results:** filters that match nothing, and an off-topic query with a similarity threshold:

```text
$ python search.py --query "login issue" --filename does-not-exist.pdf
No indexed chunks match the given filters. Check --strategy / --filename.

$ python search.py --query "What is the capital of France?" --min-score 0.6
No relevant passages found for this query (min score 0.6).
```

**7. Index the same file again.** It is skipped without calling Gemini:

```text
$ python index_documents.py --file ./docs/support-guide.pdf --strategy paragraph
Already indexed: support-guide.pdf (docs/support-guide.pdf) with strategy 'paragraph'. Nothing to do.
```

**8. The rows in the database** (`-U` and `-d` are `POSTGRES_USER` and `POSTGRES_DB` from `.env`):

```text
$ docker compose exec db psql -U jeen -d jeen_rag -c "SELECT id, filename, split_strategy AS strategy, chunk_index AS idx, page_number AS page, left(chunk_text, 48) AS chunk_text, vector_dims(embedding) AS dims, to_char(created_at, 'YYYY-MM-DD HH24:MI') AS created_at FROM document_chunks ORDER BY id;"
 id |     filename      | strategy  | idx | page |                    chunk_text                    | dims |    created_at    
----+-------------------+-----------+-----+------+--------------------------------------------------+------+------------------
  1 | support-guide.pdf | paragraph |   0 |    1 | Acme Cloud Customer Support Guide Signing In and |  768 | 2026-11-26 18:14
  2 | support-guide.pdf | paragraph |   1 |    1 | Invoices and Billing History Every invoice we is |  768 | 2026-11-26 18:14
  3 | support-guide.pdf | paragraph |   2 |    1 | Cancelling Your Subscription You can end your pl |  768 | 2026-11-26 18:14
  4 | billing-faq.docx  | sentence  |   0 |      | Acme Cloud Billing FAQ Which payment methods do  |  768 | 2026-11-26 18:14
  5 | billing-faq.docx  | sentence  |   1 |      | Plan: Annual | Cancel within: 14 days of purchas |  768 | 2026-11-26 18:14
  6 | billing-faq.docx  | sentence  |   2 |      | When a card payment fails we retry it automatica |  768 | 2026-11-26 18:14
  7 | billing-faq.docx  | sentence  |   3 |      | Add your company name, address and VAT number un |  768 | 2026-11-26 18:14
  8 | support-guide.pdf | fixed     |   0 |    1 | Acme Cloud Customer Support Guide Signing In and |  768 | 2026-11-26 18:14
  9 | support-guide.pdf | fixed     |   1 |    1 | in the Billing section of your account dashboard |  768 | 2026-11-26 18:14
 10 | support-guide.pdf | fixed     |   2 |    1 | to read-only mode. We keep your data for ninety  |  768 | 2026-11-26 18:14
(10 rows)
```

**9. A longer, messier PDF.** `product-handbook.pdf` has three pages with a running header and page
numbers, a picture, bulleted lists, and a paragraph that continues from page 1 onto page 2:

```text
$ python index_documents.py --file ./docs/product-handbook.pdf --strategy paragraph
Embedding 26 chunk(s) from product-handbook.pdf using 'paragraph' strategy...
Indexed product-handbook.pdf (docs/product-handbook.pdf): 26 chunk(s) committed, strategy 'paragraph'.

$ python index_documents.py --file ./docs/billing-faq.docx --strategy paragraph
Embedding 7 chunk(s) from billing-faq.docx using 'paragraph' strategy...
Indexed billing-faq.docx (docs/billing-faq.docx): 7 chunk(s) committed, strategy 'paragraph'.
```

The paragraph that crosses the page break comes back whole, reported on the page where it starts,
with no header or page number inside it:

```text
$ python search.py --query "someone deleted lots of projects, can you roll back the whole workspace?" --top-k 1
Top 1 result(s) for "someone deleted lots of projects, can you roll back the whole workspace?":

#1  similarity 0.7824  |  product-handbook.pdf, page 1  |  strategy=paragraph  chunk=9  id=20
    Every time a file is saved, the previous copy is kept as a version, so an accidental change can
    be undone from the file's History panel by choosing an earlier version and selecting Restore.
    Versions are kept for thirty days on the Starter plan and for one year on the Business plan, and
    they do not count towards the storage allowance. In addition to versions, the whole workspace is
    backed up every night to a separate region, and backups are retained for thirty-five days. A
    backup can only be restored by our support team, because restoring replaces the current state of
    every project in the workspace, so owners should first try restoring individual file versions,
    which is faster and affects nothing else. When a full restore is genuinely needed, for example
    after a member deleted a large number of projects, the owner opens a support request, names the
    date and time to return to, and confirms in writing that changes made after that moment will be
    lost. The restore normally completes within four hours, and every member receives an email once
    the workspace is available again.
```

A section's heading stays with its first paragraph. The paragraph before Notifications ends in a
full-width line, so paragraph breaks are found from the gaps between lines, not from line length:

```text
$ python search.py --query "I get too many emails from the app" --top-k 1
Top 1 result(s) for "I get too many emails from the app":

#1  similarity 0.6571  |  product-handbook.pdf, page 2  |  strategy=paragraph  chunk=12  id=23
    Notifications Members choose which events they hear about from the Notifications page in their
    profile. By default they receive an email when they are added to a project, when someone
    mentions them in a comment, and when a file they own is restored to an older version. A daily
    digest can replace individual emails for members who prefer fewer messages, and owners always
    receive billing and storage warnings, whatever their personal settings say.
```

A DOCX table row labelled with its column headers is found on its own:

```text
$ python search.py --query "what refund do I get if I cancel a monthly plan?" --strategy paragraph --top-k 2
Top 2 result(s) for "what refund do I get if I cancel a monthly plan?":

#1  similarity 0.7916  |  billing-faq.docx  |  strategy=paragraph  chunk=2  id=39
    Plan: Monthly | Cancel within: 48 hours of a renewal | Refund: That month's charge in full

#2  similarity 0.7797  |  billing-faq.docx  |  strategy=paragraph  chunk=1  id=38
    How do refunds work? If you cancel within fourteen days of a new annual subscription, you
    receive a full refund. After that period, unused months are not refunded, but your plan stays
    active until the end of the term. Refunds are returned to the original payment method within
    five to ten business days.
```

Live runs of the assignment's required error cases, with their exit codes, are in
[`examples/error-handling.txt`](examples/error-handling.txt).

## Chunking strategies

All strategies keep source order. After chunking, any passage longer than **1,500 characters** is
split further, preferring a whitespace boundary. The `sentence` strategy already keeps its chunks
within the cap at sentence or clause boundaries, so this step never cuts its sentences. Text with no whitespace, such as a long URL, is cut
at exactly 1,500 characters. The cap keeps passages short for retrieval. Exact token usage depends
on the text; the model's input limit is 2,048 tokens.

| Strategy | Rule | Good for |
|---|---|---|
| `fixed` | Windows of **120 words** with **20 words of overlap** (step 100), counted across the whole document. The final partial window is kept, and no extra window is created when the previous one already reached the end. | Uniform chunk sizes; text without clear structure |
| `sentence` | Whole sentences grouped up to **120 words**. Punctuation stays with its sentence. Known abbreviations (`e.g.`, `Dr.`, `etc.`, …) and initials (`U.S.`, `J.`) do not end a sentence. A final sentence without punctuation is kept. A single sentence longer than 120 words becomes its own chunk. Groups also stay within 1,500 characters. A sentence longer than 1,500 characters is split at its last clause break (`,` `;` `:` or a dash) that fits, or at whitespace if it has none. | Answers that span a few sentences, without cutting mid-sentence |
| `paragraph` | One chunk per paragraph. Headings and paragraphs under **8 words** are attached to the next paragraph, so a heading always stays with its section. | Structured documents such as FAQs and guides |

**PDF paragraphs.** `pypdf` returns one line per visual line, usually without blank lines between
paragraphs, so paragraphs are rebuilt with these rules:
- The page layout decides first. Each line's position is read from the PDF, and the page's line
  spacing is the smallest gap between lines that repeats. A gap more than 1.4× that spacing ends a
  paragraph, and an ordinary line gap never does, even after a full stop. A line in a larger font
  than the next (a heading) stays with the text below it.
- Text rules decide wherever the layout can't: no position data, a gap that jumps up the page (a
  new column), or a page with no paragraph spacing at all (paragraphs marked only by indentation).
  There, lines are joined unless a line ends with terminal punctuation, is noticeably shorter than
  the page's longest line, and the next line starts a sentence: a capital letter, a digit, or a
  letter from a script without letter case, such as Hebrew.
- Words hyphenated across a line break are rejoined.
- Running headers, footers, and page numbers are removed first. Only the top and bottom two lines
  of each page are checked: a line that is just a page number (`3`, `Page 3 of 10`, `- 3 -`) is
  dropped, and in documents of 3+ pages so is a line that repeats at a page edge on at least 60% of
  pages, ignoring digits (so `Page 3` matches `Page 4`).
- A paragraph that continues onto the next page is joined across the page break. The offset where
  each page starts is kept, so a chunk that begins partway through it, such as a `fixed` window,
  reports the page its own first words are on.

**DOCX** paragraphs and tables are read in document order. Each table row becomes one paragraph,
with its cells joined by ` | `. When the first row is a header row, each other row labels its cells
with it (`Plan: Annual | Refund: None`), so a row retrieved on its own still says what its values
mean. A first row counts as a header when Word marks it as a repeating header, or when all its
cells are short labels (up to 4 words, no sentence punctuation) and the table has 3+ columns or
the row is bold. A plain two-column key/value table keeps its first row as data. Merged cells are
read once and nested tables are included. Section
headers and footers are skipped, like PDF page furniture. Headings are detected from the `Title`
and `Heading` paragraph styles.

**Cleaning** applies Unicode NFKC normalization, which turns ligatures like `ﬁ` into `fi`.
It removes NUL because PostgreSQL text columns reject it. It also filters other control
characters and collapses whitespace to keep passages readable.

**Sentence boundaries** work for Hebrew and other scripts without letter case: after `.`, `!` or
`?`, any letter that is not lowercase starts a new sentence.

**Known limitations:** the sentence splitter never ends a sentence directly after an initialism, so
"…made in the U.S. Next we…" stays one sentence. This is the trade-off for not splitting
"U.S. dollars". For the same reason, a sentence that starts with a lowercase Latin letter is not
split from the one before it ("approx. ten" stays together).

## Database schema

One row per chunk, in the `document_chunks` table:

| Column | Type | Description |
|---|---|---|
| `id` | `bigint` identity, primary key | Row identifier shown in search results |
| `chunk_text` | `text` | The passage |
| `embedding` | `vector(768)` | Gemini embedding |
| `filename` | `text` | Source file name, for display and `--filename` |
| `split_strategy` | `text` | `fixed`, `sentence`, or `paragraph` |
| `created_at` | `timestamptz`, default `now()` | When the chunk was indexed |
| `source_id` | `text` | Stable document identity; see below |
| `content_hash` | `text` | SHA-256 of the file bytes |
| `chunk_index` | `integer` | Zero-based position within the document |
| `page_number` | `integer`, nullable | PDF page where the chunk starts; empty for DOCX |
| `chunker_version` | `integer`, default `1` | Version of the extraction and chunking code that made the chunk; see below |

All columns except `page_number` are `NOT NULL`. There is a unique constraint on
`(source_id, split_strategy, chunk_index)` and an index on `source_id`.

## Re-indexing and versions

A document is identified by its **`source_id`**: its path relative to the source root, written with
forward slashes, such as `docs/support-guide.pdf`. The default root is the repository root, taken
from the location of `index_documents.py`, so the same file gets the same ID from any working
directory. A file outside the root uses its absolute path. Two files with the same name in
different folders, such as `customer-a/guide.pdf` and `customer-b/guide.pdf`, are separate
documents.

Each source has exactly one current version, identified by its content hash:

| Situation | What happens |
|---|---|
| Same file and strategy, indexed by the current chunker | Skipped: "Already indexed". No Gemini calls. |
| Same file, new strategy | The new strategy's chunks are added; strategies coexist for comparison. |
| Same file and strategy, made by an older chunker | That strategy is re-indexed: its old rows are replaced by chunks from the current code. |
| File changed (new hash) | All rows of the old version, **for every strategy**, are deleted and the new chunks inserted in the same transaction. Search never returns passages from an old version. Re-index other strategies if needed. |

Every document is written in a **single transaction**. If any step fails, nothing changes and the
previous version stays searchable. The transaction locks the document's `source_id` and applies
the rule above to the rows stored at that moment, so two runs for the same document at the same
time cannot undo each other: both strategies of a new version are kept, and a second run for the
same strategy writes nothing. While holding the lock, a run also hashes the file again; if it
changed after the run read it, a newer version may already be stored, so the run writes nothing and
exits with code 4.

**Use one source root per database.** Relative IDs are only unique within one root. If two different
roots share a database, `/project-a/docs/guide.pdf` and `/project-b/docs/guide.pdf` both become
`docs/guide.pdf`, and indexing one would replace the other.

## Error handling and exit codes

| Exit code | Meaning | Examples |
|---|---|---|
| `0` | Success | Indexed; already indexed; search results; no results |
| `1` | Unexpected error | Any other failure: one line naming the error type, with secrets removed. No traceback. |
| `2` | Invalid arguments | Unknown strategy, blank query, `--top-k 0`, `--min-score` outside -1…1 |
| `3` | Configuration error | `GEMINI_API_KEY` or `POSTGRES_URL` missing |
| `4` | Input file error | File not found, unsupported type, corrupt or password-protected file; the file changed while it was being indexed |
| `5` | No extractable text | Scanned or image-only PDF, empty DOCX |
| `6` | Embedding failure | Invalid API key, quota exhausted, Gemini unavailable after retries |
| `7` | Database failure | PostgreSQL unreachable, wrong credentials, write failed (rolled back) |
| `130` | Interrupted | Ctrl+C. A write in progress is rolled back. |

Required cases from the assignment:

- **Missing file / unsupported file type**: checked first, before reading the file (exit 4).
- **Document with no text**: reported with a hint that it may be scanned (exit 5).
- **Embedding failure.** Each request has a 60-second timeout. The client retries HTTP 408, 429,
  500, 502, 503, and 504, along with client-side timeouts and transient network errors. It uses
  exponential backoff for up to four attempts in total. An embedding failure exits with code 6
  before any chunks are written.
- **Initial database connection failure.** The command exits with code 7 before calling Gemini
  and omits the connection string from the error message.
- **Empty search results**: each case prints a clear message and exits 0:
  - an empty table, with indexing instructions
  - filters that match no rows
  - a `--min-score` that no passage reaches

## Retrieval quality

Measured over the three sample documents with the paragraph strategy. The queries are paraphrases
that share few keywords with the passage they should find. Details:
[`examples/retrieval-scores.md`](examples/retrieval-scores.md).

| Query | Top result | Similarity |
|---|---|---|
| I forgot my credentials | Signing In and Password Recovery ✅ | 0.689 |
| login issue | Signing In and Password Recovery ✅ | 0.636 |
| Where can I find last month's invoice? | Invoices and Billing History ✅ | 0.768 |
| How do I stop my plan? | Cancelling Your Subscription ✅ | 0.724 |
| my card was declined, what now? | What happens when a payment fails? ✅ | 0.659 |
| can I get my money back? | How do refunds work? ✅ | 0.683 |
| how long can I undo changes to a file? | Versions and backups ✅ | 0.723 |
| someone deleted lots of projects, can you roll back the whole workspace? | Versions and backups (crosses pages 1–2) ✅ | 0.782 |
| how many API calls am I allowed per minute? | REST API limits ✅ | 0.702 |
| I get too many emails from the app | Notifications ✅ | 0.657 |
| what can a guest do in a workspace? | Roles: Guest ✅ | 0.783 |
| my authenticator codes are not accepted | Troubleshooting: two-factor codes ✅ | 0.721 |
| when is customer support open? | Getting Help ✅ | 0.690 |
| can I connect Slack to my projects? | Integrations ✅ | 0.731 |
| what refund do I get if I cancel a monthly plan? | Refund table: Monthly row ✅ | 0.792 |
| *What is the capital of France?* (off-topic) | (irrelevant) | 0.514 |
| *recipe for chocolate cake* (off-topic) | (irrelevant) | 0.510 |
| *who won the football world cup* (off-topic) | (irrelevant) | 0.505 |

All 15 on-topic queries rank the expected passage first. On-topic queries score 0.64–0.79 and
off-topic ones 0.50–0.51,
so `--min-score 0.6` filters out the off-topic results on this corpus. The threshold is optional
because scores depend on the documents. Re-measure it for a different corpus.

## Design decisions

- **768 dimensions.** `gemini-embedding-001` produces 3,072 dimensions by default. The project
  requests 768 (`output_dimensionality`): storage is smaller, distance computation is faster, and
  retrieval quality stays close to the full size. It also stays under pgvector's 2,000-dimension
  limit for HNSW/IVFFlat indexes if one is added later. Cosine distance does not depend on vector
  length, so the truncated vectors need no re-normalization.
- **Task types.** Documents are embedded with `RETRIEVAL_DOCUMENT` and queries with
  `RETRIEVAL_QUERY`, as Gemini recommends for asymmetric search.
- **Exact search.** Results are ordered by `embedding <=> query` (cosine distance), with ties broken
  by ID. Exact search is fast for a corpus of this size. An HNSW index would be the next step for
  large collections.
- **Batching.** Chunks are sent to Gemini in batches of up to 100 per request.
- **Order of operations.** File validation, extraction, chunking, the database connection, and
  the initial version check happen before embedding. The indexer checks the version again under
  the write lock because the file or its indexed rows may have changed in the meantime.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest
```

The suite contains 208 tests.

- unit tests for cleaning, PDF paragraph rebuilding, header/footer removal, all three strategies
  (including Hebrew text), the character cap, and the page each chunk starts on
- DOCX extraction of tables, merged cells, and nested tables, and a multi-page PDF with a running
  header and footer
- the Gemini client's timeout, retries, batching progress, and response checks, with a fake client
- every error path in both CLIs, including unexpected errors, Ctrl+C, and secret redaction
- the guard that keeps the tests away from the application database
- search near-duplicate removal and `--min-score` validation
- integration tests for simultaneous first connections, versioning, rollback, concurrent and
  out-of-date indexing runs, re-indexing after chunker upgrades, and search, including a check
  that no transaction stays open while embedding

The suite uses a fake Gemini client. Database tests skip when PostgreSQL is unreachable.
By default they use `jeen_rag_test` on the server in `POSTGRES_URL`. Set `TEST_POSTGRES_URL`
to use another dedicated test database. Tests that need an empty index truncate its
`document_chunks` table. When an application URL is configured, the guard refuses a test target
with the same database name, including names supplied by `PGDATABASE` or the connection user.
Tests that need a fresh database generate a unique name and drop the database they created.
The test role needs permission to create databases on that server.

## Project structure

```
index_documents.py        CLI: index a PDF/DOCX file
search.py                 CLI: semantic search
retrieval/
  config.py               settings from .env, model and size constants
  extract.py              PDF/DOCX text extraction and input validation
  clean.py                text normalization and PDF paragraph rebuilding
  chunking.py             fixed / sentence / paragraph strategies and the 1,500-char cap
  embeddings.py           Gemini embeddings: batching, retries, shape checks
  db.py                   schema, versioned transactional writes, similarity search
  errors.py               error types and exit codes
  cli.py                  shared CLI error handling: exit codes, Ctrl+C, secret redaction
assets/architecture.png   pipeline diagram used in this README
docs/                     sample PDF and DOCX
examples/                 captured output: error handling, retrieval scores
scripts/make_sample_docs.py  generates the sample documents
sql/init.sql              reference schema (the scripts create it automatically)
tests/                    pytest suite
docker-compose.yml        PostgreSQL 17 + pgvector
```
