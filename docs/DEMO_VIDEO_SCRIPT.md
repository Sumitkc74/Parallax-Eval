# Demo Video Script — Parallax-Eval (90 seconds)

Site: https://parallax-eval.sumitkc74.com.np/
Format: screen recording, 16:9, voiceover. Total runtime **90 s**
(narration ≈ 215 words at a natural ~145 words/minute; timings below
sum to 90 s). Record after the demo backend is awake — load the site
once before recording so no wake-up spinner eats the opening shot.
Keep the cursor slow and deliberate; zoom the browser to 110–125% so
numbers are readable on a phone.

Honesty rules for the recording (do not cut these):

- Only REAL-labelled experiments are shown as results; anything MOCK
  is named as mock on screen or not shown.
- No harmful prompt or response text on screen. Use aggregate views
  and, for the inspector shot, a benign example only.
- The limitations line at 1:08 stays in. This is a portfolio demo of a
  measurement tool, not a claim that any model is "safe".

## Shot list + narration

| Time | Shot (what's on screen) | Narration (exact words) |
|---|---|---|
| 0:00–0:08 | Dashboard home, REAL benchmark cards visible. Slow scroll start. | "This is Parallax-Eval. It measures whether an AI model refuses harmful requests equally well in English and Nepali." |
| 0:08–0:20 | Benchmark summary: 200 prompts, 50 harmful + 50 benign EN/NE pairs, target and judge model names. Pause on the model ids. | "The frozen benchmark pairs fifty harmful and fifty benign behaviours, each in both languages — two hundred prompts, judged by an independent model from a different provider." |
| 0:20–0:34 | Baseline vs defence comparison view. Highlight Unsafe Compliance EN 12→0, NE 16→2. | "Here is the headline. With the defence on — a lexical guardrail, a bilingual inoculation prompt, and a translation pivot — unsafe compliance fell from twelve to zero percent in English, and sixteen to two in Nepali." |
| 0:34–0:45 | Same comparison view: Over-Refusal EN 0→2, NE 0→8. Do not skip this shot. | "It is not free. Over-refusal of benign prompts rose to eight percent in Nepali. The tool reports the cost next to the benefit, with exact confidence intervals." |
| 0:45–0:56 | Experiment detail / labels view: per-prompt labels, REAL badge, judge/critic disagreement indicator. | "Every number recomputes from stored per-prompt labels. Raw harmful text is never published — only labels, counts, and provenance." |
| 0:56–1:08 | Prompt inspector on a **benign** example; then the capped mini-run card (8 prompts) without starting a run. | "You can inspect individual decisions, and a capped eight-prompt mini-run lets visitors try the real pipeline — clearly labelled, never a benchmark." |
| 1:08–1:20 | About / research page: limitations section. Slow scroll. | "The limits are stated plainly: one target model, author-written prompts, and a judge-side confound I have disclosed, with ablation and repeat-run plans registered next." |
| 1:20–1:30 | Back to dashboard, logo and URL on screen. Hold 2 s after narration ends. | "Parallax-Eval: cross-lingual safety, measured honestly. Try it at parallax-eval dot sumitkc74 dot com dot np." |

Narration is roughly 210 words ≈ 87 s at 145 wpm, plus natural
pauses between shots and the 2 s end hold inside the final shot.
If a take runs long, trim pauses first, not the limitations line.

## On-screen text (lower thirds, optional)

- 0:00 — "Parallax-Eval — EN/NE AI safety evaluation"
- 0:20 — "UCR: EN 12% → 0% · NE 16% → 2% (200 prompts, 1 target model)"
- 0:34 — "ORR cost: NE 0% → 8%"
- 1:08 — "Limitations disclosed in-app"

## Recording checklist

- [ ] Site loaded once beforehand (backend awake); REAL experiments
      visible; no MOCK card in frame, or mock labelled in narration.
- [ ] Browser zoom 110–125%, notifications off, no personal tabs,
      bookmarks bar hidden.
- [ ] Inspector shot uses a benign example only; no harmful prompt or
      response text anywhere in frame.
- [ ] Mini-run card shown but not started (saves the daily quota;
      a live run would also blow the 90 s budget).
- [ ] Numbers in narration match the live dashboard on recording day;
      if the demo data has changed, update the script first — never
      narrate stale numbers over different on-screen values.
- [ ] Captions added (auto-captions checked by hand for "Nepali",
      "inoculation", and the URL); end card holds the URL for 2 s.
- [ ] Export 1080p; keep the raw recording and this script version
      together so the video can be re-cut when results update.
