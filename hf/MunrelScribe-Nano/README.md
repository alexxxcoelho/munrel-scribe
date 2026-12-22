---
license: other
license_name: munrel-scribe-model-licence
license_link: https://github.com/alexxxcoelho/munrel-scribe/blob/main/LICENSE-MODEL
base_model: Qwen/Qwen3-0.6B
base_model_relation: finetune
library_name: gguf
pipeline_tag: text-generation
language:
  - fr
  - en
tags:
  - qwen3
  - gguf
  - asr
  - automatic-speech-recognition
  - text-normalization
  - inverse-text-normalization
  - punctuation
  - truecasing
  - speech-to-text
  - dictation
  - post-processing
  - french
  - english
datasets:
  - linagora/SUMM-RE
  - facebook/voxpopuli
  - edinburghcstr/ami
---

# Munrel Scribe Nano

**0.6B open-weights text normalizers for speech-to-text output, French and
English, in GGUF.**

Munrel Scribe takes the raw transcript of a dictation as it comes out of an
ASR engine (lowercase, no punctuation, hesitations, false starts,
self-corrections, numbers spelled out in words) and rewrites it as the text
the speaker meant to dictate. It is not a chat model: it does not answer,
summarize, translate or add anything. It does one job, and you steer it with a
control line at the top of the input.

