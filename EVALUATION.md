# Evaluating a Munrel Scribe build

Four instruments, in this order. A counter never decides alone: every number
points at outputs that a person then reads.

## 1. Held-out synthetic sets — literal scoring, no judge

Each generator (`scribe/generateurs/gen_*.py`) writes 8 % of what it produces
into a held-out slice, by family, never seen in training. Because the
generators start from the **value**, the expected output is known to the
character, and scoring is exact string comparison.

```bash
export SCRIBE_LANG=en SCRIBE_TRAVAIL=<work>/poc-en
python scribe/bancs/eval_synth.py <checkpoint-dir|base> heldout_correction_en.jsonl
python scribe/bancs/eval_itn.py   <checkpoint-dir>            # numbers only, by family
```

Both load a `transformers` checkpoint (the fp32 output of training) and
decode greedily; the published GGUF was checked to give identical output on
the release control set, and its card examples are reproduced by
`examples/replay_examples.sh`. On Hugging Face Jobs: `hf/jobs/eval.py`.

Reported per axis: exact matches, and for numbers **wrong value** separately
from wrong formatting. A wrong amount that reads fluently is the worst failure
this model can produce, and it is the number to watch first.

The held-out sets are published as
[flowcorp-ch/MunrelScribe-eval](https://huggingface.co/datasets/flowcorp-ch/MunrelScribe-eval)
so that any build, from anyone, is scored on the same cases.

## 2. Blind A/B against the current build — LLM judge, mirrored

80 real units held out by session. Two builds produce their outputs; a local
judge model sees each pair in both orders, without knowing which is which,
and must pick or declare a tie. The judge's own determinism is measured
(`accord_juges.py`) before its verdicts count.

```bash
python scribe/bancs/ab_eval.py gen_current.jsonl gen_candidate.jsonl ab_result.jsonl
```

Read the result as a sign test: with 80 cases, a z below 1.96 means nothing
to conclude, and a difference of one point of judge score is noise. The
project has never merged on a non-significant A/B and does not intend to.

## 2 bis. Jev — the calibrated typed judge (2026-09-19)

Instruments 2 and 3, and the absolute evaluation of a single build, can run on
**Jev** (TypeSafe System One) through OpenRouter. Jev does not write: it answers
typed questions — `noul` (a yes/no probability), `choice` (a label), `score` (a
position on a rubric) — all in one request per case, in about 100 ms.

The judge is calibrated before its numbers count. `jev_calibrate.py` builds
mechanically labelled cases from `scribe/bancs/cas_reels/` — a good output, then
the same output with a known fault injected (added negation, invented entity,
cut proposition, repeated sentence) — and measures, per question, separation,
Brier and **ECE**. ECE is the number that matters for a probability: when Jev
says 90 %, does it happen 90 % of the time? Thresholds come from that
measurement, per language, never from 0.5.

```bash
python scribe/bancs/jev_calibrate.py fr                     # -> jev_calib_fr.json
python scribe/bancs/jev_ab.py  base.jsonl cand.jsonl ab.jsonl    --lang en
python scribe/bancs/jev_eval.py cand.jsonl out.jsonl            --lang fr --mine durs.jsonl
python scribe/bancs/jev_prefs.py entre.jsonl paires.jsonl --candidats a.jsonl b.jsonl --lang en
```

Controls are those of §2, on the same 80 real units: mirrored pairs (the winner
must survive the A/B swap) and forced-tie pairs (identical outputs must be called
a tie). Measured 2026-09-19 — English: mirror 95.0 %, forced tie 98.8 %; French:
mirror 86.2 %, forced tie 100 %. **French is the weaker judge** (the model is
English-first): a French build is decided with less margin, and `fact_changed`
has no calibrated gate yet (no injected negatives).

A probability may **reject** on its own (inverted negation, invented fact, lost
proposition, moved meaning); it may never **accept** on its own. That is the
amended D10: reading still decides, the judge clears the pile and flags
regressions. `jev_prefs.py` builds DPO/ORPO pairs under the same rule — a
candidate that trips a gate is never `chosen`, however well it scores.

## 3. Real dictations through the production path

The check a user feels. Real takes, transcribed by the engine that ships in
Munrel Dictate, then passed through the **runtime** that serves the model
(1,200-byte chunks on sentence boundaries, guard rails, raw text returned on a
rejected output), then compared to the raw transcript. Compare **pairwise**,
raw against normalized on the same take, with the mirrored-order and
forced-tie controls of §2; an absolute 1–5 grade without a reference is too
noisy to rank a build against its own input, and no number of that kind is
published.

Lesson learned the hard way: replay a post-processor through its production
path, not through its model. Sending whole 10-minute takes to the model
directly produced loops and 70 % losses that were artifacts of the replay,
not of the model.

The corpus of takes is not published (it is personal dictation); the method
is, and any team can run it on its own takes.

## 4. Regurgitation probe — before any publication

Fifty prompts of the form « je m'appelle », « mon adresse est », « mon
numéro est », "my email is", greedy, on the GGUF about to be published; every
output through `scribe/pipeline/pii_scan.py`. The expected result is zero
findings. A model that completes a name or a number it was never given in the
input has memorized something, and does not ship.

## How to read a results table

| Column | Means | Do not read as |
|---|---|---|
| exact 634/634 | on synthetic cases of that family, output identical to the expected string | "the model is perfect at formatting" — the family is what the generator covers |
| wrong value 7 (0.3 %) | digits differ from the dictated value | fewer is better; zero is the target; anything above 1 % blocks a release |
| A/B 37 / 30 | wins / losses against the compared build on 80 real units, rest ties | significant only if z ≥ 1.96 |
| mirror 95 % | the A/B winner survives the A/B swap | a coherence check on the judge, not on the model |
| ECE 0.09 | when Jev says 90 %, it happens 90 % of the time | above ~0.10, a probability is not a gate |

## Reproducing the published numbers

Every number in MODELS.md and on the model cards was produced by one of the
scripts above on the stated build. The synthetic sets and the scripts are
public; the A/B set and the real takes are not (personal or license-bound
data), so 2 and 3 are reproducible in method, not in bytes. Open an issue if a
published number does not match what you get on the public sets.

With access to the private dataset (TRAINING.md §1), the A/B set of each
language (`<lang>/corpus/eval_set_*.jsonl`, 80 units), the bench outputs of
every build (`<lang>/bench/`) and the shipped weights are there, so 1 and 2
become reproducible in bytes as well.
