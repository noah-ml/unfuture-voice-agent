# Answer latency: where the time goes and what would cut it

Measured on 28 Nov 2026 against `main` (`fe54321`). No app code changed. Every number below is labelled
**measured** (a run of a script in this repo) or **estimate** (reasoned from measured numbers, not run).

Mila answers a founder **1.65 s** after the last word (median), **2.19 s** at p90, and 27 of 36 answers stay under
the 2 s target. Two stages carry almost all of it. Turn-end detection takes 0.74 s and Claude takes 0.72 s to the
first sentence. The voice adds 0.12 s. Claude already runs at its per-request floor, so prompt work cannot speed it
up. The one measured win is network distance. Deepgram's US endpoint is 172 ms away and its EU endpoint is 20 ms
away, and the EU endpoint ends turns about 0.1 s sooner. The larger wins are design changes that overlap detection
with Claude. They are estimates until someone builds and evals them.

## How it was measured

- **Calls.** Three simulated calls with `scripts/e2e_call.py` (personas `lukas`, `tobias`, `petra`) against a local
  server, 36 answered turns, 0 errors. All three ended with the agent's goodbye.
- **Setup.** Default settings: ElevenLabs Maya (`eleven_v4_turbo`), patience "zügig" (`fast`), Claude Haiku 5.5 with
  thinking off. The server ran on a Windows PC in Central Europe with an idle CPU (1 % load, 20 cores).
- **Clock.** `session.py` measures from the end of the founder's last word (Deepgram word timing mapped to wall clock
  by `AudioClock`) to the moment the server sends the first audio. The browser leg (WebSocket to the page, audio
  worklet buffer) is not included.
- **Founder.** A synthetic voice (Deepgram Aura-2) fed in real time, not a real microphone. Room noise and real
  breathing pauses are missing, so real calls see more fallback turn ends (see D37, D43).
