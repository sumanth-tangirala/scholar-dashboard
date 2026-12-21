# Memory

## Me
Sumanth, robotics researcher. Current focus: data-driven verification of black-box robotic systems with black-box controllers.

## Research Interests

**Source of truth: `interests_database.csv`** — This CSV is the authoritative, dynamic record of all research interests. Both scheduled tasks (Mode 1 and Mode 2) read this file at the start of each run to determine what to search for and how to filter/rank papers. Do NOT hardcode interest lists in prompts or rely on memory files for filtering — always read this CSV.

→ Static reference (for human reading): memory/context/research-interests.md

## Preferences
- Email source: Google Scholar alerts
- Wants papers prioritized/filtered by interests above
- Remove duplicates across alerts
- Group papers thematically
- Maintain a database (CSV) of processed papers
- Final presentation: static website (dark mode, Google News-style grouped cards)

---

# Working Modes

This project operates in two modes. Both share the same deduplication, filtering, grouping, and database update steps — they differ only in how papers are sourced.

Both modes write to a **single unified database** (`papers_database.csv`). The `source_mode` column tracks provenance and can be:
- `"email"` — found via Google Scholar alerts only
- `"web_survey"` — found via web survey only
- `"email,web_survey"` — found by both (prefer email as primary source)
- `"manual"` — added by the user by hand (dashboard Library → + Add paper, or `/add-paper` here). Digest runs treat these like any other row (dedupe against them; if a digest finds the same paper, keep `manual` and don't add a copy).

## Adding a paper by hand
Library → **+ Add paper** (any paired device, through the bridge), the **browser extension** (`extension/`: Add to library on Google Scholar, in Scholar alert emails in Gmail, and the toolbar button on any paper's page), Claude Code or Claude Desktop through the **MCP server** (`bridge/scholar_mcp.py`: `add_paper`, which can also put the paper in lists and star it), or `/add-paper` in Claude Code on the laptop. Both follow `bridge/add_paper.md` for the research, and `bridge/add_paper.py` does the checking and publishing from the bridge's own copy of the repo (`~/.scholar-bridge/repo`), never from this working copy. A paper with no public version is never added (Library → To review keeps it private instead).

## Mode 1: Google Scholar Email Digest
- Read Google Scholar alert emails from Gmail
- Extract paper titles, links and authors (the alert's authors, like "J Levy, T Westenbroek, K Huang…", are a **short form**: use them to recognise the paper, never store them)
- **CRITICAL: Every paper MUST have a URL.** Google Scholar alert emails contain links for each paper — extract them. If a link is missing from the email, search for the paper on Google Scholar or arXiv to find it. Never leave the `url` column empty.
- Generate a **headline takeaway** for each paper (stored in DB)
- Deduplicate, filter, group, and present
## Mode 2: Weekly Web Survey
- Systematically search the sources below for papers from the last 1–3 months
- Follow the search methodology defined in this document
- **CRITICAL: Every paper MUST have a URL.** Always include the direct link (arXiv, DOI, conference page, etc.). Never leave the `url` column empty.
- Generate a **headline takeaway** for each paper (stored in DB)
- Deduplicate against existing DB entries; if a paper already exists from email, update `source_mode` to `"email,web_survey"` (don't create a duplicate)

## URL rule: store permanent, year-specific links (both modes)
- Some conference sites always show the *next* edition at their unversioned address, so those links break once the next year's site goes live. **RSS** is one: never store `https://roboticsconference.org/program/papers/{N}/`; always store the year-specific `https://roboticsconference.org/{YEAR}/program/papers/{N}/` (e.g. `/2026/` for RSS 2026). Apply the same idea to any conference site with a year-less program path.
- Prefer permanent identifiers when one exists: arXiv abstract page, DOI, OpenReview forum.
- Before saving a conference-page URL, check that it resolves (no 404) and shows the paper's title.

## Website / UI

The website (`index.html`) has three tabs:
- **"Recent Works"** (default): shows ALL papers in the database
- **"Email Digest"**: shows only papers where `source_mode` contains `"email"`
- **"Interests"**: shows all interests from `interests_database.csv`, grouped by category (Application Areas / Methods). Suggested interests show Approve/Dismiss buttons. When the user clicks a button, the status updates in-memory and a "Save CSV" button appears to download the updated file for replacement.

Papers appear in both paper tabs if their `source_mode` is `"email,web_survey"`.

**Search** (`#search?…`) is one page for finding and browsing papers: keys (words or phrases), filters (Unread/Read/Starred, relevance, topics, interests, authors, venues, year, source) and four orders (Best match, with words; Relevance; Recently added; Newest published). Match all / Match any (in the box, once one kind has two picks) decides whether a paper needs every word, topic, interest and author picked, or any of them; relevance, venue and year picks always combine as either. Rows show each paper's title, with its takeaway (headline) on hover. Topic, interest, venue and Top Papers links open it with that filter set, and the old list addresses (`#group/…`, `#interest/…`, `#venue/…[/year]`, `#top`) redirect to it. It shows every paper by default (read ones too). A word can be aimed at one field (`interest:data driven`, `author:ames`, `title:`, `topic:`, `venue:`, `year:`, `abstract:`, `summary:`, `why:`, `relevance:`, `source:`, `is:` or `show:` read/unread/starred/all); a field takes the words after it up to the next field, and the i in the search box lists them.

**Hover shows everything:** a paper (or list item) under the pointer, or holding keyboard focus, shows all it holds: no ellipsis, line limit, folded "+N" topics, or parts the Top Papers lead dropped to fit; it grows to fit (the HOVER SHOWS EVERYTHING block in `index.html`; not on touch screens). Topic cards on Recent Works show each paper's title under its headline, never the summary (the featured paper too). Text cut short in the data itself (a stored "…") has to be fixed in the CSV.

**Keyboard:** one set of keys across the app (the KEYBOARD section of `index.html`): `/` search, `g` then `h`/`v`/`l`/`i` for a page, `j`/`k`/`o` in every list (Recent Works with Continue reading and its topic cards, Search, Library, Venues), `x`/`s`/`l`/`r` on a paper (in a list or on its page), `u`/Esc back, `f` filters in Search, `n`/`w`/`d`/`f` in the reader, and `⌘F` there finds in the paper (see Find in the paper). `?` or the nav's keyboard icon opens the shortcuts sheet (`#keysHelp`), the one place they are written: a new key goes there too, and buttons name their key in their tooltip. The `j`/`k` selection is the focused row (one highlight, never alongside Tab's). Back and Forward keep the keyboard's place: each view remembers the row the keyboard was on and selects it again (after stepping papers with `j`/`k` on a paper's page, the one you ended on). Focus rings must never be cut off: rows and tabs ring just inside their edge, controls 2px outside. Any box that clips leaves them room: rounded cards round their corner rows, row drawers stop clipping once open, chip rows that scroll sideways and the filters sidebar are padded.

**Offline:** `sw.js` (a service worker) keeps the app, the three CSVs and the CDN libraries, so the site opens without a connection; online it always takes the network's copy first, and it never touches GitHub's API or `annotations/`. PDFs are kept per device in the browser's IndexedDB (`scholar_offline`), owner only: the ones downloaded by hand (Download on a paper's page or in the reader's ⋯ menu, Download all on a Library group) and, by themselves, Starred, list and In progress papers. Library → Downloaded lists them, with each automatic set's switch for that device. Separately, the reader's ⋯ menu saves the PDF as a file of your own (Save the PDF file: a Mac downloads it; an iPad or iPhone opens the share sheet, since the home-screen app can't download), named "Author Year - Title.pdf". A downloaded paper's notes come along. Offline, the nav shows Offline and rows mark the papers whose PDF is on the device. When `sw.js`'s caching changes, bump its `VERSION`.

The website dynamically reads `papers_database.csv` and `interests_database.csv` using PapaParse at load time. No build step is needed — just update the CSVs and refresh the page. All three files must be in the same folder.

### GitHub Sync Scripts

Two scripts manage the canonical database state on GitHub:

- **`pull_from_github.sh`** — Fetches the latest `papers_database.csv`, `interests_database.csv`, and `groups_database.csv` from GitHub and updates local files if the remote is newer. Uses HTTPS + `.github_token`. Run at the **start** of every task (Step 0) to avoid working with stale data. Exits non-zero on failure.
- **`sync_to_github.sh`** — Commits and pushes the updated CSVs (and `index.html`) to GitHub after a run completes. Run at the **end** of every task (Step 10). Requires `.github_token` file in the project directory.

The token file (`.github_token`) is gitignored and must be present locally for both scripts to work.

### Serving

A `launchd` daemon (`com.scholar-dashboard.plist`) runs `python3 -m http.server 80` bound to localhost from this folder. It starts on boot and auto-restarts if it crashes. `/etc/hosts` maps `scholar.localhost` (and the older `scholar.local`) to `127.0.0.1`.

- **URL**: `http://scholar.localhost`. Use this rather than `scholar.local`: browsers only allow the Web Crypto API that the encrypted notes use on https or `*.localhost` addresses.
- **Install**: `./install_server.sh` (one-time, requires sudo for hosts + port forward)
- **Uninstall**: `./uninstall_server.sh`
- **Logs**: `/tmp/scholar-dashboard.log`, `/tmp/scholar-dashboard.err`

---

# Web Survey — Sources & Methodology

## Tier 1: Robotics Conferences (check for accepted/published paper lists)

| Conference | Typical Timeline | What to Check |
|------------|-----------------|---------------|
| **ICRA** | Acceptances ~Jan–Mar, conference ~May | Accepted paper list, proceedings |
| **IROS** | Conference ~Oct, proceedings after | Recent proceedings |
| **RSS** | Conference ~Jul, acceptances ~Apr | Accepted paper list |
| **CoRL** | Conference ~Nov, proceedings after | Recent proceedings |

## Tier 2: ML Conferences (robotics-relevant papers only)

| Conference | Typical Timeline | What to Check |
|------------|-----------------|---------------|
| **NeurIPS** | Conference ~Dec, proceedings after | Recent proceedings, robot/control track |
| **ICML** | Acceptances ~Apr, conference ~Jul | Accepted paper list |
| **ICLR** | Conference ~May, acceptances ~Jan | Accepted paper list |
| **L4DC** | Conference ~Jun | Accepted paper list |

Focus on: robotics applications, control theory + learning, safety/verification, diffusion/flow models for control, conformal prediction.

## Tier 2.5: Workshops (venues vary year to year)

Workshops are held alongside major conferences or independently. They change every year, so there is no fixed list of venues. Instead, when running a web survey:

1. **Search for recent workshops** by querying for workshops co-located with the Tier 1 and Tier 2 conferences above (e.g., "ICRA 2026 workshops", "NeurIPS 2025 workshops")
2. **Filter by topic relevance** — look for workshops whose titles/themes overlap with the research interests (verification, safe learning, diffusion policies, conformal prediction, foundation models for robotics, etc.)
3. **Check workshop proceedings/websites** for accepted papers or contributed talks

Examples of recurring workshop themes to watch for (names and exact venues change):
- Safe robot learning / safety in learning-based control
- Diffusion models for decision-making / planning
- Foundation models for robotics
- Formal methods meets learning
- Distribution-free uncertainty quantification
- Data-driven control and verification

Since workshops are inherently ephemeral, don't maintain a fixed list — discover them fresh each survey cycle.

## Tier 3: Journals (recent issues, rolling publications)

| Journal | Abbreviation | Notes |
|---------|-------------|-------|
| **IEEE Robotics and Automation Letters** | RA-L | Rolling, bimonthly |
| **International Journal of Robotics Research** | IJRR | Monthly |
| **IEEE Transactions on Robotics** | T-RO | Bimonthly |
| **Transactions on Robot Learning** | T-RL | Newer venue |

## Tier 4: Arxiv (preprints, most up-to-date)

Run targeted searches grouped by research interest:

### Search Clusters

| Cluster | Search Keywords |
|---------|----------------|
| **Verification & safety** | "data-driven verification" robot, "black-box verification" control, reachability learned systems, safety guarantees robot |
| **Conformal prediction + robotics** | conformal prediction robot, distribution-free guarantees control, conformal prediction planning |
| **Visuomotor policy verification** | verification visuomotor policy, certifying vision-based control, testing neural robot policy |
| **Diffusion / flow matching policies** | diffusion policy robot, flow matching imitation learning, diffusion model manipulation |
| **Generalist robot policies** | generalist robot policy, foundation model robotics manipulation, multi-task robot learning |
| **Controller composition** | composing controllers robot, modular policy composition, skill composition robot |
| **Active learning for robotics** | active learning robot verification, sample-efficient robot, active learning control |
| **Imitation & reinforcement learning** | imitation learning manipulation 2026, reinforcement learning locomotion 2026 |

---

# Execution Workflow (both modes)

0. **Pull from GitHub** — **ALWAYS the first step.** Run `bash pull_from_github.sh` from the project directory. This fetches the latest `papers_database.csv` and `interests_database.csv` from GitHub, ensuring the task starts with up-to-date data regardless of what previous sessions pushed. If this script exits non-zero, **abort immediately** and notify the user — do not proceed with stale or missing data.
0.5. **Tag approved topics' existing papers** — `python3 bridge/add_topic.py --pending` lists confirmed topics whose existing papers were never tagged (the user just approved or created them). For each: decide from its `description` which papers belong (see `bridge/add_topic.md`), write `{"ids": [...]}` to a temp file, run `python3 bridge/add_topic.py "<topic>" --ids <file>` (it applies and publishes from its own copy of the repo), then re-run `bash pull_from_github.sh`.
1. **Load interests** — Read `interests_database.csv` as the sole source of truth for filtering, ranking, and search query construction. Use confirmed interests (status="confirmed") for active filtering. Each has one **level** in `relevance_mapping`: `definitely` = **Core** (the user's research), `probably` = **Related**, `mildly` = **Peripheral**. The level sets both how papers rank and how hard Mode 2 searches for it. Ignore rejected interests; treat suggested ones as Peripheral.
2. **Source** — Gather raw paper list (from emails or web sources above)
3. **Deduplicate** — Remove papers already in the database or appearing multiple times. If a paper exists from a different source, update `source_mode` to reflect both sources. **Match on the paper itself, never on the generated `id`**: the same paper gets a different slug when the author or title words are parsed differently (e.g. `wan-2026-free-checker` vs `wan-2026-no-free`). Treat a paper as already present if its arXiv ID / DOI / OpenReview ID matches, or its title matches after lowercasing and stripping punctuation. Rows with `is_hidden="true"` count as present: the user hid them, so never add them again.
4. **Filter & score** — For each paper, determine which confirmed interests from `interests_database.csv` it matches and record them in `matched_interests` (pipe-separated, exact `interest_name` values), and **how strongly** it matches each in `match_strengths` (`Name=about|Other=partly`): `about` (the interest is what the paper is about), `partly` (a substantial part), `touches` (appears, not substantially). Be selective: most papers are about one or two of their interests at most. Assign a `residual_score` (integer, -1, 0 or +1; rare) and set the static `relevance_tier` snapshot. The website scores papers from these (see the Dynamic Relevance Model below).
5. **Group** — Assign `theme_groups` (pipe-separated) to each paper using the live canonical list from `groups_database.csv` (confirmed entries only, sorted by `display_order`). Default to 1–2 groups; add a third only when the paper makes a genuine, substantial contribution to a third cluster. Hard cap: 5.
   - **If a paper fits an existing confirmed group**, use its exact `group_name` from `groups_database.csv`.
   - **If a paper is genuinely novel and fits no existing group**, create a new row in `groups_database.csv` with `status="suggested"` and a descriptive `group_name`. Assign that group name to the paper. The user will review it in the Interests tab of the website (Approve to confirm, Dismiss to reject).
   - **NEVER use `"Other"` as a theme_group value — under any circumstances.** `"Other"` is not a valid group and is not in `groups_database.csv`. If a paper does not fit any existing confirmed group AND is not worth proposing a new group for (i.e., it's low-relevance or off-topic), leave `theme_groups` **empty** instead. Never fall back to `"Other"`, `"Misc"`, `"Uncategorized"`, or similar dumping-ground labels.
   - **Never invent group name variants** (e.g., "Safe RL", "Diffusion Policies", "Verification & Safety" are all wrong). Use exact `group_name` values from `groups_database.csv`.
   - Current confirmed groups (as of last sync — always re-read from CSV): `Safety & Verification`, `Conformal Prediction`, `Generative Policies`, `Generalist Policies`, `Visuomotor Policies`, `Imitation Learning`, `Reinforcement Learning`, `Controller Composition`, `Formal Methods & STL`, `Active Learning`, `Planning & Control`, `World Models`.
   - `Visuomotor Policies`: policies that act from camera/visual input, VLAs included, and papers that propose, train, analyse, test, monitor or verify them.
6. **Fetch metadata & abstract** — For each new paper, visit the paper page (arXiv, conference site, etc.) to extract the **exact title**, **full author list** (every author, full names, from the paper's own page: never Scholar's initials, "et al" or "…", and never first names guessed from initials), **publication date/year**, and **actual abstract** (verbatim, 100-300 words). Store the abstract in the `abstract` column. Do NOT generate or paraphrase the abstract — it must be the real text from the paper. Also set `pdf_url` (see the schema): the arXiv PDF when there is one (search arXiv by exact title for non-arXiv papers), else an open PDF from a host that allows cross-site loading, else leave it empty.
7. **Generate headline & summary** — From the title + abstract, generate: (a) a concise ~10-15 word headline takeaway for the `headline` column, and (b) a 3-4 sentence summary of the contribution/approach/result for the `summary` column.
8. **Discover new interests** — Identify recurring themes/methods in papers that don't match any existing interest in the database. Add as "suggested" entries to `interests_database.csv` (see Interest Discovery below).
8b. **Suggest new topics** — the same for topics (see Group Discovery Rules): a recurring theme no confirmed topic captures well enough to browse by, with 3+ papers in the database that would belong. Suggested topics get no papers until the user approves them; approving tags the existing papers.
9. **Assign IDs & update databases** — For each new paper, generate a unique `id` using the **Paper ID Format** rules (see below): `{lastname}-{year}-{keyword1}-{keyword2}`, with `-2`/`-3` suffixes for collisions. The `id` must be set before writing the row. Append new papers to `papers_database.csv` (with `id` as the first column) and new suggested interests to `interests_database.csv`. **Write with the file's own header** (read the fieldnames from the CSV); never hardcode a column list, because the dashboard adds columns (`pdf_url`, `is_hidden`, `user_notes`) and a fixed list would drop them. Leave columns you don't set empty, and make sure the file ends with a line break before appending.
9.5. **Verify the new papers** — Run `python3 verify_papers.py --since <today>` (read only). It checks each new paper against its own source: an arXiv id must exist and be this paper, the title must be arXiv's exact title, the authors all of arXiv's with their full names (other papers: not missing, cut short or initials only), the abstract arXiv's own words (or the venue's longer version), and any other link must open the paper's own page (not a search, a homepage or a 404). Fix every **FAIL** with the real data it prints (redo the headline and summary from a corrected abstract), open every **CHECK** with the browser tools, and run it again until clean. Never invent a link, id or abstract to pass. A paper that still can't be verified stays, with `notes` starting `Unverified: <why>.` (An audit on 2026-10-20 found earlier rows with wrong links and made-up abstracts. The 9 whose arXiv link opened another paper turned out to be invented papers and were hidden on 2026-12-02, with the user's yes. The same day, also with the user's yes, every arXiv row's title, authors and abstract became arXiv's own, headlines and summaries were rewritten from the corrected abstracts, and papers whose old abstract had been invented were retagged. `python3 verify_papers.py --all --csv audit.csv` lists anything still wrong.)
10. **Sync to GitHub** — Run `bash sync_to_github.sh` to commit and push the updated databases back to GitHub. This is the canonical publish step.
11. **Present** — Share the updated website link with user. If new interests were suggested, mention the Interests tab.

---

# Database Schema

Maintain a CSV file (`papers_database.csv`) with these columns:

| Column | Description |
|--------|-------------|
| `id` | Unique paper ID — see **Paper ID Format** section below. **Always the first column.** |
| `title` | Paper title (use the exact title from the paper, not a paraphrase) |
| `authors` | Every author, comma-separated, in order, by their full names as the paper's own page gives them (never a Scholar alert's short form, "et al" or "…"; never guess a first name from an initial; "not specified" only as last resort) |
| `venue` | Conference/journal/arxiv |
| `publishing_date` | Publication month and year, e.g. "Mar 2026". Extract from arXiv ID (YYMM), conference date, or journal issue. Fall back to year only if month unknown. |
| `url` | Link to paper |
| `date_found` | Date this paper was added |
| `source_mode` | "email", "web_survey", "email,web_survey", or "manual" (added by hand) |
| `relevance_tier` | **Static fallback only.** "definitely", "probably", or "mildly". The website now computes relevance dynamically from `matched_interests` + `residual_score` (see below). This column is still written at ingestion time as a snapshot, but the website ignores it when `matched_interests` is populated. |
| `matched_interests` | Pipe-separated list of interest names from `interests_database.csv` that this paper matches (e.g. `"Conformal prediction\|Data-driven verification"`). **Must use exact `interest_name` values.** |
| `match_strengths` | How strongly the paper matches each of its interests: `Name=about\|Other=partly\|Third=touches` (about / partly / touches; see Step 4). The dashboard shows them as **Strong / Moderate / Weak**. The website's score uses it. The user can change strengths on the paper's page, so **never overwrite a strength already there**; add ones that are missing. |
| `residual_score` | Integer adjustment to the interest-derived relevance score. Typically -1, 0, or +1. `+1` = paper is more relevant than its interests suggest (e.g., directly about data-driven verification of black-box systems, or combines multiple core interests). `-1` = paper is less relevant (e.g., pure theory with no robotics/learning connection). `0` = interest-based score is appropriate. The justification for any non-zero value MUST be noted in the `notes` column. |
| `theme_groups` | Pipe-separated list of thematic clusters (e.g. `"Safety & Verification\|Conformal Prediction"`). Typically 1–2 groups; up to 5 max for genuinely cross-cutting papers. **Always use canonical group names** — see Step 5 in the Execution Workflow. |
| `headline` | One-line attention-grabbing takeaway (generated, ~10-15 words). Shown as the main display text on the website. |
| `summary` | 3-4 sentence generated summary of the paper's contribution, approach, and key result. Shown on click in the website UI. |
| `abstract` | **The actual abstract from the paper** — fetch from arXiv, conference page, or publisher. Typically 100-300 words. Do NOT generate or paraphrase this; copy the real abstract verbatim. |
| `notes` | **Required triaging note** — always populate this field. Explain why the paper was selected and how it relates to your research interests. Use this format: for email papers, `"Alert: {researcher group(s)}. {Tier} — {one-line reason}"` (e.g., `"Alert: Lindemann/Tomlin. Core — data-driven verification + conformal prediction"`); for web survey papers, `"{Tier} — {one-line reason}"` (e.g., `"High — flow matching applied to visuomotor policy learning"`). Tier values: **Core** (definitely), **High** (probably), **Moderate** (probably/mildly boundary), **Low** (mildly). **If `residual_score` is non-zero**, append a justification: `" [residual +1: directly addresses black-box verification of learned controllers]"` or `" [residual -1: pure CBF theory, no data-driven component]"`. Never leave blank. |
| `is_read` | `"true"` or `"false"` — set by the user in the dashboard. **Never overwrite** when appending new papers; leave as `"false"` for new rows. |
| `is_starred` | `"true"` or `"false"` — set by the user in the dashboard. **Never overwrite** when appending new papers; leave as `"false"` for new rows. |
| `user_lists` | Pipe-separated (`\|`) list names the user has saved this paper to (e.g. `"reading-list\|important"`). **Never overwrite** when appending new papers; leave empty for new rows. |
| `pdf_url` | Direct link to an **open PDF the dashboard's reader can load** (it runs PDF.js in the browser, so the host must allow cross-site downloads). Fill it at ingestion: arXiv papers → `https://arxiv.org/pdf/{id}`; a non-arXiv paper that also has an arXiv version → that arXiv PDF; PMLR papers → the PDF linked from the proceedings page. Leave it empty for paywalled papers or hosts that block other sites (OpenReview, most publishers): the user can paste a link or drop in their own file from the dashboard. The user may also edit it; **never overwrite a non-empty value**. |
| `is_hidden` | `"true"` when the user hid the paper in the dashboard (it disappears from every view but stays in the CSV so it is never re-added). **Never overwrite**; leave empty for new rows. The column appears once the first paper is hidden. |

---

# Paper ID Format

Every paper in the database must have a unique `id` in the **first column**. IDs are human-readable slugs with a hierarchical tie-breaking scheme:

**Format:** `{lastname}-{year}-{keyword1}-{keyword2}`

| Component | Rules |
|-----------|-------|
| `lastname` | First author's last name, lowercase, ASCII-only, non-alphanumeric chars stripped. Use `unknown` if authors is "not specified". |
| `year` | 4-digit year extracted from `publishing_date` (e.g. `2026` from `"Mar 2026"`). |
| `keyword1`, `keyword2` | First 2 meaningful words from the title, after removing stop words (a, an, the, for, of, with, via, using, in, on, to, and, or, from, by, is, are, be, can, will, has, have, not, but, as, at, new, novel, etc.). Lowercase, ASCII-only. |
| **Tie-breaking** | If the base slug already exists in the DB, append `-2`, `-3`, etc. |

**Examples:**
- `vanwijk-2026-backup-cbf` — "Generalizations of Backup CBFs" by D. van Wijk (2026)
- `ames-2026-safe-locomotion` — "Safe Locomotion via CBFs" by Ames (2026)
- `unknown-2025-conformal-prediction` — paper with no listed authors (2025)
- `unknown-2025-conformal-prediction-2` — a second paper from 2025 with the same slug base

**When generating IDs for new papers:**
1. Build the base slug from `{lastname}-{year}-{keyword1}-{keyword2}`
2. Load the full set of existing IDs from `papers_database.csv`
3. If the base slug is already taken, append `-2`, `-3`, etc. until unique
4. Set the `id` column value **before** appending to the CSV — never leave it empty

---

# Interests Database Schema

Maintain a CSV file (`interests_database.csv`) with these columns:

| Column | Description |
|--------|-------------|
| `interest_name` | Name of the research interest (e.g., "Data-driven verification") |
| `category` | "application" or "method" |
| `relevance_mapping` | The interest's level: "definitely" = **Core** (the user's research), "probably" = **Related**, "mildly" = **Peripheral**. It sets how papers matching it score and how hard the weekly survey searches for it. (There is no separate priority any more.) |
| `status` | "confirmed" (active), "suggested" (pending user review), or "rejected" (dismissed) |
| `related_to` | Other interests or topics this connects to |
| `discovered_from` | How this interest was found: "manual" (user-specified) or paper titles/descriptions |
| `date_added` | Date this interest was first added |
| `date_updated` | Date this interest was last updated (e.g., status change) |
| `notes` | Explanation of why this interest might be relevant |