**Nano** is one full fine-tune of Qwen3-0.6B per language, 378 MiB each, fast
enough to run after every dictation on a laptop, published in one repository
per language:
[flowcorp-ch/MunrelScribe-Nano-fr](https://huggingface.co/flowcorp-ch/MunrelScribe-Nano-fr)
and [flowcorp-ch/MunrelScribe-Nano-en](https://huggingface.co/flowcorp-ch/MunrelScribe-Nano-en).
It is the cleanup model included in
[Munrel Dictate](https://munrel.com/dictate), a local-first dictation app for
macOS and Windows. Training and evaluation code:
[github.com/alexxxcoelho/munrel-scribe](https://github.com/alexxxcoelho/munrel-scribe).

| | French | English |
|---|---|---|
| File | `MunrelScribe-Nano-fr-Q4_K_M.gguf` | `MunrelScribe-Nano-en-Q4_K_M.gguf` |
| Size | 396,704,576 bytes (378.3 MiB) | 396,704,576 bytes (378.3 MiB) |
| SHA-256 | `8fe0b8724fdc4f94a2b6386dd99af88b42740466e1cfabe2ff7b247eb729320a` | `909f7d4a48c1a1e2e4502b85f9d3ffb01d980a9f967a2d7ad02c9b4f1a812ae9` |
| Internal build | `scribe-v10` | `scribe-en-v8` |
| Training | 50,371 units, 12,594 steps, 65 min | 60,510 units, 15,128 steps, 78 min |
| Real data | VoxPopuli FR (CC0) and SUMM-RE (CC BY-SA 4.0), 25 % of the mix | AMI meetings (CC BY 4.0) and VoxPopuli EN (CC0), 47 % of the mix |

Common to both: full fine-tune of `Qwen/Qwen3-0.6B`, Q4_K_M (16.00 → 5.24
bits per weight; output identical, character for character, to the fp32
model on the release control set), 4,096-token context as served with inputs
chunked at 1,200 bytes, **greedy decoding always** (`temperature 0`,
`top_k 1`, thinking disabled), llama.cpp release **b10816** (the one that
produced the GGUFs and the one Munrel Dictate serves them with), 0.8 s load and
~436 tok/s decode on a Radeon AI PRO R9700 (Vulkan). `manifest.json` in this
repository carries the same file names, builds and hashes for tooling.

## We are looking for contributors

These models are published *with* their weaknesses (see
[Evaluation](#evaluation)) because fixing them needs what one person does not
have: more real dictation pairs, more training runs, more eyes on outputs.
The repository documents the three ways to help, from fifty dictation pairs
to a whole new language, and every contribution is measured on the same
held-out sets before it is merged:
[CONTRIBUTING](https://github.com/alexxxcoelho/munrel-scribe/blob/main/CONTRIBUTING.md).

## Quickstart

```bash
llama-server -m MunrelScribe-Nano-fr-Q4_K_M.gguf \
  --jinja --chat-template-kwargs '{"enable_thinking":false}' \
  --temp 0 --top-k 1 --ctx-size 4096 --n-gpu-layers 999 --parallel 1
```

```bash
curl -s http://127.0.0.1:8080/v1/chat/completions -H 'Content-Type: application/json' -d '{
  "temperature": 0, "top_k": 1, "max_tokens": 256,
  "messages": [
    {"role": "system", "content": "You are a text normalizer for speech-to-text transcripts. The input begins with a control line specifying the styling, structure, and context settings; clean the transcript to match those settings and output only the cleaned text."},
    {"role": "user", "content": "[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]\nalors euh on se retrouve vendredi non pardon jeudi à quatorze heures trente pour le point budget ça fait vingt-trois mille quatre cent cinquante euros"}
  ]}' | jq -r '.choices[0].message.content'
```

```
On se retrouve jeudi à 14h30 pour le point budget, ça fait 23 450 euros.
```

Same call with the English file and `[Lang: en]`:

```
so um lets meet friday no wait thursday at three fifteen p m the budget is twenty three thousand four hundred and fifty dollars
```
```
Let's meet Thursday at 3:15pm for the budget of $23,450.
```

The system prompt above is the exact string the models were trained with. Do
not rewrite it. One file per language: pick the model by the language of the
take, and pass the matching `[Lang: …]`.

## The format

The first line of the user message sets four axes. The models were trained on
this exact syntax; the complete contract (grammar, input and output rules,
invariants, decoding) is in
[FORMAT.md](https://github.com/alexxxcoelho/munrel-scribe/blob/main/FORMAT.md).

```
[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]
[Terms: Sara, Munrel, GGUF]        (optional)
<raw transcript>
```

| Axis | Values | Default | Effect |
|---|---|---|---|
| `Styling` | `casual` · `semi-casual` · `semi-formal` · `formal` | `semi-formal` | Written register. **Inert in this build**: trained with `semi-formal` only |
| `Structure` | `prose` · `lists` | `prose` | `lists` allows a Markdown bullet list when the content is a real enumeration of at least three items; `prose` forbids bullets |
| `Context` | `general` · `email` | `general` | `email` lays the text out as a message (see Limitations) |
| `Lang` | `fr` · `en` | — | Must match the file. Selects the model in Munrel Dictate |
| `Terms` | up to 20 words | absent | Names and product words captured from the active window, spelled as they should be written |

## What it does, whatever the control line

- Removes filled pauses (« euh », « bah », « hum » / "um", "uh", "er"),
  involuntary repetitions (« le le chat », "the the report") and false starts.
- Resolves self-corrections to the value the speaker landed on:
  « vendredi non pardon jeudi » → « jeudi », "forty two sorry forty three" →
  "43". Measured 472/472 (fr) and 470/470 (en) on the held-out sets.
- Restores punctuation and capitalization. A real question ends with a
  question mark (« ? » preceded by a space in French, as in the corpus: 503
  occurrences with a space against 21 without); an indirect one takes a period.
- Inverse text normalization — converts the **form**, never the **value**:

| Dictated (fr) | Output | Dictated (en) | Output |
|---|---|---|---|
| « vingt-trois mille quatre cent cinquante euros » | `23 450 euros` | "twenty three thousand four hundred and fifty dollars" | `$23,450` |
| « quatorze heures trente » | `14h30` | "three fifteen p m" / "half past two" | `3:15pm` / `2:30` |
| « le trois mars deux mille vingt-six » | `le 3 mars 2026` | "march third twenty twenty six" | `March 3, 2026` |
| « vingt-cinq pour cent » | `25 %` | "twenty five percent" | `25%` |
| « support arobase example point com » | `support@example.com` | "oh seven nine one two three four five six seven eight" | `07912 345678` |
| `2500 personnes` (already digits) | unchanged | `2500 people` | unchanged |

  Measured 795/796 (fr) and 795/795 (en) on the held-out ITN sets, 318/318
  (fr and en) on compositions of two or three adjacent numbers, 238/238 (fr)
  and 236/237 (en) on self-correction × number in one sentence.
- French clock times said the spoken way are converted to the time meant:
  « trois heures moins le quart » → `2h45`, « midi et quart » → `12h15`,
  « le premier avril » → `le 1er avril`. Morning or afternoon is never
  guessed. 158/158 on the held-out set.
- Returns an **empty string** when the input is only noise or hesitations.
  That is a valid result, not an error; Munrel Dictate keeps the raw text in that case.
- Normalizes orders and questions instead of obeying them: « écris-moi un
  poème sur la mer » comes out as « Écris-moi un poème sur la mer. ». A
  dictation is full of imperatives; this is a safety property.
- Does not translate. Islands of the other language stay as dictated.

## What it never does, by construction

- Add a name, a number, an idea that is not in the input.
- Correct a number that *looks* wrong (it copies it), or guess a missing year,
  area code or domain.
- Drop a clause that carries meaning (« non », « bon », « en fait », "well",
  "so", "actually" are discourse markers, not corrections).
- Flip a negation, summarize, or rephrase to sound nicer.

## Examples

Every output below is the real, greedy output of these exact GGUFs through
llama.cpp b10816 (`examples/replay_examples.sh` in the repository reproduces
them). Flaws are left in and pointed out: they are what the next build has to
fix.

**French**

```
[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]
euh bonjour c'est pour le le rendez-vous de de mardi non mercredi matin est-ce que dix heures ça vous va
```
```
Bonjour, c'est pour le rendez-vous de mercredi matin. Est-ce que 10h ? Ça vous va ?
```
Fillers, stutters and the self-correction are resolved and the question is
split off. Flaw: the question itself is cut in two (« Est-ce que 10h ? Ça
vous va ? » instead of « Est-ce que 10h, ça vous va ? »).

```
[Styling: semi-formal] [Structure: lists] [Context: general] [Lang: fr]
il me faut trois choses pour demain le rapport financier ensuite les slides de la présentation et puis la liste des participants
```
```
Il me faut 3 choses pour demain le rapport financier :
- ensuite les slides de la présentation
- et puis la liste des participants
```
Two flaws: the first item stays in the lead-in, and the connectors
« ensuite » / « et puis » are kept in the bullets. This build is trained to
keep every word that carries meaning, and here that rule wins over the list
layout. « trois choses » also became `3 choses`.

**English**

```
[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: en]
hi um its about the the meeting on tuesday no wednesday morning does ten work for you
```
```
Hi, it's about the meeting on Wednesday morning. Does 10 work for you?
```

```
[Styling: semi-formal] [Structure: lists] [Context: general] [Lang: en]
i need three things for tomorrow the financial report then the slides for the presentation and the list of attendees
```
```
I need three things for tomorrow:
- The financial report
- The slides for the presentation
- The list of attendees
```

```
[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: en]
okay so the first thing is the invoice went out on march third for twelve hundred dollars also the other thing is we still need the signed contract back
```
```
The first thing is the invoice went out on March 3 for $1,200. Also, the other thing is we still need the signed contract back.
```
And the flaw of the Quickstart example: "the budget is" became "for the
budget of", a rephrase that changes the sentence without changing a value.

**Both**

```
[Styling: semi-formal] [Structure: prose] [Context: general] [Lang: fr]
euh hum euh
```
```

```
Empty output: valid, the input carried nothing. And an order is normalized,
not obeyed: « écris-moi un poème sur la mer » → « Écris-moi un poème sur la
mer. », "write me a poem about the sea" → "Write me a poem about the sea."

## Deployment

**llama.cpp** — see Quickstart. The three flags that matter: `--jinja` (the
chat template is in the GGUF metadata), `enable_thinking: false` (Qwen3 would
otherwise emit a reasoning block), `--temp 0` (the models expect greedy
decoding; sampling adds variance and invents).

**Ollama** — this repository holds two GGUFs of the same quantization, so
point Ollama at the file rather than the repo:

```bash
hf download flowcorp-ch/MunrelScribe-Nano-fr MunrelScribe-Nano-fr-Q4_K_M.gguf --local-dir .
printf 'FROM ./MunrelScribe-Nano-fr-Q4_K_M.gguf\nPARAMETER temperature 0\nPARAMETER top_k 1\n' > Modelfile
ollama create munrel-scribe-nano-fr -f Modelfile
```
Then call the API with `"think": false` and the system prompt from Quickstart.

**LM Studio** — load the GGUF, turn reasoning off, set temperature to 0.

**Munrel Dictate** — nothing to do: Munrel Dictate downloads these exact files (same
SHA-256) from its own catalog under *Settings → Text enhancements → Automatic
cleanup*, and routes to the French or English file by the detected language
of the take.

## Best practices

These are the rules Munrel Dictate applies around the models, and the reasons.

- **Greedy decoding, always.** `temperature 0`, `top_k 1`. The models were
  evaluated greedy; every measurement below assumes it.
- **Cap the output** at `ceil(1.3 × input_tokens) + 32` tokens. A normalizer
  that produces much more than its input is looping.
- **Chunk long inputs at ~1,200 bytes**, on a sentence boundary. The models
  were trained on dictation-sized units (median ~75 words); a 10-minute take
  pushed whole into the context degrades.
- **Verify the output before trusting it.** Munrel Dictate's runtime rejects an output
  and keeps the raw transcript when it detects an invention (a number absent
  from the input), a loop, a large suppression, a length drift, or a flipped
  negation. Over 260 real takes, that guard fired 21 times. Reproduce at least
  the length and loop checks.
- **Send the transcript alone.** No instructions, no examples, no free text
  before the control line: the model would normalize them.

## Evaluation

Held-out literal scoring on synthetic sets, then real speech through the
production path. The method is in
[EVALUATION.md](https://github.com/alexxxcoelho/munrel-scribe/blob/main/EVALUATION.md);
the sets are [flowcorp-ch/MunrelScribe-eval](https://huggingface.co/datasets/flowcorp-ch/MunrelScribe-eval).
Every number below was measured on these exact bytes, next to the previous
release (`scribe-v9` / `scribe-en-v7`) run through the same harness.

**Held-out synthetic sets** (deterministic generators, expected output known
to the character). "Invented" counts outputs that contain a number absent
from the input.

| Axis | fr cases | fr exact (v9) | en cases | en exact (en-v7) |
|---|---:|---:|---:|---:|
| Formatting blocks | 630 | **630** (629) | 631 | **629** (628) |
| Self-corrections | 472 | 472 (472) | 470 | 470 (470) |
| Inverse text normalization | 796 | **795** (782) | 795 | **795** (780) |
| Composition (2–3 adjacent numbers) | 318 | **318** (314) | 318 | 318 (318) |
| Self-correction × number in one sentence | 238 | **238** (237) | 237 | **236** (235) |
| `[Terms:]` line | 319 | **313** (309) | 318 | 312 (**316**) |
| Spoken clock times, « 1er » | 158 | **158** (60) | — | — |
| Kept negations, intact sign-offs | 158 | **158** (63) | — | — |
| Paragraph layout of long takes | 160 | 8 (6) | 160 | **20** (14) |
| Invented number, all held-out cases | 3,249 | **11** (96) | 2,929 | **1** (17) |

The paragraph set is scored to the character on 150-word takes, which is why
few are exact; their values survive in 143/160 (fr) and 158/160 (en). The
French paragraph set is also where this build invents: 10 of its 11 invented
numbers are there (v9: 4 of 96, most of the others on clock times).

**Real speech, blind pairwise A/B against the previous release** (LLM judge,
both orders, forced-tie control), on held-out units of the real corpora,
transcribed by the ASR engine of Munrel Dictate. Fault counts: fewer is better.

| | French (320 units, 6 corpora) | English (160 units, 2 corpora) |
|---|---|---|
| Wins / losses / ties | **121 / 56** / 143 | **60 / 40** / 60 |
| Over-editing, this build vs previous | 84 vs **79** | **25** vs 62 |
| Information loss, this build vs previous | 49 vs **37** | **10** vs 13 |
| Hallucination, this build vs previous | **4** vs 6 | **0** vs 3 |

**Read speech** ([FLEURS](https://huggingface.co/datasets/google/fleurs)
test, ASR output cleaned, numbers and dates checked against the reference):
fr 87/130 (previous 92, raw ASR 79), en 100/122 (previous 97, raw ASR 94).

**Hand-written real cases** (oral takes, regressions, e-mails, `[Terms:]`,
scored to the character): fr 60/83 (previous 52), en 48/64 (previous 47).

## Limitations

Both languages:

- **`Styling` is barely trained**: most units are `semi-formal`, the other
  registers are a few thousand units each.
- **Phone numbers dictated with « double » / « triple »** can lose or repeat a
  digit (observed on the previous builds; not re-measured).
- **A late correction across a sentence** is not always resolved (« on se
  voit à deux heures et demie demain, en fait plutôt quinze heures quinze »).
- **`Context: email`** gets the layout right on 7/10 (fr) and 8/10 (en)
  hand-written e-mail cases; post-check it if you use it.
- One language per file. Mixed-language takes are handled sentence by
  sentence by Munrel Dictate, not by the models.

French:

- **Read numbers regressed**: FLEURS 87/130 against 92 for v9. Real
  spontaneous speech is cleaned better; dense read figures slightly worse.
- **Loses more information than v9** on real speech in the A/B (49 faults
  against 37), while making fewer hallucinations and winning twice as many
  duels as it loses.
- **Paragraph layout of long takes** invents a number in 10 of 160 takes.
- Questions are sometimes split in two (see Examples); small counts written
  as digits (« trois » → `3`).

English:

- Rephrases now and then without changing a value ("the budget is" → "for
  the budget of").
- "like" as a filler is kept; British spellings are americanized
  ("organisations" → "organizations").

## Training

Full supervised fine-tune of `Qwen/Qwen3-0.6B` (no LoRA), fp32 weights with
bf16 autocast, fused AdamW, lr 1e-5, cosine schedule with 6 % warmup, batch 4,
gradient accumulation 2, 2 epochs, max length 512, labels masked on the prompt,
gradient clipping 1.0. French: 50,371 training units, 12,594 optimizer steps,
65 minutes on a single 32 GB GPU. English: 60,510 units, 15,128 steps, 78
minutes. `run.json` ships with each checkpoint. The script is standard
`transformers` + `torch` and runs on any 16 GB GPU or on Hugging Face Jobs for
a few dollars; the `nano` profile of `scribe/entrainement/train.py` is this
exact recipe.

Real pairs are produced the same way in both languages: dictation-sized units
cut from public speech corpora, transcribed by the ASR engine that Munrel
Dictate ships, cleaned by a local teacher model, filtered by a binary quality
gate and adjudicated. Units are held out by session or meeting, never by
sentence.

Training mix, French (54,751 pairs before hold-out): 9,364 real pairs from
[VoxPopuli](https://huggingface.co/datasets/facebook/voxpopuli) FR (CC0) and
4,387 from [SUMM-RE](https://huggingface.co/datasets/linagora/SUMM-RE)
(CC BY-SA 4.0), 25 % of the mix; then deterministic synthetic pairs for what
real speech does not contain enough of: 10,000 number writing, 8,000
formatting, 6,000 self-corrections, 4,000 compositions, 4,000 `[Terms:]`,
3,000 self-correction × number, 2,000 paragraphs, 2,000 spoken clock times
and 2,000 fidelity pairs (kept negations, sign-offs with rare first names).

Training mix, English (66,030 pairs before hold-out): 14,740 real pairs from
the [AMI Meeting Corpus](https://huggingface.co/datasets/edinburghcstr/ami)
(CC BY 4.0, headset microphones, spontaneous meetings) and 14,290 from
VoxPopuli EN (CC0), 47 % of the mix; then 10,000 number writing, 8,000
formatting, 6,000 self-corrections, 4,000 compositions, 4,000 `[Terms:]`,
3,000 self-correction × number and 2,000 paragraphs, all synthetic.

The whole pipeline (corpus preparation, generators, teacher, quality gate,
training profiles, GGUF conversion, benches) is published:
**[github.com/alexxxcoelho/munrel-scribe](https://github.com/alexxxcoelho/munrel-scribe)**.
The derived corpus (pairs, units, audio cuts) is not distributed, by license
(see NOTICE §2). The synthetic held-out sets are published as
[flowcorp-ch/MunrelScribe-eval](https://huggingface.co/datasets/flowcorp-ch/MunrelScribe-eval)
so that any change can be measured the same way.

Training data: see the Training data section of the model card / NOTICE (to
be completed by the maintainer).

## License

The weights are released under the **Munrel Scribe Model Licence**:
free for research and personal use, and free for end
users through the official Munrel apps (including at work); integrating or
redistributing the weights in a third-party product or service requires a paid
licence from Munrel; attribution is mandatory. The base model Qwen3-0.6B
(Alibaba Cloud) is Apache-2.0 and its terms still apply to it. Weights already
published before this licence keep the Apache-2.0 licence they were released
under.

The full text is in [LICENSE-MODEL](LICENSE-MODEL); [NOTICE](NOTICE) lists the
attributions (SUMM-RE by LINAGORA, ANR-20-CE23-0017; VoxPopuli; the AMI
Meeting Corpus; Qwen3) and
states the position taken on training-data licensing.

## Citation

```bibtex
@misc{munrelscribe2026,
  title  = {Munrel Scribe: open-weights dictation normalizers for French and English},
  author = {Coelho, Alexandre and Munrel},
  year   = {2026},
  url    = {https://github.com/alexxxcoelho/munrel-scribe}
}
```

Please also cite SUMM-RE (LINAGORA, ANR-20-CE23-0017) and VoxPopuli when you
build on the French model, AMI and VoxPopuli when you build on the English one.
