# How PeakCut is built

A map of the whole code, so you can find your way without reading every file first. Start with
[AGENTS.md](../AGENTS.md) for the rules; this page explains how the parts fit together. Diagrams are written in
Mermaid, which GitHub and most editors draw by themselves.

Written against commit `39c32a8`. If a name here no longer exists, the code has moved on: trust the code, and fix
this page.

## Contents

1. [The big picture](#the-big-picture)
2. [Starting up](#starting-up)
3. [Every request: the gate](#every-request-the-gate)
4. [A video becomes clips](#a-video-becomes-clips)
5. [Live recording](#live-recording)
6. [Posting](#posting)
7. [The AI](#the-ai)
8. [Speech to text](#speech-to-text)
9. [Where things are kept](#where-things-are-kept)
10. [Web routes](#web-routes)
11. [Background threads](#background-threads)
12. [Every module in one line](#every-module-in-one-line)
13. [Tests](#tests)
14. [Common changes, and where to make them](#common-changes-and-where-to-make-them)

## The big picture

One Python process (FastAPI on uvicorn) serves the pages and the API and runs all the background work on
threads. Nothing needs a separate worker or queue service. Heavy work is done by `ffmpeg` (cutting, captions,
recording) and `sherpa-onnx` (speech to text). The only outside services are the video sites, the AI service the
owner chose, and the social platforms clips are posted to.

```mermaid
flowchart LR
    subgraph Browser
        APP["web/index.html<br/>the whole app"]
        ADMIN["web/admin.html"]
        PUB["landing, auth, legal pages"]
    end

    subgraph Server["python -m studio.server"]
        GATE["Gate<br/>who is asking, limits, headers"]
        ROUTES["server.py routes"]
        JOBS["jobs.py<br/>fair queue and video pipeline"]
        LIVE["live.py<br/>recording sessions"]
        POST["posting.py<br/>post queue"]
        BRAIN["brain.py<br/>prompts"]
        AI["ai.py<br/>the only AI caller"]
        ASR["transcribe.py"]
        RENDER["render.py"]
        MEDIA["media.py"]
    end

    subgraph Disk["Data folder"]
        DB[("SQLite or PostgreSQL<br/>accounts, sessions, usage")]
        FILES["users/&lt;id&gt;/...<br/>job.json, clips, creators"]
    end

    subgraph Outside
        SITES["YouTube, Twitch, Kick"]
        LLM["AI service"]
        SOCIAL["YouTube, Instagram, TikTok"]
        GPU["optional asr_worker<br/>on a graphics card"]
    end

    APP -- "/api/*, polls /api/sync" --> GATE --> ROUTES
    ADMIN --> GATE
    PUB --> GATE
    ROUTES --> JOBS & LIVE & POST
    JOBS --> MEDIA & ASR & BRAIN & RENDER
    LIVE --> ASR & BRAIN & RENDER
    BRAIN --> AI --> LLM
    MEDIA -- yt-dlp --> SITES
    LIVE -- "ffmpeg, Twitch chat" --> SITES
    POST --> SOCIAL
    ASR -. "PEAKCUT_ASR_URL" .-> GPU
    ROUTES --> DB
    JOBS & LIVE & POST --> FILES
```

Two modes, both tested:

| | Sign-in off (default) | Sign-in on (`PEAKCUT_ACCOUNTS=1`) |
|---|---|---|
| Who is asking | Always the one built-in owner, `auth.local_user()` | The session cookie |
| Database | SQLite file `peakcut.db` in the data folder | SQLite, or PostgreSQL with `DATABASE_URL` |
| Extra protection | The page must be opened by the machine's own address (`_own_address`) | Email check, rate limits, admin area |

## Starting up

`server.main()` runs uvicorn; `_startup()` then brings everything up in this order:

```mermaid
flowchart TD
    A["config.py is imported<br/>reads .env, picks the data folder from storage.json,<br/>makes users/, models/, tmp/, fonts/"] --> B["db.init()<br/>create tables"]
    B --> C["delete half-finished uploads in tmp/uploads"]
    C --> D["render.install_fonts()"]
    D --> E["tools.missing()<br/>warn if ffmpeg is not found"]
    E --> F["fetch_model.ensure() on a thread<br/>English speech model, about 480 MB, once"]
    F --> G["jobs.start()<br/>load.start, load every job.json,<br/>requeue unfinished videos, start workers"]
    G --> H["live.start()<br/>resume or recover recordings,<br/>start the auto-record watcher"]
    H --> I["posting.start()<br/>post loop, view counts, alert loops"]
    I --> J["updates.start()<br/>look for a newer commit every minute"]
```

A restart loses nothing that matters: videos pick up from the last finished transcript block (`job["done_blocks"]`
and `words.json`), and interrupted recordings finish their clips from the buffer pieces still on disk
(`live.recover`). A post that was mid-upload is marked failed so the person can retry it.

## Every request: the gate

`server.Gate` is raw ASGI middleware that runs before every route. Routes never decide who the user is; they call
`ctx.uid()`.

```mermaid
flowchart TD
    R["Request"] --> M{"Changes something?<br/>not GET, HEAD, OPTIONS"}
    M -- yes --> X{"From PeakCut's own page?<br/>_from_here"}
    X -- no --> D403["403"]
    X -- yes --> SZ{"Body within the cap?<br/>256 KB, or the upload limit"}
    SZ -- no --> D413["413"]
    SZ -- yes --> WHO
    M -- no --> WHO
    WHO{"Sign-in on?"}
    WHO -- yes --> CK["user from the session cookie<br/>remembered in auth._sess"]
    WHO -- no --> OWN{"Opened by its own address?"}
    OWN -- no --> D403b["403"]
    OWN -- yes --> LOC["auth.local_user()"]
    CK --> ADM{"/admin or /api/admin?"}
    LOC --> ADM
    ADM -- "not an admin" --> D404["404, as if it did not exist"]
    ADM -- "ok" --> OPEN{"Signed in, or an open page?"}
    OPEN -- no --> D401["401, or redirect to /login"]
    OPEN -- yes --> UP["Uploads: verified email, free job slot,<br/>disk quota, checked before any bytes"]
    UP --> SET["ctx._uid set for this request"]
    SET --> ROUTE["Route runs"]
    ROUTE --> H["Headers added: CSP, nosniff, DENY frames,<br/>no-store on /api, HSTS on HTTPS, ETag to 304"]
```

`Compress` (gzip for text) wraps the gate. Videos and pictures pass through untouched so byte ranges keep working.

### How the page stays up to date

The page asks `/api/sync?v=<token>` every couple of seconds. The token is built from the user's counter in
`ctx.bump()` and the queue position. When nothing changed it answers `{"v": token}` from memory without reading a
file. **Any code that changes what a user sees must call `ctx.bump()`** (most do it through `jobs._set` or
`jobs.save`), or the page will not notice. `/api/status` is asked every 15 seconds for the slower things (AI set up,
ffmpeg found, updates, disk).

## A video becomes clips

A link or an uploaded file becomes a **job**. `jobs.create` writes `job.json`, then puts the job in the fair queue:
each user has their own line and the lines take turns, and re-making one clip skips ahead of whole videos. A worker
only starts a new video while `load.busy()` says the machine has room (processor, memory, disk).

`jobs._run_job` then takes one of two ways:

```mermaid
flowchart TD
    J["_run_job"] --> Q{"YouTube link,<br/>and the AI is Gemini?<br/>ai.can_watch"}
    Q -- yes --> W["brain.watch_clips<br/>Gemini watches the video from its link<br/>and returns the clips"]
    W -- "answered" --> C["_cut_watched, for each clip:<br/>_piece_again fetches only its stretch,<br/>transcribe that stretch for captions,<br/>hashtags, facecam, render_one"]
    W -- "failed: private, too long,<br/>model without video" --> T
    Q -- no --> T["The transcript way below:<br/>audio, full transcript,<br/>find_clips, render"]
    C --> F["_finish: status, bell, creator log"]
    T --> F
```

**Watching (YouTube with Gemini).** Gemini gets the link as a `fileData` part (`ai._gemini`) and picks the clips
itself from picture and sound (prompt `brain.WATCH` + `WATCH_RULES`). Nothing is downloaded until the clips are
known; each clip's stretch is then fetched cut at the exact time (`_piece_again`) and only that stretch is
transcribed, so captions still come from the local speech model. Videos longer than 45 minutes are watched at
low media resolution so they fit. A chosen part (`range_start`, `range_end`) is named in the prompt and enforced
on the answer. `job["transcript_from"]` is `"gemini"`. A restart in the middle starts the video over.

**The transcript way** (everything else: uploads, Twitch, Kick, other AI services, or when watching failed):

```mermaid
sequenceDiagram
    autonumber
    participant P as Page
    participant S as server.py
    participant Q as jobs fair queue
    participant W as jobs._run_job
    participant M as media.py
    participant T as transcribe.py
    participant B as brain.py and ai.py
    participant R as render.py
    participant PQ as posting.py

    P->>S: POST /api/jobs (link) or /api/upload/start, parts, finish (file)
    S->>S: check site allowed, slots, quota, options (clean_options)
    S->>Q: jobs.create, then enqueue
    Q->>W: a worker takes it when it is this user's turn and the machine has room
    W->>M: info, then audio only (whole video downloads in the background if under 40 min)
    W->>M: loudness per second
    opt YouTube link with a good transcript
        W->>M: youtube_words: borrow YouTube's transcript
    end
    loop every 10-minute block (one block if under 20 min)
        W->>T: transcribe this block, while the next one is already being transcribed
        W->>B: find_clips(words, loudness, quota for this block)
        B-->>W: clips with start, end, hook, title, description, score
        W->>W: drop clips inside ad breaks or static screens (if PEAKCUT_SKIP_STATIC)
        W->>W: hashtags.apply, facecam once if layout is gameplay
        W->>R: render_one on a render pool, 2 to 6 at a time
        W->>W: save words.json and done_blocks, so a restart carries on here
    end
    R->>R: fetch just this clip's piece if the video is long
    R->>B: fix_caption_words (English, or Hindi and Urdu in Roman letters)
    R-->>W: clipNN.mp4, .jpg, .ass, clipNN.json
    W->>PQ: on_clip_ready: auto-post if the creator says so
    W->>S: ctx.bump, the page picks it up on its next /api/sync
```

Things worth knowing:

- **Long videos** (over 40 minutes, `LONG_VIDEO`) are never downloaded whole: only the audio, then just each
  clip's stretch (`_fetch_piece`), with `media.find_offset` matching the sound to find exactly where the piece
  starts.
- **No AI key** still works: `brain.fallback_by_loudness` picks the loudest stretches with speech.
- **The AI is untrusted in both directions**: video text goes in through `brain._safe`, AI text comes out through
  `brain._text` and `brain._tidy` (clamped numbers, no links or @handles, firm lengths).
- **A clip that hangs** is given up after `PEAKCUT_CLIP_MINUTES` (default 15) so the video still finishes.
- **Re-making one clip** (`POST /api/jobs/{jid}/clips/{cid}/render`) puts a quick task on the queue; it reads the
  saved `words.json` and does not ask the AI again.

### Job states

```mermaid
stateDiagram-v2
    [*] --> queued: jobs.create
    queued --> running: a worker picks it up
    running --> done: every clip finished or gave up
    running --> error: an exception, saved to error.log
    running --> queued: server restarted, picked up again
    done --> [*]
    error --> [*]
```

Each clip inside a job goes `queued` → `rendering` → `done` or `error`. Its `version` goes up each time it is
re-made; version 1 is when posting and alerts hear about it. Live jobs (`kind: "live"`) also use `live` while
recording.

### Rendering

`render.render_clip` turns a time range into a 1080×1920 clip in one ffmpeg run:

- **Layouts** (`render.LAYOUTS`): `blur` (default, the frame with blurred fill above and below), `left`, `fit`,
  and `gameplay` (game fills the screen, the webcam box from `facecam.detect` sits in a corner).
- **Caption styles** (`render.STYLES`): `bounce` (default), `hype`, `clean`. Captions are an `.ass` subtitle file
  built word by word in `build_ass`; Pillow measures text with the bundled fonts so placement is exact.
- **Hook**: the big heading in a white rounded box, from the AI or the creator's own `hook_text`.
- It renders inside a short temporary folder and moves the result into place, because ffmpeg's caption filter
  cannot open paths over 260 characters on Windows.

## Live recording

A **creator** is a workspace: channels (one per platform), clip settings, posting rules and an activity log.
Pressing *Start recording* (or auto-record noticing the creator went live) starts a `live.Session`, which is also a
job, with `kind: "live"`.

```mermaid
flowchart LR
    subgraph Threads["One live.Session"]
        ING["_ingest<br/>ffmpeg writes 6-second pieces<br/>into a rolling buffer"]
        CHAT["_chat<br/>Twitch chat, read anonymously,<br/>counts different people per second"]
        AN["_analyze loop, every 2 s"]
    end
    ING --> SCAN["_scan_segments<br/>new pieces, audio to 16 kHz"]
    AN --> SCAN
    SCAN --> TR["_transcribe_step<br/>speech to text as it goes"]
    TR --> SPK["_watch_spikes<br/>sudden loudness or chat jump"]
    CHAT --> SPK
    TR --> TRIG["_triggers<br/>someone said clip it,<br/>or a phrase set in Setup"]
    SPK --> ASK
    TRIG --> ASK
    TIMER["every N minutes<br/>ai_every_min"] --> ASK
    ASK["_ask_ai on its own thread"] --> J1["judge 1: words only<br/>brain.judge_transcript"]
    J1 -- "found a moment" --> J2["judge 2: loudness and chat only<br/>brain.judge_signals"]
    J2 --> V{"both agree,<br/>or words judge very sure"}
    V -- yes --> ADD["_add_clip"]
    V -- no --> DROP["logged, no clip"]
    ADD --> RQ["jobs.submit_live<br/>its own worker, never behind a long video"]
    RQ --> REN["_render<br/>copy buffer pieces, _align to the transcript, render"]
    REN --> PST["posting.on_clip_ready"]
```

- Pressing **Clip now** (`POST /api/live/{jid}/clip`) goes through `clip_last` and `_manual_step`, no AI.
- **Stop** is instant on the page; clips already started still finish, then `cleanup()` empties the buffer.
- **Auto-record**: `live.watch_loop` checks every two minutes for creators set to auto-record who have gone live
  (`profiles.live_shared` asks each channel at most once however many people follow it).
- Limits: `PEAKCUT_MAX_LIVE`, `PEAKCUT_MAX_LIVE_PER_USER`, `PEAKCUT_MAX_LIVE_HOURS`.
- Gaming streams get extra help (game detection, facecam, ad-break skipping): see [GAMING.md](../GAMING.md).

## Posting

```mermaid
flowchart LR
    READY["clip ready<br/>jobs.on_clip_ready"] --> AUTO{"creator has autopost<br/>and accounts?"}
    AUTO -- yes --> ENQ["posting.enqueue<br/>_next_slot respects the gap<br/>and the daily cap per account"]
    MAN["POST /api/posts<br/>person queues it by hand"] --> ENQ
    ENQ --> FILE[("posts.json")]
    LOOP["posting._run, every 15 s"] --> FILE
    LOOP --> PAUSED{"user paused posting?"}
    PAUSED -- no --> UP["accounts.youtube_upload,<br/>instagram_upload, tiktok_upload"]
    UP --> MIRROR["status copied onto the clip card"]
    STATS["posting._stats<br/>view counts for 14 days"] --> FILE
```

Connected accounts and their tokens live in `users/<id>/accounts/`. The server's own app id and secret for each
platform come from `apps.json` (set in the dashboard) or `.env`. Instagram fetches the video itself, from a signed
one-hour link at `/pub/{token}.mp4`, so it needs a public address. One-time setup is in
[DEPLOY.md](../DEPLOY.md#connecting-youtube-instagram-and-tiktok).

## The AI

```mermaid
flowchart LR
    CALLERS["jobs, live, server<br/>(write post text, describe)"] --> BRAIN["brain.py<br/>prompts, schemas,<br/>_safe in, _tidy and _text out"]
    BRAIN --> ASK["brain.ask_ai<br/>each model in order,<br/>retries on rate limits"]
    ASK --> CALL["ai.call or ai.see<br/>returns (JSON, tokens in, tokens out)"]
    CALL --> G["_gemini"]
    CALL --> O["_openai<br/>openai, xai, groq, openrouter,<br/>ollama, custom"]
    CALL --> A["_anthropic"]
    CALL --> USE["usage.record<br/>one row per call"]
```

- Settings: `ai.json` in the data folder (saved from Settings → AI) wins over `PEAKCUT_AI_*` in `.env`. The key
  never goes back to the browser (`ai.public` shows only whether there is one).
- **Adding a provider**: one row in `ai.PROVIDERS`. If it speaks the OpenAI chat format that is all.
- Prompts and what they are for, all in `brain.py`:

| Function | Used for |
|---|---|
| `watch_clips` | Gemini watches a YouTube video from its link and picks the moments |
| `find_clips` | Picking moments from a block of a video's transcript and loudness |
| `judge_transcript`, `judge_signals` | The two live judges |
| `describe` | Hook, title and post text for a clip cut by hand |
| `post_text` | A fresh title, description and hashtags for a finished clip |
| `fix_caption_words`, `english_captions`, `translate_caption_words` | Caption clean-up, Roman letters for Hindi and Urdu, English captions for other languages |
| `look_for_facecam` | One frame to a vision model, when the webcam cannot be found by looking at the borders |

## Speech to text

```mermaid
flowchart TD
    CALL["transcribe.transcribe(audio, lang)"] --> CHUNK["_chunks: cut at the quietest point<br/>so no word is cut in half"]
    CHUNK --> WHERE{"PEAKCUT_ASR_URL set?"}
    WHERE -- no --> POOL["_pool(lang): copies of the model,<br/>made as needed, idle ones put away"]
    POOL --> SH["sherpa-onnx on this machine's processors"]
    WHERE -- yes --> REM["_decode_remote<br/>16-bit audio to asr_worker on a graphics card"]
    REM -- "that machine lacks the language" --> POOL
    SH --> WORDS["[{w, s, e}, ...] words with times"]
    REM --> WORDS
```

- One model per spoken language, listed in `fetch_model.MODELS`. English (Parakeet, about 480 MB) is fetched at
  first start; Arabic (about 107 MB) only when asked for. **Adding a language** is one row there.
- `asr_worker.py` is the tiny service for the graphics-card machine (`python -m studio.asr_worker`), see
  [DEPLOY.md](../DEPLOY.md#speech-to-text-on-a-graphics-card).
- YouTube links can borrow YouTube's own transcript for finding clips (`PEAKCUT_YT_TRANSCRIPT=1`); the words shown
  on screen still come from the local model, run on just that clip.

## Where things are kept

Everything lives in one data folder: `./data` by default, `PEAKCUT_DATA` to override, or moved from Settings →
Storage (written to `storage.json` next to the code and applied at the next start).

```text
data/
├── peakcut.db                  SQLite database (when DATABASE_URL is empty)
├── ai.json                     AI choice saved from the dashboard (key included)
├── apps.json                   the server's own YouTube / Instagram / TikTok app ids and secrets
├── posts.json                  the post queue and posted history, every user
├── models/                     speech models, one folder per language (PEAKCUT_MODELS to move)
├── fonts/                      caption fonts, copied from studio/fonts
├── tmp/                        uploads in progress, short render folders
└── users/<user id>/
    ├── jobs/<job id>/          a video not filed under a creator
    ├── creators/<creator id>/
    │   ├── creator.json        channels, clip settings, posting rules
    │   ├── log.jsonl           the activity log on the creator page
    │   ├── videos/<job id>/    videos added for this creator
    │   └── live/<job id>/      recordings
    └── accounts/               connected social accounts, settings.json (alerts, posting pause)
```

Inside one job folder:

```text
<job id>/
├── job.json        the job: source, options, status, stage, progress, clips[], ai{}
├── words.json      the transcript, [{w, s, e}, ...]
├── error.log       the traceback, when it failed
├── clips/
│   ├── thumb.jpg   the picture in the video list
│   ├── clip01.mp4  the clip
│   ├── clip01.jpg  its cover
│   ├── clip01.ass  its captions
│   └── clip01.json title, description, hashtags, hook, start, end, score: what posting reads
└── buffer/         (live only) the rolling 6-second pieces, emptied when the recording ends
```

`jobs.public(job)` is what the browser sees: it leaves out `dir`, `user`, `source_path` and `recover` (server paths
and the owner).

### Database tables (`studio/db.py`)

```mermaid
erDiagram
    users ||--o{ sessions : "signs in"
    users ||--o{ usage : "AI calls"
    users ||--o| email_ok : "address proven"
    users ||--o{ email_tokens : "verify or reset links"
    users ||--o{ notices : "the bell"
    users |o--o{ feedback : "bug reports, ideas"
    users {
        string id PK
        string email UK
        string name
        string password_hash "scrypt, empty for Google-only"
        string google_sub UK
        bool is_admin "set only by python -m studio.admin"
        bool disabled
        float created_at
        float last_seen
    }
    sessions {
        string token_hash PK "sha256 of the cookie"
        string user_id FK
        float expires_at
    }
    usage {
        int id PK
        string user_id FK
        float t
        int tokens_in
        int tokens_out
        string purpose
        string creator
    }
    email_ok {
        string user_id PK
        float verified_at
    }
    email_tokens {
        string token_hash PK "sha256 of the link token"
        string user_id FK
        string purpose "verify or reset"
        float expires_at
    }
    notices {
        int id PK
        string user_id FK
        string kind "live, clips, post, account, feedback"
        string ref "sent only once"
        float read_at
    }
    feedback {
        int id PK
        string kind "bug, idea, other"
        string status "new, seen, done"
    }
    admin_log {
        int id PK
        string admin_id
        string action
        string target_id
    }
```

The database holds only accounts and records. Videos, clips, creators and posts are files, so they move with the
data folder. Tables are created at start (`db.init`); there are no migrations.

## Web routes

All in `studio/server.py`. Everything under `/api`, `/media` and `/oauth` needs a user, except `/api/auth/*` and
`/api/public`. `/admin` and `/api/admin/*` answer 404 to anyone who is not an admin.

| Area | Routes |
|---|---|
| Pages | `GET /`, `/login`, `/signup`, `/reset`, `/privacy`, `/terms`, `/acceptable-use`, `/app/*` (one page, every view), `/admin/*`, `/healthz`, `/brand/*`, `/assets/*` |
| Sign-in | `POST /api/auth/signup`, `login`, `logout`, `forgot`, `reset`, `password`, `resend-verification`; `GET /api/auth/me`, `/auth/verify`, `/auth/google/start`, `/auth/google/callback` |
| Page state | `GET /api/public`, `/api/status` (every 15 s), `/api/sync` (every couple of seconds), `/api/overview` |
| Videos | `GET /api/preview`, `/api/jobs`, `/api/jobs/{jid}`; `POST /api/jobs` (link); `DELETE /api/jobs/{jid}` |
| Uploads | `POST /api/upload` (one go); `POST /api/upload/start` → `PUT /api/upload/{upid}/{n}` → `POST /api/upload/{upid}/finish`; `DELETE /api/upload/{upid}` |
| Clips | `POST .../clips/{cid}/render` (re-make), `PUT .../clips/{cid}/text` (save post text), `POST .../clips/{cid}/write` (AI writes new text); `DELETE .../clips/{cid}`; `POST /api/bulk/delete`; `GET /api/clips.zip`; `GET /media/{jid}/{name}` |
| Creators and live | `GET/POST /api/creators`, `PUT/DELETE /api/creators/{cid}`, `GET /api/creators/{cid}/avatar`, `GET /api/channel-preview`; `POST /api/creators/{cid}/live`, `/api/live/{jid}/stop`, `/api/live/{jid}/clip` |
| AI and speech | `GET/PUT /api/ai`, `POST /api/ai/models`, `POST /api/ai/test`, `GET /api/usage`; `GET /api/speech`, `POST/DELETE /api/speech/{lang}` |
| Posting | `GET /api/accounts`, `DELETE /api/accounts/{aid}`; `GET /oauth/{platform}/start`, `/callback`; `POST /api/posts`, `/api/posts/{pid}/{action}`; `GET /pub/{token}.mp4` (signed link for Instagram); `GET/PUT /api/apps`, `/api/youtube-cookies` |
| Settings | `GET/PUT /api/settings`, `POST /api/alerts/test`; `GET/PUT /api/storage`, `POST /api/storage/open`, `/api/storage/pick` (only for someone at the computer itself) |
| Bell and feedback | `GET /api/notifications`, `POST /api/notifications/read`, `POST /api/feedback`, `GET /api/me/photo` |
| Account | `POST /api/account/delete` |
| Admin | `GET /api/admin/overview`, `/api/admin/users/{uid}`, `/api/admin/feedback`, `/api/admin/email-preview`; `POST /api/admin/users/{uid}/disabled`, `/delete`, `/api/admin/feedback/{fid}`, `/api/admin/test-email` |

## Background threads

Everything runs in the one process. Threads that work for a user set it themselves with `ctx.as_user(...)` or
`ctx.set_uid(...)`; `ctx.bind(fn)` carries the user onto a pool thread.

| Thread | Started by | Does |
|---|---|---|
| `jobs._worker` × `PEAKCUT_JOB_WORKERS` | `jobs.start` | Whole videos from the fair queue, and quick tasks |
| `jobs._worker(quick_only=True)` | `jobs.start` | Only re-making single clips, so they never wait behind videos |
| `jobs._live_worker` | `jobs.start` | Live clip renders and buffer cleanup |
| render and "ahead" pools | `_run_job` | Clips of one video at once; transcribing the next block early |
| `load._watch` | `load.start` | Processor, memory and disk, every second |
| per `live.Session`: ingest, chat, analyze, AI check | `Session.start` | See [Live recording](#live-recording) |
| `live.watch_loop` | `live.start` | Auto-record, every two minutes |
| `posting._run`, `posting._stats` | `posting.start` | Posting when due; view counts |
| `alerts.digest_loop`, `alerts.keep_awake_loop` | `posting.start` | Daily phone digest; keeps Windows awake while recording or posting |
| `profiles.refresh` | when a creator needs it | Channel name, picture, followers, live state |
| `updates.start` | `_startup` | Looks for a newer commit every minute |
| `fetch_model.ensure` / `start` | `_startup`, Settings | Downloading speech models |

## Every module in one line

| Module | What it does |
|---|---|
| `server.py` | Routes, the `Gate`, `Compress`, startup |
| `config.py` | Every setting from the environment; the data folder; `user_dir(uid)` |
| `ctx.py` | Which user the code runs for (`uid`, `as_user`, `bind`), and `bump` for the page |
| `db.py` | The tables (SQLAlchemy core) |
| `auth.py` | Passwords (scrypt), sessions, email links, Google sign-in, `local_user` |
| `admin.py` | Admin numbers and actions; `python -m studio.admin grant/revoke/list` |
| `account.py` | Deleting a clip, a creator, an account; zip downloads |
| `accounts.py` | Connected social accounts, OAuth, uploads to YouTube, Instagram, TikTok, personal settings |
| `creators.py` | Creator workspaces: `creator.json`, the activity log |
| `jobs.py` | The fair queue, the video pipeline, rendering one clip, restart pick-up |
| `live.py` | Live sessions, auto-record, recovering after a restart |
| `posting.py` | The post queue, spacing and daily caps, view counts |
| `brain.py` | Every prompt and what is allowed in and out of the AI |
| `ai.py` | The AI providers, settings, errors in plain words |
| `usage.py` | AI calls and tokens, for the AI usage page and admin |
| `transcribe.py` | Speech to text, local or remote; model copies per language |
| `asr_worker.py` | The speech service for a second machine with a graphics card |
| `fetch_model.py` | The speech models and downloading them |
| `media.py` | yt-dlp downloads, YouTube transcripts, probing, audio, loudness |
| `render.py` | Layouts, caption styles, hook, one ffmpeg run per clip |
| `facecam.py` | Finding the webcam box in a gaming stream |
| `quality.py` | Finding ad breaks and static screens |
| `games.py` | Which game a stream is, and its tags |
| `hashtags.py` | Three to five hashtags without an AI |
| `roman.py` | Hindi and Urdu into Roman letters |
| `profiles.py` | A channel's name, picture, followers and live state |
| `load.py` | How busy the machine is; whether new work may start |
| `storage.py` | The data folder: size, moving it, opening it |
| `tools.py` | Finding ffmpeg and ffprobe, and explaining when they are missing |
| `notices.py` | The bell |
| `alerts.py` | Discord and Telegram messages |
| `mailer.py` | Account emails over SMTP |
| `feedback.py` | Bug reports and ideas, read in the admin dashboard |
| `updates.py` | Is there a newer PeakCut on GitHub |
| `safe.py` | `friendly(e)`: an error message with server paths taken out |

The pages in `web/` are plain HTML, CSS and JavaScript with no build step. `index.html` is the whole signed-in app:
one page that draws each view from the address (`/app`, `/app/videos`, `/app/usage`, `/app/settings/<tab>`,
`/app/creators/<id>/<tab>`), mapped in `ROUTES` and `pathFor`. It polls `/api/sync` and redraws what changed.

## Tests

```bash
python tests/run.py
```

Starts a throwaway server on port 8799 with an empty temporary data folder, sign-in on, nothing outside the machine
contacted (no AI key, no email, no Google), runs each `tests/test_*.py` listed in it, then deletes the folder. Some
tests talk to that server over HTTP (permissions, abuse, uploads); others import `studio` modules directly. Run it
before and after any change to `studio/`. To add a test, write `tests/test_<name>.py` and add a line to the `runs`
list in `tests/run.py`.

## Common changes, and where to make them

| You want to | Change |
|---|---|
| Add an AI provider | A row in `ai.PROVIDERS`; a function in `ai.py` only if it does not speak the OpenAI chat format |
| Add a spoken language | A row in `fetch_model.MODELS` |
| Change how clips are picked | The prompts in `brain.py` (`HEAD`, `RULES`, `find_clips`) |
| Add a caption style or layout | `render.STYLES` or `render.LAYOUTS`, and `geometry` / `_filter` for a layout |
| Add a clip option | `jobs.DEFAULTS` and `jobs.LIMITS` (checked in `clean_options`), and the page in `web/index.html` |
| Add a setting | `config.py`, and a line in `.env.example` |
| Add a known game | `games.py` |
| Add a route | `server.py`; get the user from `ctx.uid()`, call `ctx.bump()` if the page should change |
| Add a table | `db.py` (created at start; no migrations, so a new column on an old database needs care) |
| Add a posting platform | `accounts.py` (connect and upload) and `posting._post` |