- **Probes.** Three new scripts, described in [Reproduce](#reproduce). Each compares two options on the same inputs in
  one run and alternates which option goes first, so provider drift hits both.

## Baseline by stage (measured)

From `scripts/latency_report.py` over the 3 calls:

| Stage (`latencies` field) | Median | p90 | Min | Max |
|---|---|---|---|---|
| **Total** (`total`) | **1.65 s** | **2.19 s** | 1.32 s | 3.16 s |
| Turn-end detection (`endpointing`) | 0.74 s | 1.32 s | 0.50 s | 1.70 s |
| Claude to the first sentence (`llm`) | 0.72 s | 0.87 s | 0.64 s | 2.24 s |
| Claude to the first token (`llm_first_token`) | 0.59 s | 0.75 s | 0.51 s | 1.98 s |
| Voice to the first audio (`tts`) | 0.12 s | 0.14 s | 0.10 s | 0.53 s |
| Held for silence or the end check (`held`) | 0.00 s | 0.09 s | 0.00 s | 0.24 s |

How the turn ended decides the tail:

| Turn end via | Turns | Detection median |
|---|---|---|
| `speech_final` | 27 | 0.71 s |
| `finalize` (our Finalize after a 0.7 s gap) | 7 | 1.19 s |
| `utterance_end` | 2 | 1.59 s |

Other facts from the same runs:

- The voice connection was warm on 36 of 36 turns, so the TTS warm-up does its job.
- The semantic end check (D46) never delayed an answer that was played (`held` median 0.00 s). It returned "continues"
  22 times, and those holds fell on prepared answers that were dropped later.
- The server log shows 42 prepared answers dropped for 36 answers played. The founder kept talking after a pause.
  Each dropped answer is a wasted Haiku call, not added latency.
- The Claude max (2.24 s) is one turn with a 1.98 s first token. Every other turn was under 1 s (next highest 0.96 s).

Component bench (`scripts/bench_latency.py`, 5 runs each, median, measured):

| Config | First token | First sentence |
|---|---|---|
| Haiku 5.5, thinking off (as built) | 0.52 s | 0.66 s |
| Haiku 5.5, effort low | 0.50 s | 0.64 s |
| Sonnet 5.5, thinking `between_tools` | 0.68 s | 1.00 s |
| Opus 5.5, effort low | 1.12 s | 1.48 s |

Deepgram Aura-2 TTS reached the first audio in 0.16 s, and Flux TTS voices took 0.24 s.

## What limits each stage

### Claude sits on its per-request floor

A 5-token request ("Sag Hallo.") on the same warm client reaches its first token in **0.54 s** (median of 32,
measured). Mila's real replies, with about 2,250 input tokens, reach it in 0.56 s. The difference is about 0.02 s, so
prompt size is not what Claude spends its time on. The network to Anthropic's edge is 12 ms (TCP connect, measured).
The rest is per-request overhead on Anthropic's side, which the app cannot change.

After the first token, the app needs only 0.13 s (median) to the first sentence. The comma rule in `SentenceSplitter`
(first clause of 4 or more words) already keeps this short.

### Turn-end detection waits on Deepgram's result cadence and the network

`endpointing` is 250 ms, but `speech_final` arrives 0.71 s after the last word. The probe below splits the gap. On
the EU endpoint the end signal arrives 0.54 s after the word, and words show up in results 0.29 s after they end
(median). On the US endpoint those numbers are 0.64 s and 0.39 s. That leaves the 250 ms pause, about 0.3 s of Deepgram
processing and result cadence, and one network round trip. The round trip is 172 ms to `api.deepgram.com` and 20 ms
to `api.eu.deepgram.com` (TCP connect, measured).

### The voice is close to its floor

ElevenLabs answers in 0.12 s on a warm connection, with a 22 ms round trip. At most 0.05 s is left to win here.

## Probe results (measured)

### Prompt caching makes no measurable latency difference

`scripts/probe_prompt_cache.py` replays every founder turn of the stored calls twice. Arm A sends the prompt as built.
Arm B caches `RULES` and the history, and moves the per-turn briefing into a mid-conversation system message after the
cached prefix.

| Run | Pairs | First token, A vs B | B faster in | Input tokens, A vs B (uncached) | Cache read in B |
|---|---|---|---|---|---|
| 1 (3 calls) | 32 | 0.562 s vs 0.587 s | 15 of 32 | 2,255 vs 396 | 1,734 |
| 2 (1 call) | 13 | 0.524 s vs 0.546 s | 2 of 13 | 2,181 vs 396 | 1,684 |

The cache works: B reads about 1,700 tokens from it. The first token does not get faster, which matches the floor
above. Caching is a cost lever for this app, not a latency lever. The quality of B's replies was not checked. Moving
the briefing changes where Haiku sees it.

### Deepgram's EU endpoint ends turns about 0.1 s sooner

`scripts/probe_turn_end.py --compare region` streams 12 founder answers in real time through nova-3 with the app's
exact listen parameters. The answers are voiced from the stored transcripts. One stream goes to the US endpoint and
one to the EU endpoint.

| Run | Answers | US median | EU median | EU faster in | Identical transcripts |
|---|---|---|---|---|---|
| 1 (first end signal) | 12 | 0.640 s | 0.542 s | 12 of 12 | 2 of 5 checked |
| 2 (first end signal after the last word) | 12 | 0.627 s | 0.538 s | 12 of 12 | 9 of 12 |

The transcripts that differed did so by a word or two, and the differences went both ways. Every listen parameter the
app uses (`interim_results`, `endpointing`, `utterance_end_ms`, `vad_events`) worked on the EU endpoint. The
management call that `DeepgramTTS.warm_up` touches (`/v1/projects`) returns 404 on the EU host, so warm-up needs
another path there.

### Flux is slower for German

`scripts/probe_turn_end.py --compare flux` sends the same 12 answers to nova-3 and to Flux (`flux-general-multi`,
default thresholds), both on the EU endpoint. `flux-general-de` and `language=de` return HTTP 400.

| Model | End of turn after the last word, median | Early end signals (answers affected) |
|---|---|---|
| nova-3 (as built) | 0.506 s | 7 (3) |
| Flux multi | 1.004 s | 2 (1) |

nova-3 was faster on 10 of 12 answers. Flux sends fewer early signals mid-answer, which would mean fewer dropped
answers, but it costs about 0.5 s per turn. The transcript quality looks comparable: both make one or two word
errors per answer, and only 1 of 12 transcripts were identical. Tuned `eot_threshold` values were not tested.

## Ranked options

Savings are per answered turn. "Quality not checked" means no eval was run, and the change could alter what Mila says
or when she cuts in.

| # | Change | Expected saving | Evidence | Tradeoffs |
|---|---|---|---|---|
| 1 | Use `api.eu.deepgram.com` for `DeepgramSTT.URL` (and `DeepgramTTS.URL` for the fallback voice) | **−0.09 to −0.11 s, every turn** | **Measured** at the detection stage, 24 pairs over 2 runs, EU faster in all. That it carries 1:1 to `total` is an estimate | Small change. Audio stays in the EU, which suits a Swiss and German audience. `warm_up` needs a different URL on the EU host. The Render (Frankfurt) deploy should gain about the same (estimate) |
| 2 | Start Claude on the last stable interim transcript and keep the D35 hold until Deepgram confirms the turn end | −0.15 to −0.25 s median | **Estimate.** The ceiling is measured: words show up in results about 0.25 s before `speech_final` on both endpoints | Reuses the prepare-and-hold path (D35, D39). More dropped Haiku calls, already 42 per 36 answers, a fraction of a cent each. More session state to test |
| 3 | Lower `finalize_gap_s` from 0.7 s to 0.5 s | About −0.2 s on the 19 % of turns that end via `finalize` or `utterance_end`, so mainly p90 | **Estimate** | D39 saw 1 false Finalize in 2 tries at 0.5 s (a small sample). An early Finalize can hurt recognition (D37) |
| 4 | Play a short pre-rendered acknowledgement ("Verstehe,") at turn end while Claude writes | Hides up to about 0.7 s of the perceived wait | **Estimate**, quality not checked | Can sound canned and repetitive, which the D45 humanizer rules flag. Needs `eval_turns.py` and listening tests |
| 5 | Lower `endpointing_ms` from 250 to about 100 | Up to −0.15 s on `speech_final` turns | **Estimate**, quality not checked | D38 rejected 150 ms because it cut into pauses mid-sentence. Highest risk of cutting the founder off |
| 6 | Let the first clause start at 2 or 3 words instead of 4 (`first_clause_words`) | Up to −0.1 s | **Estimate.** Only 0.13 s (median) sits between the first token and the first sentence | Choppy intonation on very short fragments |

Options 1 and 2 together would bring the median from about 1.65 s to about 1.3 to 1.4 s (estimate). Option 3 is the
cheapest lever on the p90.

## Not recommended for latency

- **Prompt caching** (measured, no difference). It is still worth a look for cost: about 80 % of each reply's input
  tokens came from the cache.
- **A smaller prompt or shorter history.** The floor measurement shows that prompt size costs about 0.02 s.
- **Another Claude model.** Haiku 5.5 is the fastest in the bench.
- **Deepgram Flux** (measured, about 0.5 s slower in German with default thresholds).
- **Voice changes** (WebSocket TTS, ElevenLabs Flash). At most 0.05 s is left in that stage (D14: Flash 0.17 s vs
  v4 0.21 s).

## Caveats

- The calls ran in one session at one time of day. Provider speed drifts by the hour, so absolute numbers move. The
  paired probe results are more stable than the baseline numbers.
- A synthetic founder voice gives clean audio. Real microphones end more turns via `finalize` and `utterance_end`,
  which makes options 1 and 3 worth more there (estimate).
- The browser leg is not measured. Mila's first sound reaches the founder later than `total` shows.
- Each probe ran 12 to 32 pairs. That is enough to show the direction of each change. The exact size is less
  certain.

## Reproduce

Start the server as in the README, then:

```
.venv\Scripts\python scripts\e2e_call.py --persona lukas
.venv\Scripts\python scripts\e2e_call.py --persona tobias
.venv\Scripts\python scripts\e2e_call.py --persona petra
.venv\Scripts\python scripts\latency_report.py --last 3
.venv\Scripts\python scripts\bench_latency.py
.venv\Scripts\python scripts\probe_prompt_cache.py --last 3
.venv\Scripts\python scripts\probe_turn_end.py --compare region
.venv\Scripts\python scripts\probe_turn_end.py --compare flux
```

The probes read the stored calls in `data/calls.db`, so run the e2e calls first. Results go to `scripts/results/`.
The three calls cost $0.24 to $0.32 each (stored `cost_usd`). The probes cost a few cents.
