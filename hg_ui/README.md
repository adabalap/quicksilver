# పాదరసం Quicksilver (hg_ui): private, on-device AI notes

> **Running on a phone?** Run hg_ui as a supervised service (survives closing the terminal, restarts on crash, starts at boot): see [`ops/termux/README.md`](../ops/termux/README.md).

Version **1.10.0**. A Progressive Web App on Flask + SQLite. You write the way you would on paper: messy, fast, unpunctuated.
A local AI agent ([hg_agent](../hg_agent/README.md)) reads each note on your phone and quietly adds a title, tags, a summary,
related notes, the tasks buried in the text and the dates that belong on a calendar. Later you can ask your notes a question
in plain language and get an answer drawn only from what you wrote, with the exact notes cited.

**Nothing leaves the device.** No cloud, no account, no analytics.

> **Watch the tour:** [`demo/quicksilver-demo.mp4`](demo/quicksilver-demo.mp4) (narrated; script in
> [`demo/SCRIPT.md`](demo/SCRIPT.md)). Share it freely: it contains only made-up sample notes.
> **How it stays private:** [`demo/quicksilver-privacy.mp4`](demo/quicksilver-privacy.mp4), a 65-second architecture walkthrough.

## Quick start (Termux)

```bash
pip install -r requirements.txt
./bin/hg_ui start            # http://127.0.0.1:5230
./bin/hg_ui status | logs | stop | restart
./bin/hg_ui backup [dest] | restore <file> | clear [--yes] | dedupe | import-keep <takeout.zip>
```

Open it in Chrome, menu, **Add to Home Screen**. Start the agent as well (`hg_agent start`) so notes get enriched. Both
processes show up in `ps -ef` as `hg_ui` and `hg_agent`. To reach it from anywhere, put a Cloudflare Tunnel in front
(for example `https://hg.adabala.com`).

### Environment

| Variable | Default | Meaning |
|---|---|---|
| `QS_PORT` | `5230` | Port the server listens on |
| `QS_HOST` | `127.0.0.1` | Bind address. Use `0.0.0.0` only if you want other devices on your network to reach it |
| `QS_DB` | `~/.quicksilver/notes.db` | The database. The agent must use the same file (`db_path`) |
| `QS_SECRET` | random each start | Flask session secret. Set a fixed value if you want sessions to survive restarts |
| `QS_DEBUG` | `0` | `1` turns on Flask debug (never on a tunnelled server) |
| `HG_EMBED_URL` | `http://127.0.0.1:5232/embed` | Where the embedding sidecar listens |

Agent settings live in a separate JSON file; see the [agent configuration reference](../hg_agent/docs/CONFIGURATION.md).

## A tour of the app

| Screen | What it does |
|---|---|
| **Home** | A morning read: greeting, a brief, **Bills due** (only when something is due within a week or overdue), what needs a decision, what the agent did today, then a few numbers. Nothing is shown when there is nothing to say. |
| **Notes** | A masonry feed of cards with a quick-action tray (pin, archive, delete). Search, filters (type, when, tag) and saved searches. ✦ switches search to **Ask**. |
| **Note** | Read view with the title, summary, tags, tasks, reminders, related notes and attachments. **Tap the title to rename it.** Your title is never overwritten by the agent; clear it to get the suggested one back. |
| **Actions** | Every task from every note. Swipe right for done, left to drop (Undo for everything). |
| **Reminders** | Dated reminders. **Latest first** by default; one tap flips to soonest first. Dismissing is "done". |
| **Connections** | A graph of related notes and clusters. |
| **Side menu** | Views, a **collapsible Tags** list (your choice is remembered), Your week, Trash and more. |
| **Settings** | The agent, Bills, photos and voice, appearance, your data, help. |

### Older notes while you write
Pause while writing and one line above the formatting bar may name an older note about the same thing. Tap it to read that
note over the editor; Back returns you to the same cursor. ✕ means "not this one": it isn't offered again for three months,
and after a second time never. Close four in a row and the line keeps quiet for a week. It uses the search model only, never
the language model, and shows nothing at all with a model other than multilingual-e5-small, whose scores were measured for
this. The table `recalls` holds which note was shown and what you did with it, never your text. Switch and score: **Settings, Notes**.

### Colours and drawings
**Colours.** Select text, in the editor or in an open note, and a row appears: five text colours, four highlighters, an eraser.
They go on a letter, a word or a sentence, one of each kind together, and the same one again takes it off. A Telugu letter is never cut
in two. The colours are chosen for light and dark notes, so there is no free picker: on every note theme they stay readable.