## Interest Discovery Rules

During each run (Mode 1 or Mode 2), after processing papers:

1. **Identify candidates** — Look for recurring themes, methods, or application areas in the papers that don't match any existing interest in the database (regardless of status).
2. **Threshold** — Only suggest an interest if it appeared in 2+ papers, OR if a single paper is very closely related to existing confirmed interests.
3. **Skip rejected** — Never re-suggest an interest that has status "rejected".
4. **Add to CSV** — Append new suggested interests with `status="suggested"`, a best-guess level (`relevance_mapping`; Core only if it is the user's research itself), and a `discovered_from` note explaining which papers triggered it.
5. **User review** — The website's Interests tab shows suggested interests with Approve/Dismiss buttons. When the user clicks a button, the CSV is updated (downloaded for replacement). Future runs respect the updated status.

## How Interests Drive Filtering (Dynamic Relevance Model)

Relevance is computed **dynamically at display time** by the website, from each paper's matches, their strengths and the interests' current levels: changing an interest's level in the Interests tab, or a paper's strength on its page, re-scores papers at once — no re-processing needed.

### At ingestion time (Claude):

1. Read all rows from `interests_database.csv`
2. For each paper, record the confirmed interests it matches (`matched_interests`) and how strongly (`match_strengths`: about / partly / touches)
3. Assign a `residual_score` (integer, -1, 0 or +1; rare)
4. Set the static `relevance_tier` column as a snapshot fallback (used only when no confirmed interest matches)

### At display time (website JS): Core first, context second

- Strength values: about 1, partly 0.6, touches 0.25, shown as Strong / Moderate / Weak (a match with no strength yet counts as partly).
- **Score** = 3 × the strength of the paper's **best Core** match + its **best other** match (Related 1, Peripheral 1/3, times strength) + a small **bonus** for the next best match (0.2 × its value, at most +0.2) + 0.5 × `residual_score`. Only the best of each counts in full, so being tagged with many broad interests can't pile up; the bonus just orders papers that would otherwise tie.
- **Labels**: Must Read at score 2.5+ (about a Core interest, or partly about one with a strong related match), Interesting at 0.6+, else Tangential. That is roughly the top sixth as Must Read.
- **Top Papers** order: score × 0.5^(days since `date_found` / 90), so strong papers stay near the top for about a season. The list can also be viewed by week.
- The paper page shows the score, and "How this was scored" shows each match, its level and strength, and what counted.

### Search effort by level (Mode 2)

- **Core**: searched every run, across every tier (conferences, workshops, journals, arXiv), with several queries each.
- **Related**: searched every run on arXiv and the main venues, one query each.
- **Peripheral**: no searches of its own; its papers come from the email alerts or while searching for other interests.

### Residual score guidelines:

The residual score is a **rare exception**, not a routine adjustment. The vast majority of papers (80%+) should have `residual_score = 0`. The interest-based system should do most of the work — if you find yourself assigning many non-zero residuals, the interests database probably needs updating instead.

- **+1**: Reserved for papers that are **exceptionally** relevant beyond what their matched interests capture. The bar is high: the paper must directly address data-driven verification of black-box robotic systems (Sumanth's exact research focus), or represent a genuinely novel intersection of 3+ core interests that none of the individual interest scores would reflect. Simply matching multiple interests is NOT enough for +1, and neither is being strongly about an interest — that's what the strengths handle. Ask: "Would removing this +1 meaningfully misrank this paper?" If no, leave it at 0.
- **0**: The default for the vast majority of papers. Interest-based relevance is appropriate as-is. When in doubt, use 0.
- **-1**: Paper is less relevant than matched interests suggest. Use when: the paper is purely theoretical with no data-driven, learning, or robotics component; the paper only tangentially touches the matched interest (e.g., uses CBFs as a minor baseline comparison); or the paper is from a different domain (power systems, NLP) despite keyword overlap.

---

# Groups Database Schema

Maintain a CSV file (`groups_database.csv`) with these columns:

| Column | Description |
|--------|-------------|
| `group_name` | Display name of the group (e.g., "Safety & Verification"). Must match exactly the values used in `theme_groups`. |
| `status` | "confirmed" (shown on website), "suggested" (pending user review), or "rejected" (dismissed) |
| `description` | Short description of what papers belong in this group |
| `display_order` | Integer controlling the order groups appear on the website (lower = earlier) |
| `date_added` | Date this group was added |
| `notes` | Additional notes, e.g. what papers triggered a suggested group |

## Group Discovery Rules

During each run (Mode 1 or Mode 2), after assigning `theme_groups` to papers:

1. **Read `groups_database.csv`** at the start of Step 5 to get the current canonical confirmed list.
2. **If a paper fits no existing confirmed group** AND represents a genuinely new research area, create a new row in `groups_database.csv` with `status="suggested"`. Assign the suggested `group_name` to the paper's `theme_groups`.
3. **Skip rejected** — Never re-suggest a group that has `status="rejected"`.
4. **Threshold** — Only suggest a new group if it is clearly distinct from all confirmed groups and meaningfully describes 1+ papers in the current run.
5. **User review** — The website's Interests tab shows suggested groups with Approve/Dismiss buttons. Approved groups get `status="confirmed"` and appear in future runs. Dismissed groups get `status="rejected"`.
6. **Suggest topics like interests** — besides papers that fit no group, suggest a topic when a recurring theme (3+ papers in the database) isn't captured well enough by the confirmed topics to browse by. At most 2 per run. The `description` must say what belongs in it: it decides the papers when the topic is approved.
7. **Approved topics get their existing papers** — approving a topic in the dashboard tags the existing papers at once through the bridge (`bridge/add_topic.py`: Claude decides read-only, the script applies and publishes from `~/.scholar-bridge/repo`); if the laptop isn't reachable, the next run does it (Step 0.5). Done topics carry "Existing papers tagged <date> (<n>)" in `notes`.

## How Groups Drive Display

Groups are purely a display layer — they are not used for filtering or ranking.

1. Read confirmed groups from `groups_database.csv`, sorted by `display_order`
2. For each paper, split `theme_groups` on `|` and fan into matching confirmed group cards
3. Papers whose groups are all rejected/suggested simply don't appear in any group card (acceptable)
4. The `Other` group catches papers that don't fit any specific group

---

# Encrypted Notes (`annotations/`)

Notes, highlights and comments the user makes in the dashboard live in `annotations/`, **encrypted in the browser** with a password only the user knows (AES-256-GCM; key from PBKDF2-SHA256, 600,000 rounds). The repo only ever holds ciphertext.

- `annotations/_vault.json`: salt, round count and an encrypted check value (no secrets)
- `annotations/_index.json`: encrypted list of which papers have notes, the user's highlight-colour names, the records of uploaded (To review) papers and the Mac's Tailscale address (`bridge`)
- `annotations/_owner.json`: the GitHub token, encrypted with the notes key, so **the notes password is the one password**: the nav's key icon ("Sign in / Password") takes it, opens this file and signs the device in, with notes unlocked. A signed-in device saves its token here when notes are unlocked and the file is missing, stale, holds a revoked token, or it just signed in with a new token (`syncOwnerToken`); another device's working token is left alone. Typing a GitHub token at Sign in still works (setup, or replacing a revoked one; a revoked saved token makes Sign in ask for a new one right there).
- `annotations/<paper id>.json`: encrypted notes, highlights, comments and Apple Pencil ink (`ink`: strokes as page fractions) for that paper; a note written with the Pencil is an entry with `text: ''` and `hand: { h, strokes, px }` (points as fractions of the card's width); a highlight's or comment's written comment is the same `hand` on that annotation, beside its typed `note`

**Digest runs and other tasks must never create, edit, move or delete anything in `annotations/`.** The files can't be read without the password, and changing them can destroy the user's notes. If a paper is ever merged into another id, leave its notes file alone and tell the user.

---

# Chat with Claude (bridge/)

The reader's **Chat** tab talks to Claude through **Claude Code on Sumanth's laptop**: `bridge/scholar_bridge.py` is a small local server (127.0.0.1:7823, started at login by `bridge/install_bridge.sh` as a LaunchAgent) that runs `claude -p` with one session per paper and streams replies to the page. It answers only the dashboard's origins, needs a pairing token (granted through a macOS dialog), and runs Claude with no shell, no MCP servers but its own PDF tools, no plugins, file access limited to `~/.scholar-bridge/work`, plus web search/fetch.

- State lives in `~/.scholar-bridge/` (token, config.json, chats/, uploads/ (copies of uploaded papers' PDFs and videos), work/papers, work/library.tsv, py/ (files its Python saved), pictures/ (those its answers show), pdflib/), never in this repo.
- The page sends the paper's text on a chat's first message, and the user's decrypted highlights/comments/notes and research interests with each message. Claude Code keeps the transcripts in `~/.claude/projects/` (unencrypted, on the laptop only).
- Claude cites passages as `[[p.N "exact words"]]` (clickable pills in chat and in notes), and asks for another paper with ```` ```paper <id>``` ````, which makes the page send that paper's text and notes.
- A paper under review with a **supplementary PDF**: the page tells Claude in `<context>` (its upload id, to pass to the PDF tools as `paper`; which PDF is on screen and the page; the highlights and comments on it), and a new conversation gets its text at the end of `<paper>`, marked `[supp p.N]`. Claude cites it as `[[supp p.N "exact words"]]` (a "Supp. p. N" pill that switches to it) and marks it up with ```` ```highlight supp p.N …``` ```` / ```` ```comment supp p.N …``` ```` (found on its pages even while the paper is on screen); its pictures from it get a "Supp. p. N" pill too. Nothing about it is in the bridge's system prompt.
- **Claude adds notes, highlights and comments** as blocks (```` ```note ```` / ```` ```highlight p.N color "words"``` ```` / ```` ```comment p.N [color] "words" ```` with the comment on the next lines): when asked in any words, or when the request is to mark up the paper, never while just answering (the bridge's `NOTES` prompt). The page adds them as soon as the answer ends, with Undo; a comment goes on the user's highlight of those words when it has none. They're marked `by: 'claude'` (a comment on the user's own highlight: `noteBy`), shown with a sparkle in the notes list, and Claude is told which items it added and what each highlight colour means to the user.
- **Ask opens a box at the words** (the ASK IN PLACE section of `index.html`): on the paper (the selection bar, a highlight's card, the Pencil's Ask) or in one of Claude's replies. Enter asks Chat with the words, Shift+Enter starts a new line; nothing is saved to the notes. Esc or a tap elsewhere puts what was written in Chat's message box with the words; so does asking while Claude is still answering.
- **Starters** (`CHAT_STARTERS`): the chips on an empty chat, each sending one question. First is **Ask the 10 questions** (`TEN_QUESTIONS`, the user's own list in their own words): Claude asks and answers all ten, each under its question as a heading, while the chat shows only the chip's words (`chatSend`'s `shown`, sent as the bridge's `display`).
- **An answer belongs to its conversation** (bridge v10): New chat, History and another paper all work while Claude is answering; the answer goes on in its own chat (History says "Claude is answering…", and a toast with Open says when it's done; what it adds to the notes still goes in). Each conversation has an id, `conv`, made up by the page for a new one and kept in its file; `/chat`, `/chats`, `/chat/send` and `/chat/stop` carry it, and the bridge finds the conversation's file by it (current or archived). In the page, `_chatTurns` holds the answers being read, and whatever shows one checks `here()` first.
- **Claude sees the PDF and can do anything with it** (bridge v11, `bridge/pdf_tools.py`): `view_pages`, `zoom` (a figure or table by its label, or any box of a page, rendered afresh), `find_text`, `page_text`, `pdf_info` and `run_python` (PyMuPDF, NumPy, SciPy, Matplotlib, pandas: exact data out of vector plots, digitizing, measuring), in Claude Code (as a local MCP server started with each message), on the API, and in side chats. They replace Claude Code's own `Read` of PDFs, which needs `pdftoppm` (not on this Mac, so until 2026-11-29 Claude never saw a figure). `zoom` shows the whole page when it can't tell which part a caption belongs to, rather than a wrong crop. They also take another paper (`paper`: a library id or an https PDF). Every PDF is opened, and every line of Python run, in a process shut in by `sandbox-exec` (no network, no other programs, no files but that PDF and the conversation's own folder in `~/.scholar-bridge/py`; limits of time, memory and disk; it ends with its parent). **The bridge talks to it through pipes only and never opens a file it could have written** (it could be a link to something private): keep it that way. The libraries install themselves into `~/.scholar-bridge/pdflib`. The Mac gets the PDF from its address; `/chat` says whether it has it (`pdf`), and when it can't get it (`POST /paper/pdf`) the page sends the reader's own copy. A damaged copy is fetched again.
- **Answers show pictures** (bridge v12): to show the user a picture its PDF tools made (a figure or part of a page, or a plot from its Python), Claude puts `[[image <id>]]` in its answer; each tool result names its pictures (`[picture <id>]`), and the bridge's prompt says when to show one. The bridge keeps them in `~/.scholar-bridge/pictures/<paper>/<id>.img` (+ `.json`: page, box and label, or `python`), written only by the bridge from what came through the sandbox's pipe (the sandbox can't reach that folder). Once an answer is written, the pictures its conversation made that no answer shows are let go (`pdf_tools.prune`); a deleted side chat's go after its day of Undo, and a forgotten paper's with it. The page draws each where it was put (the PICTURES IN ANSWERS section of `index.html`; `GET /chat/pic`, and `/chat` and `done` carry `pics`, so it has its shape while it loads), captioned with a citation-style pill that shows that place in the paper (or "Made by Claude" with the sparkle, for a plot). A click enlarges it (`#picView`, its own history step: Back, Esc, × or a click off it close it). Copy and Save as a note put its caption in words: pictures never go into notes.
- **A conversation keeps the system prompt it began with** (both engines hold it to that, whatever is passed later), so when the bridge's prompt changes, each older conversation is told the new one once, in an `<app-update>` in its next message (`prompt_update`, by the prompt's hash: nothing to bump).
- **Side chats** (bridge v9): select words in one of Claude's answers, then **Side chat**, and Haiku answers questions about them in a thread under that answer (the SIDE CHAT section of `index.html`, `POST /chat/side`). It's its own conversation (Claude Code with `--model haiku` and the PDF tools only, or the API with Haiku), given the paper, the main conversation up to that answer and the words; the main chat never sees it. Threads are kept in `~/.scholar-bridge/chats/<paper>.side.json`, tied to their answer by its timestamp (the bridge sends its own timestamps in `done`), so they come and go with their conversation; a deleted one is kept a day for Undo. The words stay marked (a CSS highlight), and a thread folds to one line.
- **Or the Claude API:** once `bridge/api_setup.sh` has stored a Console API key (`~/.scholar-bridge/config.json`, mode 600; the SDK goes in `~/.scholar-bridge/pylib`), the chat panel's **Code / API** menu switches every chat between Claude Code and the API (`POST /engine`, kept by the bridge). On the API the bridge keeps the conversation in the chat's file (`api`, with images and pictures of pages stored as files in `work/attachments/`) and gives Claude web search/fetch plus `search_library` and the PDF tools; the system prompt stays as the conversation began (changing it would invalidate Claude's earlier thinking). Each engine records how many turns it has seen (`code_seen`, `api_seen`) and is shown the ones it missed. Add paper and topic tagging still run through Claude Code.
- From an iPad: `bridge/tailscale_setup.sh` publishes the bridge on the user's private Tailscale network (HTTPS, `tailscale serve`); the page stores that address in localStorage `claude_bridge_url` (and in the encrypted notes index, so the user's other devices find it filled in) and pairs as usual (Allow on the Mac). The Mac must be awake.
- **Connecting where it's needed:** anything that needs the bridge and finds this device unpaired offers to connect right there, through one dialog (`macConnect()`, the CONNECT TO YOUR MAC section of `index.html`: the Tailscale address on an iPad or iPhone, then Allow on the Mac): Library → To review, a review paper's missing PDF or video, + Add paper, a topic's Tag now. Chat's pane keeps its own steps. A phone has no Chat tab, so this is how a phone connects. Never tell the user to go elsewhere to satisfy a prerequisite ("open a paper, choose Chat…"): offer it in place.
- **Adding papers waits its turn** (bridge v6): `/paper/add` queues the paper (`queued`, then `running`, one at a time, since `add_paper.py` resets the shared copy of the repo) and returns its job; `GET /paper/add?id=` follows one, `/paper/adds` lists the last 40 (from the dashboard, the extension or the MCP server). The same input asked for again while it waits is the same job. The dashboard shows papers the bridge added before GitHub's CDN copy of the database has them (`takeAddedRows`), and a link to a paper it doesn't know looks for it there and on GitHub before saying it isn't in the library (`paperNotFound`).
- **The browser extension** (`extension/`, Manifest V3, loaded unpacked in Chrome or Arc): `page.js` puts Add to library / In your library on Scholar's results, an author's profile, a citation page, and beside each title in a Scholar alert in Gmail (DOM built without HTML strings: Gmail enforces Trusted Types); the popup reads the page's `citation_*` tags. `background.js` keeps an index of the public CSV to say what's already there, follows the jobs, and notifies when one finishes. It pairs once through its own small window (`connect.html`: the toolbar popup would close when the Mac's dialog takes the focus). Its id is fixed by the manifest's `key` and allowed in `ORIGINS` (`EXTENSION`); Chrome sends no `Origin` on an extension's GETs, so the bridge also accepts a request with no `Origin` that no web page made (`Sec-Fetch-Site: none`).
- **The MCP server** (`bridge/scholar_mcp.py`, stdio only; `bash bridge/mcp_setup.sh` registers it in Claude Code and Claude Desktop, which loads it when it starts; when the file changes, a running server restarts itself between calls and tells the app its tools changed, so fixes reach an open app): `add_paper` (queues it, waits up to 40 s for the result; `lists` puts it in lists), `get_add_status`, `search_library` (the public CSV only: never notes or uploaded papers), `list_lists` (and the starred papers), `add_to_list` / `remove_from_list` (a new name makes a new list), `star_papers` (or unstar).
- **Lists and stars through the bridge** (v7, stars v8): `POST /papers/edit` (or `/lists`) puts papers (by id, link, arXiv id, DOI or exact title) into a list or takes them out, and stars or unstars them, in the bridge's copy of the repo (`add_paper.edit_papers`: it rewrites only those rows' `user_lists` and `is_starred`, so the rest of the file stays byte for byte; list names match whatever the capitals). `/papers/changes` lists the recent changes, `/lists/changes` only the lists' (what the dashboard reads; stars show in the dashboard once GitHub's copy has them); the dashboard applies each one once per device for 10 minutes, to papers whose lists are still as they were before it (`takeListChanges`), and stamps the lists' times. It reads the bridge's token from `~/.scholar-bridge/token` (asking through the Allow dialog if there is none). Deliberately not on the network: the user chose local only (2026-11-18), so ChatGPT and the claude.ai website can't reach it.
- Digest runs never touch `bridge/` or `~/.scholar-bridge/`.

# Writing on the paper

Ink (page strokes, written notes, written comments) works wherever something can write: `canDraw()`, the Apple Pencil on an iPad or the mouse on a Mac, never a phone's finger. The iPad has its strip with the Read / Highlight / Write switch; on a Mac the **Write** button in the reader's bar (`w`; in full screen, in its toolbar) opens the same pens and erasers for the mouse, ⌘Z undoes, and Esc or `w` goes back to reading. The mouse always starts by reading: Write isn't kept for the next paper.

# Links in the PDF

The paper's own links work in the reader and look like links, blue and underlined as in Google Scholar's reader (the PDF LINKS section of `index.html`; the blue is painted into the page's pixels, so dark pages invert it too).
- **A citation** opens a card with the reference. If it's in the library (same arXiv id, DOI, or its title in the reference), the card shows the library's title, label and takeaway with Open and Read the PDF; otherwise the reference's title, authors and venue with Google Scholar, arXiv and Add to library (through the bridge, like + Add paper). It always offers Google Scholar. On a Mac, resting the pointer on a link shows its card and a click keeps it; on touch a tap opens it.
- **Which reference:** hyperref citations point at their bibliography entry; the entries are read from the PDF's text once per PDF, in the background (`plBibliography`). PDFs without citation links get their `[12]`s found in the text when the bibliography is numbered. Author-year citations without links aren't found.
- **A figure, table, equation, theorem (or the like), algorithm or footnote** opens a card showing it, cut from its page, so you look without leaving your place (PEEK); it scrolls to what's around it. Go to p. N goes there; the picture-in-picture button puts it in the side view. `plTarget` finds its box from the page's words: a figure's picture above its caption (up to the paragraph before it), a table's rows under its caption, a float beside the text or across both columns, a statement to the end of its paragraph, a footnote by its number.
- **A section, appendix or page** opens in the **side view** (SIDE BY SIDE): the panel's Paper tab, beside Notes and Chat (a visitor gets just that pane), a second view of the PDF on screen, scrolled on its own, so the place you're reading never moves. Its tab, or `v`, opens it on page 1, then where it was left. It keeps its own width (half the window at first; drag the edge to any width), and its links work inside it. A phone has no room beside: links there go to the place.
- **Which kind:** hyperref's name for the place (`figure.3`, `section.2`, `Hfootnote.4`), else the words there.
- **Where it lands is centred and lit so it can't be missed** (in the side view and in the reader, and the same for quote and picture pills in chat and notes): it lands in the middle of the view when it fits, else its top just below the view's top (`centredTop`); it's lit in the blue of a passage or picture cited in chat (`quote-flash` / `pic-flash`, `plFlash`, a vivid blue `--land` on light pages), with two quick blinks and then a couple of seconds lit, fading (`land-pulse`, 4 s; with reduced motion, steady then faded). One place is lit at a time (`clearLandings`). A heading, equation, statement or footnote is lit on its own lines, a figure, table or algorithm outlined; a page link, nothing. The pulses animate opacity, so they play on while a phone is busy laying out the pages it just drew. The user asked for this after missing a single pulse, then found three slow pulses too many: two, faster (2026-12-21).
- **Going there** (Go to p. N, and a phone's links): the whole figure (not just its caption) lands at the top; **Back to where you were** waits at the foot of the paper until you go back, close it or read on well away; the reader's Back says "Back to p. N" too (and the browser's Back works). Web links open in a new tab.

# Find in the paper

⌘F (Ctrl+F elsewhere) in the reader searches the PDF, not the web page, when the PDF has focus (or nothing has, and the last click or tap was on it); with focus in Notes or Chat it stays the browser's own find. The magnifier in the reader's bar (and in full screen's toolbar) opens it on touch (the FIND IN THE PAPER section of `index.html`, added 2026-12-21).
- A bar over the paper's top right (the side view's, when that's where you are: it searches there and your place in the paper never moves); every match yellow, the one you're on orange and ringed (blue stays "where a link or pill sent you"), with "3 of 17". Enter / ⌘G next, Shift+Enter / ⇧⌘G before, going round at the ends; Esc or × closes it and leaves you at the match. Reopening keeps the last words, marked, without jumping; words selected on the paper are searched for.
- The match you're taken to is centred (`centredTop`) unless it's already in sight below the bar, and grows into place once. Once find has taken you more than a screen from where you were reading, that's a step in history like a link's jump: Back, and Back to where you were, return there.
- Matching is a browser's (any case, accents, ligatures) and forgives a PDF's text: a space or hyphen typed may be missing in the PDF, and a word broken at a line's end by a hyphen is found whole (`findText`, `findRegex`). Each page's words are read once per PDF (`getTextContent`, the same pieces PDF.js's text layer lays out, so counts and marks agree: checked on every page); where a match is comes from the drawn words, or from the words laid out off screen (`hiddenTextPage`) for the side view and pages not drawn. Switching the PDF (Paper | Supplementary) searches the same words there.

# Link previews (`p/`)

Chat apps preview a link from its static HTML and never see the part after `#`, so each paper has a tiny page `p/<id>/index.html` (title, authors, venue as Open Graph tags) that forwards to `#paper/<id>`. While a paper or its reader is open, the app's address bar shows `<root>/p/<id>/#...`, so a copied link previews the paper.
- The pages are generated from `papers_database.csv` by `make_share_pages.py`, which `sync_to_github.sh` runs before every commit (it also removes pages of papers no longer in the database). Never edit them by hand.
- Uploaded (private) papers never get a page and keep the plain address.

# Uploaded papers (usually papers to review)

Library → **To review** lets the user upload a PDF and use the same reader, notes and chat. These papers are confidential and **never go into `papers_database.csv`**:
- ids are random (`up-` + 12 hex characters), so nothing about the paper shows in file names;
- each has a **paper page** like every other paper's (`#paper/<id>`; a click in To review opens it, Read opens the reader; the REVIEW PAPERS' PAGES section of `index.html`): headline, summary, abstract, authors, how it fits the interests (score, strengths you can change), topics, related papers, notes, and Star, Mark read and Save to a list. Claude writes the description on the Mac (bridge v14, `/paper/describe`, `bridge/describe_upload.md`) from the paper's text alone, with **no tools** (nothing is searched for), when it's uploaded, or when the page of one from before is first shown; it's kept in the record (`about`), and the paper's read, star and lists are kept there too (`read`, `star`, `lists`), never in the public file (`uploadStateIn/Out` put them into `readSet`, `starSet` and `libraryLists`, so Starred and the lists show them). A supplementary's page is its paper's;
- the record (title, PDF fingerprint) lives in the browser (localStorage `scholar_uploads_v1`) and inside the encrypted `annotations/_index.json`; the PDF stays in the browser's IndexedDB;
- chat tells Claude the paper is a confidential submission (no web searches for it). Removing one deletes its record, local PDF, video and notes, and the bridge's chats, PDF copy and Claude Code transcripts (`POST /paper/forget`, accepted only for `up-` ids).
- a review paper can have a **video** (reader ⋯ → Add a video…, or drop one on the reader), kept like the PDF (IndexedDB `scholar_videos`); the record keeps only its name.
- a review paper can have a **supplementary PDF** (reader ⋯ → Add a supplementary PDF…, or drop a PDF on the reader; bridge v13). It's an upload record of its own, `{ of: <the paper's id>, name, fp, size }` with its own random id, so its PDF is kept in the browser, copied to the Mac and fetched back exactly like the paper's, and its highlights, comments and ink are its own (`annotations/<its id>.json`). To review lists only the paper (with both PDFs' note counts); removing the paper removes it too. The reader shows one PDF at a time, with a **Paper | Supplementary** switch after the title (`#readerDocs`, key `p`): the address is the PDF's own `#read/<id>`, replaced rather than added to, so Back still leaves the reader, and each keeps its own place. Notes shows the PDF on screen; Chat stays the paper's one conversation (the SUPPLEMENTARY MATERIAL section of `index.html`).
- **a copy of each upload's PDF and video is kept on the Mac** by the bridge (`~/.scholar-bridge/uploads/<id>.pdf|.video`, `/upload`, bridge v5), because a browser can wipe the site's storage by itself (Arc did when the disk was nearly full, 2026-11-07, taking every uploaded PDF). A browser missing a file (wiped, or another device) fetches it back from the Mac: each visit a paired browser pulls what it lacks (`macPullAll`) and sends what the Mac lacks (`macBackupAll`). A device that isn't set up uses **Get from your Mac**: Library → To review's download icon (shown while files are missing here), or the "Get them here" hint when the list itself is missing (an iPad or iPhone with notes locked: the list is in the encrypted notes), or "Get it from your Mac" on the reader's missing-PDF screen and video bar. It asks in place for the notes password and the connection, then pulls every missing PDF and video. Needs the Mac awake (iPad/iPhone: Tailscale). It plays at the top of the reader's panel, under the visible pane's header (the VIDEO section of `index.html`: one `<video>` that `placeVideo()` moves back after each pane render, so it keeps playing), with Picture in Picture.

Digest runs never add, dedupe against or otherwise touch uploaded papers.
