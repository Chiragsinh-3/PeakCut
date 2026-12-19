# How PeakCut is built

A map of the whole code, so you can find your way without reading every file first. Start with
[AGENTS.md](../AGENTS.md) for the rules; this page explains how the parts fit together. Diagrams are written in
Mermaid, which GitHub and most editors draw by themselves.

Written against commit `d271d9d` (GitHub's update of December 2026, with Gemini watching YouTube links). If a name
here no longer exists, the code has moved on: trust the code, and fix this page.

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
threads. Nothing else is needed; a server may add the optional **recorder service** (`python -m studio.recorder`), so
live recordings survive an update of the app. Heavy work is done by `ffmpeg` (cutting, captions, recording) and
`sherpa-onnx` (speech to text). The outside services are the video sites, the AI service the owner chose (a working
key is required), the social platforms clips are posted to, and free public pages read for the Streamers, Rising
now and Campaigns sections.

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
        POST["posting.py<br/>post queue, schedule"]
        BRAIN["brain.py<br/>prompts"]
        AI["ai.py<br/>the only AI caller"]
        ASR["transcribe.py"]
        RENDER["render.py, templates.py,<br/>split.py, facecam.py"]
        MEDIA["media.py"]
        FIND["discover.py, rising.py,<br/>campaigns.py"]
        CAP["capture.py<br/>runs the recording ffmpeg"]
    end

    subgraph Disk["Data folder"]
        DB[("SQLite or PostgreSQL<br/>accounts, sessions, usage")]
        FILES["users/&lt;id&gt;/...<br/>job.json, clips, creators,<br/>templates, campaigns"]
    end

    subgraph Outside
        SITES["YouTube, Twitch, Kick"]
        LLM["AI service"]
        SOCIAL["YouTube, Instagram, TikTok"]
        PUBLIC["public pages: Twitch and Kick lists,<br/>YouTube feeds, Content Rewards"]
        GPU["optional asr_worker<br/>on a graphics card"]
        REC["optional recorder service<br/>PEAKCUT_RECORDER=1"]
    end

    APP -- "/api/*, polls /api/sync" --> GATE --> ROUTES
    ADMIN --> GATE
    PUB --> GATE
    ROUTES --> JOBS & LIVE & POST & FIND
    JOBS --> MEDIA & ASR & BRAIN & RENDER
    LIVE --> ASR & BRAIN & RENDER & CAP
    BRAIN --> AI --> LLM
    MEDIA -- yt-dlp --> SITES
    CAP -- "ffmpeg, through the adskip relay" --> SITES
    CAP -. "jobs written to DATA/recorder" .-> REC
    LIVE -- "Twitch and Kick chat" --> SITES
    FIND --> PUBLIC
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
    B --> B2["_tell_release on a thread<br/>one bell notice per account about a new release<br/>(PEAKCUT_RELEASE_NOTICE)"]
    B2 --> C["delete half-finished uploads in tmp/uploads"]
    C --> D["render.install_fonts()"]
    D --> E["tools.missing()<br/>warn if ffmpeg is not found"]
    E --> F["fetch_model.ensure() on a thread<br/>English speech model, about 480 MB, once"]
    F --> G["jobs.start()<br/>load.start, load every job.json,<br/>requeue unfinished videos, start workers,<br/>housekeeping every 6 hours"]
    G --> H["live.start()<br/>carry on recordings whose ffmpeg is still running,<br/>recover the rest, start the auto-record watcher"]
    H --> I["posting.start()<br/>post loop, view counts, YouTube processing,<br/>alert loops"]
    I --> J["updates.note_version, updates.start()<br/>look for a newer commit every minute"]
    J --> K["discover.warm_up()<br/>famous streamers and live gaming lists,<br/>ready before anyone opens Home"]
```

A restart loses nothing that matters: videos pick up from the last finished transcript block (`job["done_blocks"]`
and `words.json`); a recording whose ffmpeg kept running (in the recorder service, or still alive on this machine)
carries on with the same clock and transcript (`_resume_recordings`), and others finish their clips from the buffer
pieces still on disk (`live.recover`). A post that was mid-upload is marked failed so the person can retry it. A video
watched by Gemini that was cut short starts over.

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

A link or an uploaded file becomes a **job**. Nothing starts without a working AI key: `brain.require_ai` refuses
with what to do (there is no loudness-only fallback any more). `jobs.create` writes `job.json`, picks the clips' look
(`templates.pick`: the template chosen for this video, else the streamer's, else the account's default), then puts
the job in the fair queue: each user has their own line and the lines take turns, and re-making one clip skips ahead
of whole videos. A worker only starts a new video while `load.busy()` says the machine has room (processor, memory,
disk).

`jobs._run_job` then takes one of two ways:

```mermaid
flowchart TD
    J["_run_job"] --> Q{"YouTube link, the AI is Gemini,<br/>not Clip anyway, not resuming?<br/>ai.can_watch"}
    Q -- yes --> W["brain.watch_clips<br/>Gemini watches the video from its link<br/>and returns the clips"]
    W -- "answered" --> C["_cut_watched, for each clip:<br/>_piece_again fetches only its stretch,<br/>transcribe that stretch for captions,<br/>hashtags, facecam, render_one"]
    W -- "failed: private, too long,<br/>model without video, quota" --> T
    Q -- no --> T["The transcript way below:<br/>audio, full transcript,<br/>find_clips, render"]
    C --> F["_finish: status, bell, creator log,<br/>then slim (only with PEAKCUT_TIDY=1)"]
    T --> F
```

**Watching (YouTube with Gemini).** Gemini gets the link as a `fileData` part (`ai._gemini`) and picks the clips
itself from picture and sound (prompt `brain.WATCH` + `WATCH_RULES`). Nothing is downloaded until the clips are
known; each clip's stretch is then fetched cut at the exact time (`_piece_again`) and only that stretch is
transcribed, so captions still come from the local speech model. Videos longer than 45 minutes are watched at
low media resolution so they fit. A chosen part (`range_start`, `range_end`) is named in the prompt and enforced
on the answer. `job["transcript_from"]` is `"gemini"`. A restart in the middle starts the video over. On the free
Gemini tier this costs one request per video to watch, plus the small requests each clip makes (listening, caption
fixes); a free key allows 20 requests a day per model.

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
    opt Gemini, and PEAKCUT_LISTEN on (the default)
        R->>B: listen: the AI hears the clip's sound for the exact cut and the captions
    end
    R->>B: fix_caption_words, and translate_captions when the caption language differs
    R-->>W: clipNN.mp4, .jpg, .ass, clipNN.json
    W->>PQ: on_clip_ready: auto-post if the creator says so
    W->>S: ctx.bump, the page picks it up on its next /api/sync
```

Things worth knowing:

- **Long videos** (over 40 minutes, `LONG_VIDEO`) are never downloaded whole: only the audio, then just each
  clip's stretch (`_fetch_piece`), with `media.find_offset` matching the sound to find exactly where the piece
  starts.
- **A working AI key is required** (`brain.require_ai`, checked before a video or recording starts). If the AI
  failed lately, one tiny test request is made first.
- **The AI hears each decided clip** (Gemini only, `brain.listen` with `ai.hear`): the exact cut and the captions
  come from the sound itself; with any other service the local transcript is used as it is.
- **Caption language** (`options["cap_lang"]`, or a streamer's `cap_lang`): captions are translated line by line in
  time (`brain.translate_captions`); YouTube's own English captions are borrowed when it has them
  (`_english_part`, `words_en.json`).
- **The AI is untrusted in both directions**: video text goes in through `brain._safe`, AI text comes out through
  `brain._text` and `brain._tidy` (clamped numbers, no links or @handles, firm lengths).
- **A clip that hangs** is given up after `PEAKCUT_CLIP_MINUTES` (default 15) so the video still finishes.
- **Re-making one clip** (`POST /api/jobs/{jid}/clips/{cid}/render`) puts a quick task on the queue; it reads the
  saved `words.json` and does not ask the AI again. `.../copy` makes a second version of a clip.
- **Cancel** (`POST /api/jobs/{jid}/cancel`, `jobs.cancel`): clips not yet made become `dropped`, the job ends as an
  error "Cancelled".
- **Clip anyway** (`POST /api/jobs/{jid}/clip-anyway`): a video where nothing was found is read again from its saved
  `words.json` and the AI must return the best moments there are. Its source is kept a few days for this
  (`empty_since`).
- **Tidying** (`PEAKCUT_TIDY=1`, off by default): `slim` deletes a finished video's whole file and keeps each clip's
  own stretch; `housekeep` runs every 6 hours for old videos and recordings.

### Job states

```mermaid
stateDiagram-v2
    [*] --> queued: jobs.create
    queued --> running: a worker picks it up
    running --> done: every clip finished or gave up
    running --> error: an exception, saved to error.log
    queued --> error: cancelled
    running --> error: cancelled, clips not made are dropped
    running --> queued: server restarted, picked up again
    done --> queued: Clip anyway
    done --> [*]
    error --> [*]
```

Each clip inside a job goes `queued` → `rendering` → `done` or `error`, or `dropped` (cancelled, or left out by the
live review). Its `version` goes up each time it is re-made; version 1 is when posting and alerts hear about it.
Live jobs (`kind: "live"`) also use `live` while recording.

### Rendering

`render.render_clip` turns a time range into a 1080×1920 clip in one ffmpeg run:

- **Templates** (`templates.py`, the Styles page): one template is one choice of caption style, font, colours, size
  and place, heading, and layout. Ten ready-made ones (`templates.BUILTIN`: Bounce, Hype, Clean, Box, Fill, One
  word, Minimal, Full screen, Podcast split, Cam on top) can only be copied; each account keeps its own in
  `templates.json`. A clip keeps a copy of its template's look (`clip["look"]`), so changing a template later does
  not change clips already made.
- **Layouts** (`render.LAYOUTS`): `blur` (default, the frame with blurred fill above and below), `zoom`, `crop`,
  `left`, `right`, `fit`, `split`, `gameplay` (game fills the screen, the streamer's cam in a box) and `podcast`
  (`split.py`: two people stacked, one full screen, switching with the camera cuts).
- **The streamer's cam** (`facecam.py`): found by a face that stays in one place (OpenCV's YuNet model, when OpenCV
  is installed), by the borders of the cam box, or by asking a vision model (`find_ai`).
  In an edited video the cam moves: a clip can then have its own box per part (`clip["cam_parts"]`, found on this
  machine by `facecam.parts` when the clip is first made, changed on the Studio's Webcam row, saved through the re-make route).
- **Caption styles** (`render.STYLES`): `bounce` (default), `hype`, `clean`, with the bundled fonts in
  `studio/fonts` and emoji pictures in `studio/emoji`. Captions are an `.ass` subtitle file built word by word in
  `build_ass`; Pillow measures text so placement is exact.
- **Hook**: the big heading, in sentence case, from the AI or the creator's own `hook_text`.
- **Quality** follows the style (`options["quality"]` up to 2160): styles that zoom in fetch more than 1080p.
- It renders inside a short temporary folder and moves the result into place, because ffmpeg's caption filter
  cannot open paths over 260 characters on Windows.

## Live recording

A **creator** is a workspace: channels (one per platform), clip settings, posting rules and an activity log.
Pressing *Start recording* (or auto-record noticing the creator went live) starts a `live.Session`, which is also a
job, with `kind: "live"`.

```mermaid
flowchart LR
    subgraph Threads["One live.Session"]
        ING["_ingest<br/>ffmpeg (capture.py) writes pieces<br/>into a rolling buffer"]
        CHAT["_chat, _kick_chat<br/>Twitch or Kick chat, read anonymously,<br/>counts different people per second"]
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

- **Where ffmpeg runs** (`capture.py`): on this machine by default; with `PEAKCUT_RECORDER=1` in the recorder
  service (`python -m studio.recorder`, the `recorder` service in `docker-compose.yml`), which runs the commands
  the app writes into `DATA/recorder/<job>.json`, so updating the app never cuts a recording.
- **Twitch ads** (`adskip.py`): ffmpeg reads the stream's playlist through a small relay on 127.0.0.1 that leaves
  out the pieces Twitch labels as ads, so recordings carry on past the opening ad.
- **Buffered quality review** (the streamer's `live_review` setting, off by default): instead of the two judges,
  each batch is looked over with pictures and words (`brain.review_buffer`, pictures from `review.py`), then the
  one moment picked is checked closely (`brain.check_buffer_clip`). A clip is made only when both approve.
- Pressing **Clip now** (`POST /api/live/{jid}/clip`) goes through `clip_last` and `_manual_step`, no AI.
- **Stop** is instant on the page; clips already started still finish, then `cleanup()` empties the buffer.
- **Streamers page** (`discover.py`): who is live on Twitch and Kick right now, famous streamers, a search; *Start
  clipping live* or save a streamer to auto-record. Answers are shared by everyone for a minute or two.
- **Auto-record**: `live.watch_loop` checks every two minutes for creators set to auto-record who have gone live
  (`profiles.live_shared` asks each channel at most once however many people follow it).
- Limits: `PEAKCUT_MAX_LIVE`, `PEAKCUT_MAX_LIVE_PER_USER`, `PEAKCUT_MAX_LIVE_HOURS`.
- Gaming streams get extra help (game detection, facecam, ad-break skipping): see [GAMING.md](../GAMING.md).

## Posting

```mermaid
flowchart LR
    READY["clip ready<br/>posting.on_clip_ready"] --> CAMP{"made for a campaign<br/>with auto-post on?"}
    CAMP -- yes --> SCORE{"score at least<br/>the campaign's minimum?"}
    SCORE -- yes --> ENQ
    CAMP -- no --> AUTO{"streamer has autopost<br/>and accounts?"}
    AUTO -- yes --> ENQ["posting.enqueue<br/>_next_slot respects the gap<br/>and the daily cap per account"]
    MAN["POST /api/posts<br/>person queues it by hand"] --> ENQ
    MOVE["Schedule page<br/>POST /api/posts/{pid}/move"] --> FILE
    ENQ --> FILE[("posts.json")]
    LOOP["posting._run, every 15 s"] --> FILE
    LOOP --> PAUSED{"user paused posting?"}
    PAUSED -- no --> UP["accounts.youtube_upload,<br/>instagram_upload, tiktok_upload"]
    UP --> PROC["posting._processing, every 20 s<br/>a YouTube upload becomes posted<br/>once YouTube has processed it"]
    UP --> MIRROR["status copied onto the clip card"]
    STATS["posting._stats<br/>view counts for 14 days"] --> FILE
```

**Campaigns** (`campaigns.py` and the Campaigns page): paid clipping campaigns, read from Content Rewards' public
page at most every 30 minutes for everyone. A person adds one to *My campaigns* (kept in
`creators/_campaigns/campaigns.json`) with its logo, hashtags and rules, and picks it for a streamer or a video; its
clips then follow those rules and may post by themselves. **Rising now** (`rising.py`, on Home): your streamers'
newest YouTube videos gaining views fastest, from each channel's public feed.

Connected accounts and their tokens live in `users/<id>/accounts/`. The server's own app id and secret for each
platform come from `apps.json` (set in the dashboard) or `.env`. Instagram fetches the video itself, from a signed
one-hour link at `/pub/{token}.mp4`, so it needs a public address. One-time setup is in
[DEPLOY.md](../DEPLOY.md#connecting-youtube-instagram-and-tiktok).

## The AI

```mermaid
flowchart LR
    CALLERS["jobs, live, server<br/>(write post text, describe)"] --> BRAIN["brain.py<br/>prompts, schemas,<br/>_safe in, _tidy and _text out"]
    BRAIN --> ASK["brain.ask_ai<br/>each model in order,<br/>retries on rate limits"]
    ASK --> CALL["ai.call: words, pictures,<br/>or a YouTube link to watch (Gemini)"]
    ASK --> HEAR["ai.hear: a stretch of sound<br/>(Gemini only)"]
    BRAIN --> WT["ai.word_times<br/>Gemini speech-to-text timings"]
    CALL --> G["_gemini"]
    HEAR --> G
    CALL --> O["_openai<br/>openai, xai, groq, openrouter, deepseek, mistral,<br/>together, fireworks, cerebras, nvidia, moonshot,<br/>qwen, lmstudio, ollama, custom"]
    CALL --> A["_anthropic"]
    ASK --> USE["usage.record<br/>one row per call"]
```

- Settings: `ai.json` in the data folder (saved from the AI page) wins over `PEAKCUT_AI_*` in `.env`. The key never
  goes back to the browser (`ai.public` shows only whether there is one). For Gemini, only models the key can use
  are listed.
- **A working key is required**: `brain.require_ai` before anything starts; `ai.problem` remembers the last failure.
- **Gemini only**: watching a YouTube link (`ai.can_watch`), hearing a clip's sound (`ai.can_hear`; extra models in
  `PEAKCUT_AI_AUDIO_MODELS`), word timings (`PEAKCUT_AI_TIMING_MODEL`), and cheaper models for small jobs
  (`PEAKCUT_AI_FIX_MODELS`, `PEAKCUT_AI_FIX_THINKING`). Every other service gets the local transcript as it is.
- **AI on this machine** (Ollama, LM Studio): calls wait for a free slot (`PEAKCUT_LOCAL_AI_SLOTS`) instead of
  timing out; models that think before answering are read correctly.
- **Adding a provider**: one row in `ai.PROVIDERS`. If it speaks the OpenAI chat format that is all.
- Prompts and what they are for, all in `brain.py`:

| Function | Used for |
|---|---|
| `watch_clips` | Gemini watches a YouTube video from its link and picks the moments |
| `find_clips` | Picking moments from a block of a video's transcript and loudness |
| `listen`, `fix_heard`, `word_times` | The AI hears a decided clip: exact cut, captions and word times from the sound |
| `judge_transcript`, `judge_signals` | The live judges |
| `review_buffer`, `check_buffer_clip` | The buffered quality review of a recording: a batch, then the moment picked |
| `describe` | Hook, title and post text for a clip cut by hand |
| `post_text` | A fresh title, description and hashtags for a finished clip |
| `fix_caption_words`, `english_captions`, `translate_captions`, `translate_caption_words` | Caption clean-up, Roman letters for Hindi and Urdu, captions in another language |
| `look_for_facecam` | One frame to a vision model, when the cam cannot be found any other way |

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
├── render.json                 graphics card chosen in Settings, Video card (NVIDIA until changed)
├── apps.json                   the server's own YouTube / Instagram / TikTok app ids and secrets
├── posts.json                  the post queue and posted history, every user
├── link.key                    signs the one-hour video links Instagram fetches
├── update.json, version.json   automatic updates on or off; the version last started (for "What's new")
├── peakcut.log                 the server's output when started from the PeakCut icon
├── recorder/                   recording commands for the recorder service (PEAKCUT_RECORDER=1)
├── models/                     speech models, one folder per language (PEAKCUT_MODELS to move)
├── fonts/                      caption fonts, copied from studio/fonts
├── tmp/                        uploads in progress, short render folders
└── users/<user id>/
    ├── jobs/<job id>/          a video not filed under a creator
    ├── templates.json          this account's own styles, and which one is the default
    ├── style-sample*.*         the preview video on the Styles page
    ├── creators/<creator id>/
    │   ├── creator.json        channels, clip settings, posting rules, campaign, caption language
    │   ├── log.jsonl           the activity log on the creator page
    │   ├── videos/<job id>/    videos added for this creator
    │   └── live/<job id>/      recordings
    ├── creators/_campaigns/    My campaigns: campaigns.json and their logos
    └── accounts/               connected social accounts, settings.json (alerts, posting pause)
```

Inside one job folder:

```text
<job id>/
├── job.json        the job: source, options, status, stage, progress, clips[], ai{}
├── words.json      the transcript, [{w, s, e}, ...]; for a watched video, only the clips' own stretches
├── words_en.json   YouTube's English captions, for a video in another language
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
| Pages | `GET /`, `/login`, `/signup`, `/reset`, `/privacy`, `/terms`, `/acceptable-use`, `/data-deletion`, `/whats-new`, `/app/*` (one page, every view), `/admin/*`, `/healthz`, `/brand/*`, `/assets/*`, `/fonts/*`, `/favicon.ico`, `/robots.txt`, `/sitemap.xml` |
| Sign-in | `POST /api/auth/signup`, `login`, `logout`, `forgot`, `reset`, `password`, `resend-verification`; `GET /api/auth/me`, `/auth/verify`, `/auth/google/start`, `/auth/google/callback` |
| Page state | `GET /api/public`, `/api/status` (every 15 s), `/api/sync` (every couple of seconds), `/api/overview` |
| Videos | `GET /api/preview`, `/api/jobs`, `/api/jobs/{jid}`; `POST /api/jobs` (link); `POST /api/jobs/{jid}/cancel`, `/clip-anyway`; `DELETE /api/jobs/{jid}` |
| Uploads | `POST /api/upload` (one go); `POST /api/upload/start` → `PUT /api/upload/{upid}/{n}` → `POST /api/upload/{upid}/finish`; `DELETE /api/upload/{upid}` |
| Clips | `POST .../clips/{cid}/render` (re-make), `.../copy` (a second version), `PUT .../clips/{cid}/text` (save post text), `POST .../clips/{cid}/write` (AI writes new text), `GET .../clips/{cid}/source.mp4` (the original video) and `.../words` (what is said), both for the Studio's webcam editing, `GET .../clips/{cid}/frame.jpg` and `POST .../clips/{cid}/cam/find` (the webcam part by part); `DELETE .../clips/{cid}`; `POST /api/bulk/delete`; `GET /api/clips.zip`; `GET /media/{jid}/{name}` |
| Streamers and live | `GET/POST /api/creators`, `PUT/DELETE /api/creators/{cid}`, `GET /api/creators/{cid}/avatar`, `POST .../cam/find`, `GET .../cam-frame.jpg`, `GET /api/channel-preview`; `POST /api/creators/{cid}/live`, `/api/live/{jid}/stop`, `/api/live/{jid}/clip` |
| Streamers page and Home | `GET /api/discover/live`, `/famous`, `/search`, `/gta`, `/img`; `POST /api/discover/follow`; `GET /api/rising` |
| Campaigns | `GET /api/campaigns`, `/api/campaigns/{camp}`; `GET/POST /api/my-campaigns`, `PUT/DELETE /api/my-campaigns/{key}` and its `/logo` (`GET/POST/DELETE`, `POST .../logo/brand`); the same under `/api/creators/{cid}/campaigns/{key}` for one streamer |
| Styles | `GET/POST /api/templates`, `PUT/DELETE /api/templates/{tid}`, `POST /api/templates/{tid}/default`; preview: `GET /api/templates/sample.{ext}`, `POST /api/templates/sample/cam`, `GET /api/templates/videos`, `POST /api/templates/videos/{jid}`, `GET .../thumb.jpg`; channel logo: `GET /api/mark` 
| AI and speech | `GET/PUT /api/ai`, `DELETE /api/ai/key`, `POST /api/ai/models`, `POST /api/ai/test`, `GET /api/usage`; `GET /api/speech`, `POST/DELETE /api/speech/{lang}` |
| Posting | `GET /api/accounts`, `DELETE /api/accounts/{aid}`; `GET /oauth/{platform}/start`, `/callback`; `POST /api/posts`, `/api/posts/{pid}/{action}`, `/api/posts/{pid}/move`; `GET /api/schedule`; `GET /pub/{token}.mp4` (signed link for Instagram); `GET/PUT /api/apps`; `POST /webhooks/meta/deauthorize`, `/webhooks/meta/data-deletion` |
| Settings and app | `GET/PUT /api/settings`, `POST /api/alerts/test`; `GET/PUT /api/storage`, `POST /api/storage/open`, `/api/storage/pick` (only for someone at the computer itself); `GET /api/update`, `PUT /api/update/auto`, `POST /api/update/install`; `POST /api/app/shortcut`, `/api/app/quit` |
| Bell and feedback | `GET /api/notifications`, `POST /api/notifications/read`, `POST /api/feedback`, `POST /api/rating`, `/api/rating/{fid}`, `GET /api/me/photo` |
| Account | `POST /api/account/delete` |
| Admin | `GET /api/admin/overview`, `/api/admin/users`, `/api/admin/users/{uid}`, `/api/admin/feedback`, `/api/admin/email-preview`; `POST /api/admin/users/{uid}/disabled`, `/delete`, `/api/admin/feedback/{fid}`, `/seen`, `/remove`, `/api/admin/test-email` |

## Background threads

Everything runs in the one process. Threads that work for a user set it themselves with `ctx.as_user(...)` or
`ctx.set_uid(...)`; `ctx.bind(fn)` carries the user onto a pool thread.

| Thread | Started by | Does |
|---|---|---|
| `jobs._worker` × `PEAKCUT_JOB_WORKERS` | `jobs.start` | Whole videos from the fair queue, and quick tasks |
| `jobs._worker(quick_only=True)` | `jobs.start` | Only re-making single clips, so they never wait behind videos |
| `jobs._live_worker` × `PEAKCUT_LIVE_RENDER_WORKERS` | `jobs.start` | Live clip renders and buffer cleanup |
| `jobs._housekeeping_loop` | `jobs.start` | Every 6 hours: frees disk from old videos and recordings (with `PEAKCUT_TIDY=1`) |
| render and "ahead" pools | `_run_job`, `_cut_watched` | Clips of one video at once; transcribing the next block early |
| `load._watch` | `load.start` | Processor, memory and disk, every second |
| per `live.Session`: ingest, chat (Twitch or Kick), analyze, AI check | `Session.start` | See [Live recording](#live-recording) |
| `live._resume_recordings` | `live.start` | Carries on recordings whose ffmpeg outlived a restart |
| `live.watch_loop` | `live.start` | Auto-record, every two minutes |
| `adskip` relay | the first Twitch recording | Hands ffmpeg the stream's playlist without the ad pieces |
| `posting._run`, `posting._stats`, `posting._processing` | `posting.start` | Posting when due; view counts; YouTube uploads still processing |
| `alerts.digest_loop`, `alerts.keep_awake_loop` | `posting.start` | Daily phone digest; keeps Windows awake while recording or posting |
| `profiles.refresh` | when a creator needs it | Channel name, picture, followers, live state |
| `updates.start` | `_startup` | Looks for a newer commit every minute; updates itself when automatic updates are on and nothing is running |
| `discover.warm_up`, `_tell_release` | `_startup` | Fills the Streamers lists early; one bell notice about a new release |
| `fetch_model.ensure` / `start` | `_startup`, Settings | Downloading speech models |

The recorder service (`python -m studio.recorder`) is a separate process, only with `PEAKCUT_RECORDER=1`.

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
| `live.py` | Live sessions, auto-record, the buffered review, carrying on or recovering after a restart |
| `capture.py` | Runs the recording ffmpeg, here or in the recorder service |
| `recorder.py` | The recorder service: runs recording ffmpegs apart from the app (`PEAKCUT_RECORDER=1`) |
| `adskip.py` | The relay that leaves Twitch ad pieces out of recordings |
| `review.py` | Contact sheets of frames from the live buffer, for the buffered review |
| `posting.py` | The post queue, spacing and daily caps, campaign auto-post, the Schedule, view counts |
| `templates.py` | Styles: ready-made and own templates, the default, the preview video |
| `split.py` | The podcast layout: who is on screen, shot by shot |
| `discover.py` | The Streamers page: live now on Twitch and Kick, famous streamers, search |
| `rising.py` | Rising now: your streamers' fastest-growing new YouTube videos |
| `campaigns.py` | Paid clipping campaigns, read from Content Rewards' public page |
| `launch.py`, `shortcut.py` | Open PeakCut like an app; the desktop and Start menu icon |
| `brain.py` | Every prompt and what is allowed in and out of the AI |
| `ai.py` | The AI providers, settings, errors in plain words |
| `usage.py` | AI calls and tokens, for the AI usage page and admin |
| `transcribe.py` | Speech to text, local or remote; model copies per language |
| `asr_worker.py` | The speech service for a second machine with a graphics card |
| `fetch_model.py` | The speech models and downloading them |
| `media.py` | yt-dlp downloads, YouTube transcripts, probing, audio, loudness |
| `render.py` | Layouts, caption styles, hook, one ffmpeg run per clip |
| `facecam.py` | Finding the streamer's cam: a steady face (YuNet), the box's borders, or a vision model |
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
| `updates.py` | Is there a newer PeakCut on GitHub; one-click and automatic updates; "What's new" |
| `safe.py` | `friendly(e)`: an error message with server paths taken out |

The pages in `web/` are plain HTML, CSS and JavaScript with no build step. `index.html` is the whole signed-in app:
one page that draws each view from the address, mapped in `ROUTES` and `pathFor`:

| Address | View |
|---|---|
| `/app` | Home: make clips, Rising now, Live now, Campaigns paying now, the day's numbers |
| `/app/videos` | All videos |
| `/app/live`, `/app/live/mine` | Streamers: find streamers, my streamers |
| `/app/campaigns`, `/app/campaigns/<key>` | Campaigns: find, my campaigns, one campaign |
| `/app/schedule` | When clips go out, week or month |
| `/app/styles`, `/app/styles/<id>` | Styles (templates) |
| `/app/ai` | The AI key and what it has been used for |
| `/app/settings/<tab>` | Connected apps, speech models, storage, updates, app icon |
| `/app/creators/<id>/<tab>` | One streamer: clips, setup, campaign |

It polls `/api/sync` and redraws what changed. Its look ("an editing bay": Archivo and Martian Mono, hairlines,
flat surfaces, orange only on what can be pressed or is chosen) is set in the `:root` variables at the top
(`--r-sm`, `--r`, `--r-lg` for corners, `--sans`, `--mono`).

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
| Add a ready-made style | `templates.BUILTIN` |
| Change how Gemini watches a video | `brain.WATCH`, `WATCH_RULES`, `watch_clips`; the request itself in `ai._gemini` |
| Add a clip option | `jobs.DEFAULTS` and `jobs.LIMITS` (checked in `clean_options`), and the page in `web/index.html` |
| Add a setting | `config.py`, and a line in `.env.example` |
| Add a known game | `games.py` |
| Add a route | `server.py`; get the user from `ctx.uid()`, call `ctx.bump()` if the page should change |
| Add a table | `db.py` (created at start; no migrations, so a new column on an old database needs care) |
| Add a posting platform | `accounts.py` (connect and upload) and `posting._post` |
