# What happens when you paste a YouTube link

A link becomes clips only if it passes the link check and the score bar. Your ratings then steer the next video.
For how the code is laid out, see [ARCHITECTURE.md](ARCHITECTURE.md).

## At a glance

```mermaid
flowchart TD
    A[Paste a YouTube link] --> B{One video, not live,<br/>under the limit?}
    B -- no --> X[Stop and say why]
    B -- yes --> C{Gemini and a<br/>YouTube link?}
    C -- yes --> D[AI watches the video<br/>picture and sound]
    C -- no --> E[AI reads the transcript<br/>words only]
    D --> F{Score 65<br/>or more?}
    E --> F
    F -- no --> G[Dropped<br/>none kept? Clip anyway makes the best 3]
    F -- yes --> H[Write a title, 3 big texts, hashtags]
    H --> I[Cut only that stretch of video]
    I --> J[AI listens, may swap the big text]
    J --> K[Hook first, captions, render]
    K --> L[Clips ready]
    L --> M[Your ratings and big-text picks]
    M -. every 10 .-> N[A short note of what you like]
    N -. steers the next video .-> C
```

Weak moments are dropped before anything is downloaded or rendered.

## Step by step

1. **Check the link.** PeakCut asks YouTube what the link is.
    - A channel or a playlist: stop. "Paste the link of one video."
    - Longer than the hour limit: stop. Choose a shorter part under Options.
    - A live stream: stop. Live streams go through Start recording on a creator instead.
    - Otherwise: the title, channel and length are saved, and the thumbnail is shown.
2. **Work out the game.** The creator's game is used if set; otherwise it is read from the title ("GTA 6" becomes
   Grand Theft Auto VI). The game adds its own rules to the AI's instructions and its main hashtag.
3. **Load what you like.** With 10 or more ratings, a short note of what you liked and disliked is added to the AI's
   instructions. Under 10, nothing is added.
4. **Choose how the AI finds moments.**
    - Gemini, a YouTube link, and not Clip anyway: **the AI watches the video**. Nothing is downloaded yet.
    - Otherwise: **the AI reads the transcript**.
5. **Find the moments.**
    - **Watching:** Gemini sees the picture and hears the sound at 1 frame a second. YouTube's free transcript is
      passed along when there is one, so clip times land on whole sentences.
    - **Reading:** YouTube's transcript if it covers the video, or PeakCut writes its own with the speech model.
      Long videos are read in parts.
6. **Keep only strong moments.** The AI scores each moment from 0 to 100.
    - 65 or more: kept. Under 65: dropped. Most moments in a video score under 65, by design.
    - The number kept is also capped by length: 3 for a short video, about 1 more per 6 minutes, never more than
      15. A 31-minute video allows up to 7.
    - Clip anyway skips the score bar and always returns the best 3.
7. **Write the words for each clip.** A title (35 to 70 characters, names the game), 3 big-text options from
   different angles (the stakes, a question, a reaction or twist), a description, and 3 or 4 hashtags for what
   happens in the moment. The strongest big text is used first.
8. **Cut the clips.** Only each clip's own stretch of video is downloaded. Several clips are made at the same time
   (2 to 6, depending on the computer).
9. **Listen to each clip.** The AI hears the finished cut once. If the big text no longer fits what is said, it
   picks a better option or writes a new one. This happens only the first time a clip is made. Only about 1 clip
   in 3 keeps an emoji in its big text; the highest-scoring clips keep theirs (and the options list follows).
10. **Hook first.** The clip opens on its peak, then plays from its start:
    - The hook ends where a sentence ends or the talking pauses, never halfway through one: 2.5 to 4.5 seconds.
    - If nobody talks after it, it runs on (up to 4.5 seconds), because in games the payoff is often the action.
    - A quick flash to white and a dip in the sound mark the jump back, so it reads as a rewind, not a glitch.
    - Turn it off with Hook first under Options.
11. **Captions and render.** The speech model writes word-by-word captions, and the clip is rendered in your style.
12. **Done.** You get a notice saying how many clips are ready.

## Hashtags

Three to five per clip, most useful first, made without an extra AI call:

1. The game's main tag (#gta6)
2. The channel the video is from (#mythpat)
3. The AI's tags for what happens in the moment (#carflip, #policechase), up to 4
4. Only if the AI gave none: the words said most in the clip
5. A game named in the title, the kind of moment (#funny, #clutch), and #shorts only to reach three

A description you wrote yourself is never changed.

## When things go wrong

PeakCut never pads with weak clips. When it cannot find or make good ones, it stops and says why.

| What happened | What you see | What you can do |
| --- | --- | --- |
| Nothing scored 65 or more | Done, but nothing clip-worthy was found | Press Clip anyway: the best 3 are made. The video is kept a few days for this. |
| The AI could not watch the video (private, too long, model takes no video) | The AI could not watch this video | You are asked whether to use the transcript way instead. |
| The AI key was refused, or its limit is used up | The AI could not watch this video | No transcript offer (the same key would fail). Fix the key or wait for the limit. |
| The AI stopped answering partway through a long video | A note on the video | Clips already found are kept. If none were found: No clips were made. |
| One clip failed to download or render | That clip shows an error | The others are made as normal. Remake it from its panel. |
| A clip sits mostly in an ad break or static screen (when that check is on) | A note on the video | Nothing: it is left out on purpose. |

## After the clips: switching big text and teaching PeakCut

**Switching the big text.** Open a finished clip. Under Big text are up to 4 options, the current one highlighted.
Clicking another remakes the clip with it, and your pick is remembered as a preference. With only one option, or
your own big text set for the whole video, no choices are shown.

**Rating a clip.** Under Is this a good clip? press Good or Not good. Not good opens quick reasons and a box for
your own (up to 200 characters). Pressing the other button replaces your rating; pressing the same one takes it back.

**How it learns.**

1. Every rating and big-text pick is saved for you alone. The newest 60 are kept.
2. After 10 new ones, the next video first asks the AI for one short note of what you like (at most 900 characters).
3. That note goes into the AI's instructions when it finds moments and when it checks each clip's big text.
4. If the AI cannot write the note, the previous one keeps being used.

The clip panel shows how many ratings are saved, how many until the next note, and the note itself.

## Cost

Watching the video is nearly the whole AI bill: about 100 tokens for every second of video. Everything else is small
or free.

| Step | Paid AI? | How much |
| --- | --- | --- |
| Watching the video | Yes | About 100 tokens a second: a 6-minute video used 34,700; a 31-minute one used 183,900 |
| Reading the transcript (when the AI does not watch) | Yes | Text only, far fewer tokens, but no picture, so weaker for gaming |
| Listening to each clip | Yes | One short call per clip, only the first time it is made |
| Your preference note | Yes, cheap model | One call per 10 ratings; adds about 200 tokens to each search |
| Remaking a clip (new big text, new style) | No | The AI is not asked again |
| YouTube's own transcript, captions, hashtags | No | Free, or run on your computer |
| Downloading | No | Only each clip's stretch, never the whole video, when the AI watches |