**Drawings.** The pen button in the editor opens the pad and puts what you draw on a line of its own under the cursor's line.
While writing it shows as a label **Drawing**; in the note it is the picture, on the note's own paper. Tap either to change it.
Taken out of the text it stays in the note, above the text, until you delete it there. What the agent reads in it is under the text.

Both are part of the text and invisible to everything that reads words: search, Ask, the agent and its models never see them, and
changing only them runs nothing. When the agent tidies a note they move along with their words (`marks.py`, the same file in the
app and the agent). The editor is still a plain text box, so keyboards and autocorrect work as everywhere; the colours are drawn
behind it, and if that layer ever breaks a line differently from the box, it is switched off and the letters are plain.

### Capture from anywhere
The **+** button adds text, a checklist, 🎙 voice, 📷 photo, 🎬 video or ✏️ sketch. Long-press the app icon for **New note, Voice,
Photo or Ask**. Share text, photos or audio from any app and they arrive as a note; if you are offline, shared text is saved
and syncs later. Offline captures are queued and uploaded in order.

### Ask: Notes, Chat, Write
Tap ✦ in the search bar and pick a mode. **Notes** gives short answers with sources. **Chat** is a plain prompt to the
on-device model. **Write** ("a blog post from my notes on Fedora") retrieves up to 14 notes, plans sections and writes each,
citing notes; **Save as note** or **Copy** the result.

### Bills from your messages (optional)
Off until you switch it on in **Settings, Bills**. Reads bill messages on this phone and turns each into two reminders (two
days before, and on the day, 9:00). OTPs, promotions and personal messages are never stored; only a bill's own message is kept,
on that bill, until it is paid. A bill closes itself when its payment message arrives.

- **View and add bills** (Settings, Bills, or "All bills" on the home card) lists every open bill. **Paid** or **Not a bill**
  removes it and deletes its message text. **Add a bill** takes a name, an amount and a due date and sets the same two reminders;
  it works even with message reading off.
- Tapping a bill notification or a Medha brief row opens that bill (`/?bill=<id>`): the original message, its links and Mark as paid.

### Video notes
**+, Video** records with the camera or picks a clip from the gallery: **up to 2 minutes and 100 MB** (mp4, webm, mov, 3gp, mkv). It plays in the note (seeking works), cards show a poster frame cut with ffmpeg, and you can share a video into the app. The agent pulls out the sound and transcribes it, describes a few evenly spaced frames, and stores one text ("Spoken: …", "On screen: …") that feeds search, Ask and enrichment. If the phone has no speech engine or no vision model, whichever half is possible is used; with neither the video is just kept. Videos count in Settings, Photos, voice & video and in System health storage, and are included in `hg_ui backup` and exports, so mind the size. Filter the feed with **Filters, Videos**.

### Photos, voice notes and sketches
Files are stored beside the database in `attachments/`; the agent transcribes and describes them on the phone and the text feeds
search, Ask and enrichment. It is never written into the note body unless you tap **Insert into note** (or the note is a voice
note with no text). Limits: image 25 MB, sketch 8 MB, audio 80 MB, 24 attachments per note. Optional per-device *live
captions* use the browser's speech service, which may send audio to the browser vendor, so they are off by default.
Photo and sketch cards load small cached thumbnails (Pillow, else ffmpeg, else the original). **Write a story from this photo**
offers styles (Fairy tale, Mystery, Funny, Heartfelt, Adventure, Sci-fi), length and language.

### Themes
**Settings, Appearance** has Light, Dark or Auto, plus **Note color** themes that change the feed (per device):
Colorful (default), Black and white, Slate, Midnight, Sunset, Forest, Ocean, **Cartoon** (pop colours, inked outlines, a hard
offset shadow and a small sticker in the card's footer corner) and **Material** (Material 3 tonal surfaces, flat, large radius).

### Trash, import and export
Deleting moves a note to **Trash** for 30 days (text, tags, tasks, reminders, enrichment and attachments kept; **Restore**
brings it back; calendar events are not re-created). **Settings, Your data**: export a `.zip` (notes.json, Markdown copies,
attachments) or import Google Keep Takeout, Quicksilver exports and `.md`/`.txt` files, with a preview, duplicate skipping and a
safety backup. Uploads over about 95 MB will not pass the Cloudflare tunnel; on the phone run `hg_ui import-keep <takeout.zip>`.
Automatic safety copies cover the database only; `hg_ui backup` includes attachments.

### Other things worth knowing
Your week (a Sunday digest), possible duplicates (you choose what to keep), task follow-through (week-old tasks raised, at most
three, each with one suggested move and Undo), System health (agent, engine in use, versions, queue, storage, backups), share and
export (Markdown, PDF via print, copy), and a page of everything you highlighted.

## Settings you can change in the app

Stored in the database; they take effect at once.

| Setting | Default | What it does |
|---|---|---|
| `enrich_min_words` | `6` | Notes shorter than this are not sent to the agent. Raise to skip quick scraps. |
| `summary_mode` | `long` | `always`, `long` or `never`: when a summary is written. |
| `summary_min_words` | `100` | In `long` mode, notes shorter than this are their own summary. |
| `brief_mode` | `ondemand` | `ondemand` (daily brief when you ask) or `auto`. |
| `default_note_type` | `text` | `text` or `checklist` for a new note. |
| `search_min_similarity` | `0.30` | How close a note must be to count as a search match. Raise toward 0.40 if unrelated notes appear; lower toward 0.20 if search feels strict. |
| `ask_min_similarity` | `0.20` | Looser on purpose for Ask: an extra excerpt is harmless, a missed one is fatal. |
| `notify_muted` | `0` | `1` mutes in-app notifications even if the browser permission is granted. |
| `followups` | `on` | Daily task follow-through (`on` or `off`). |
| `sms` | `off` | Bill reminders from messages (`on` or `off`). |

Per-device choices (kept in the browser, not the database): colour mode, **Note color** theme (`hg_note_theme`), connection
mode (`hg_conn_mode` remote or local, `hg_local_port` default 5230), whether the Tags menu is open (`hg_tags_open`), the
Reminders order (`hg_rem_sort`), and the first-run tour (`hg_tour`).

## Links into the app

| URL | Opens |
|---|---|
| `/?note=<id>` | That note (used by Medha brief rows and notifications) |
| `/?bill=<id>` | That bill |
| `/?new=text`, `/?new=voice`, `/?new=photo` | A new note of that kind (the app-icon shortcuts) |
| `/?ask=1` | Ask |
| `/?shared=<id>` | The note a share just created |

## Note lifecycle

```
raw ─► (agent enriches) ─► pending ─► (you tap ✓ Approve) ─► approved
Autosave while typing marks a never-enriched note "dirty"; closing the editor or Run AI makes it "force".
Editing an approved note re-runs the agent (small edits are just re-locked). ⟳ Redo forces it any time.
```

All AI output (title, summary, tags, tasks, relationships) lives in its own tables; your note body stays exactly as you wrote it.

## Code layout

`static/index.html` is a thin shell. The app is plain scripts sharing one global scope, loaded in filename order
(`static/js/00-util.js` to `99-boot.js`), and styles in `static/css/*.css` (`themes.css` holds the Cartoon and Material shapes).
Every script and stylesheet URL carries a build token (`?v=…`) the server fills in, so browsers never mix old and new files.

| Area | Files |
|---|---|
| Helpers, themes, offline store, network | `00-util`, `10-store` |
| Home strips (incl. bills), Ask, lists, graph | `20-home`, `30-ask`, `40-render`, `45-graph` |
| Note detail, operations, editor | `05-marks` (the text's colours and drawings), `50-detail`, `55-notes` (rename, patch), `60-editor`, `64-ink` |
| Live updates, media, settings | `65-realtime`, `70-media`, `72-attachments`, `74-settings` |
| Views, filters, share, insights, story | `76-views` (tags menu), `80-filters`, `82-share`, `84-insights`, `86-story` |
| Events, dashboard and settings screen, boot | `90-events`, `91-ui`, `92-pulse`, `99-boot` |

The server is the `server/` package, one module per area (importing registers routes; dependencies run one way,
`structure_test.py` checks). `core` (app, DB, SSE), `dbinit` (schema and migrations), `notes_common`/`routes_notes` (notes API,
incl. `user_title`), `marks` (colours and drawings in the text), `actions` (tasks, reminders), `bills` (list, add, paid, scan, forget), `home`, `dashboard`, `settings`,
`search`, `ask`, `story`, `attachments`, `importexport`, `trash`, `followups`, `insights`, `system`, `cli`.

## Tests and speed

```bash
python structure_test.py   python smoke_test.py    python feature_test.py   python e2e_test.py
python ui_polish_test.py   python ui_load_test.py  python bills_test.py     python followups_test.py
python media_test.py       python video_test.py       python retrieval_test.py  python queue_test.py   python migration_test.py   node boot_test.js
python offline_test.py       # written offline: arrives once, in order, whatever the server answers
python back_test.py          # the phone's Back button: one press, one layer
python marks_test.py   python ink_test.py   # colours and drawings: the rules, and the screen
python saved_inbox_test.py   # Saved from Medha: every choice creates exactly what it says, and can be undone
python3 tools/perf.py --url http://127.0.0.1:5230     # times every screen's request; flags anything over 250 ms
python3 tools/perf.py --seed 3000                     # builds a throwaway database of that size and times it
```

## Version history

| Version | Highlights |
|---|---|
| **1.6.1** | Ask sources are ordered by the % shown beside them; a video upload upgrades the database table itself if startup could not |
| **1.6.2** | The dashboard and Health say "Medha not reachable" when Medha is down instead of a stale "medha" |
| **1.6.3** | Service-worker cache bumped so the new status wording loads instead of the cached old script |
| **1.6.4** | Version kept in step with the agent (Now brief fix) |
| **1.6.5** | Version kept in step with the agent (longer Now brief) |
| **1.6.6** | Version kept in step with the agent (full Now brief) |
| **1.10.0** | **Colours and drawings in the text.** Select any part of a word, a word or a sentence, while writing or in an open note: five text colours beside the four highlighters. The pen button puts a drawing between two lines, at the cursor; tap it to change it. Both work offline, print, survive a backup and the agent's tidying, and neither starts the AI. Fixed on the way: highlighting a word that occurs twice always marked the first one; a word coloured in part was not found by search; highlights were lost when you accepted a tidied version; restoring a backup doubled photo-only notes; what you wrote offline was thrown away when the server answered "busy" or with an error while syncing, and waited for the next lost connection if you had closed the app; offline, the banner covered Back and Save; on a busy phone, closing one page could close the one you had just opened, and some Back presses did nothing; "Agent off" cut the app's name. The setting "Default highlight colour" is gone: it did nothing. The search index is rebuilt once, by itself. |
| **1.9.1** | Released with hg_agent 1.9.1 (ready for Medha 0.34 and 0.35; `hg_agent compare-search`). |
| **1.9.0** | **Older notes while you write.** Pause, and one line may name an older note about the same thing; tap to read it without leaving yours. Of 46 made-up drafts with such a note it showed the right one for 33, never a wrong one, and nothing for all 32 without. Also: the "Saved" banner no longer covers the words of a new note while you type, and the empty strip above the formatting bar is gone. |
| **1.8.1** | **Changed your mind?** says what it asks, and a change does nothing until you say Yes: before, a guess nobody had confirmed already stood at the top of both notes and was told to Ask. The number on the card counts everything that waits. |
| **1.8.0** | Search, Ask and related notes read Telugu by meaning: a question in English finds the note written in Telugu, and the other way round. In Ask, a note that matches by meaning alone counts by what its score means, not only when it beats the notes sharing a word. The search model's own cut-off is used until you move the slider in Settings. |
| **1.7.2** | Time words mean dates (`server/when.py`), in Ask and in the search box, in English and Telugu: "two weeks back", "last Monday", "in November", "5 to 10 December", "రెండు వారాల క్రితం". Ask shows the dates it took. "Last week" and "last month" are the calendar week and month; "past week" runs up to now. Nothing on a topic from then: Ask looks at other times and says so. |
| **1.7.1** | A review of everything since 1.6.9. Ask reads small words where they stand: "what is open?", "open tasks" and "what's pending?" list the open tasks exactly and at once, "latest notes on X" lists the newest first, and "open my fedora note" or "final exam notes" are plain searches. "Last year" is the calendar year. **Write from tags** (and the dashboard's "Write it up") works for tags with a space, a dot or Telugu in them. Telugu and hyphenated #tags are kept whole, ones already cut are repaired at start-up, and a link's #section is no longer a tag. Between midnight and 5:30 the app uses your date, not UTC's. |
| **1.7.0** | The dashboard is rebuilt: a thought from your notes with a question to ask, **Coming up** (bills and dated reminders once each, from the data), decisions, **Changed your mind?** (a new note that reverses an older one), the last 7 days, and the agent in one line. App colour: eight schemes for the whole app, pure black, three more card styles (Match app, Palm leaf, Index card), note fonts drawn for Telugu and English together (Anek, Tiro), four text sizes. The drawer is regrouped on one grid. Telugu words are kept whole in Ask (since 1.6.17 they were split at every vowel sign), and Telugu questions are recognised as find, pending or decision. Fixed: a plan offering a day already gone (accepting it made a reminder in the past), a dismissed theme coming back a minute later and counting every note ever, tags with spaces in Write from tags, a box inside the tag box, buttons covering buttons, ₹ grouping |
| **1.6.18** | Search reads what the agent says each note is about: its title and summary (searchable at once for notes already enriched), other words for the topic, and the full forms of the shorthand the note uses. A note written "fn.php excl cat frm home pg" is found by "wordpress category", and is still quoted in its own words. Shorthand in a question ("wp") is expanded from what your own notes taught, not from a built-in list |
| **1.6.17** | Ask understands the question: a misspelt word is corrected from your own notes and shorthand they use is expanded ("wp" also searches "wordpress"), shown as "Also searched for" with "Search only what I typed". The notes on the question show at once, each marked Strong match or Related by what it contains (no more rank-based %), and notes that contain none of it are left out. "Show my notes on…" and a few bare words list the notes with the passage that matched, without a model call; "Ask about these" and "Ask beyond my notes" (Chat) are one tap. Sources are numbered 1, 2, 3 in the order the answer cites them. "What did I decide…" reads the newest note first; "what's pending…" brings each note's open items. Follow-up questions work again (they failed before sending) |
| **1.6.16** | Simple formatting: a bar above the keyboard (bold, italic, heading, bullets, numbers, checkboxes, indent, outdent, quote) that writes Markdown; smart lists (Enter continues, an empty item steps out then ends the list, Tab / Shift+Tab nest). The note view renders numbered, nested and checkbox lists and keeps a line's Tab indent. The editor writes at the reading metrics (16px on a 24px line). Titles drop formatting marks |
| **1.6.15** | Material 3 type across the app: the phone's font everywhere (monospace only for code and ids), Material's type roles (title, body, label) with sentence case instead of capitals, weights no heavier than bold. Plus Jakarta removed (two font files fewer). `m3_test.py` audits every visible text on the main screens, light and dark |
| **1.6.14** | Notes read like a native notes app: the phone's own font (system-ui) at 16px on a 1.5 line, the note's colour edge to edge. The book serif (Lora) is a choice in Settings > Appearance > Note text, set before first paint |
| **1.6.13** | Released with hg_agent 1.6.13 (Write no longer fails on long notes) |
| **1.6.12** | Released with hg_agent 1.6.12 |
| **1.6.11** | Archive is filing, not editing: archive, unarchive, pin, hide, colour and the per-note switches no longer change a note's "last updated" (so an unarchived note returns to its place and is not re-processed); only the text, your title or text vs checklist count. Archived notes say so at the top with an Unarchive button, and their card's quick action is Unarchive |
| **1.6.10** | Released with hg_agent 1.6.10 (follow-ups go through review; brief-check traces each item) |
| **1.6.9** | Write from tags: in Ask → Write, pick tags (a term matches every tag containing it; Any or All) and draft one note from those notes on the phone's own model. Long tags shorten inside their card. The note id sits beside the tags, where it is seen |
| **1.6.8** | Released with hg_agent 1.6.8: found tasks keep their age and done state when a note is re-read |
| **1.6.7** | Photos are decoded already shrunk and the canvas is freed at once, so taking a picture needs far less memory |
| 1.6.0 | Video notes (record or pick up to 2 minutes; the agent transcribes the sound and describes a few frames); borderless writing canvas; tap anywhere to type; tag-confusion fix in task extraction |
| 1.5.x | Bills list and add, collapsible Tags, Reminders order, rename, Cartoon and Material themes, demo videos |
| 1.5.0 | All-bills list and add-a-bill; collapsible Tags; Reminders sorted latest first; rename any note; Cartoon theme rebuilt and a Material theme; About page and docs rebuilt; demo video |
| 1.4.x | Bill links open the bill; typing guard (autosave marks a note dirty, agent waits); Medha Now brief deep links (`/?note=`) |
| 1.4.0 | Bills from messages |
| 1.3.x | Dashboard that reads like a morning, swipe gestures, capture from anywhere, flicker-free refresh, redesigned Your week and System health |
