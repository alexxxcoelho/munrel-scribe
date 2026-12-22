# Published models

Munrel Scribe Nano, one Hub repository per language
(`flowcorp-ch/MunrelScribe-Nano-<lang>`, file `MunrelScribe-Nano-<lang>-Q4_K_M.gguf`).
The GGUF bytes on Hugging Face are the bytes Munrel Dictate downloads; the SHA-256 is the contract, and
[`models/manifest.json`](models/manifest.json) is where it is written down.

## Munrel Scribe Nano

Qwen3-0.6B, full fine-tune, one file per language.

### French — `MunrelScribe-Nano-fr-Q4_K_M.gguf`

| | |
|---|---|
| Hugging Face | [flowcorp-ch/MunrelScribe-Nano-fr](https://huggingface.co/flowcorp-ch/MunrelScribe-Nano-fr) |
| Internal build | `scribe-v10` (real-speech round) |
| File | `MunrelScribe-Nano-fr-Q4_K_M.gguf` — 396,704,576 bytes (378.3 MiB) |
| SHA-256 | `8fe0b8724fdc4f94a2b6386dd99af88b42740466e1cfabe2ff7b247eb729320a` |
| Base | Qwen/Qwen3-0.6B, full SFT, 50,371 training units, 12,594 steps, 65 min |
| Real data | VoxPopuli FR (CC0) 9,364 pairs + SUMM-RE (CC BY-SA 4.0) 4,387 pairs, 25 % of the mix |
| llama.cpp | b10816 |

Measured on these bytes (previous release `scribe-v9` in brackets):

| Axis | Cases | Exact |
|---|---:|---:|
| Formatting blocks | 630 | 630 (629) |
| Self-corrections | 472 | 472 (472) |
| Inverse text normalization | 796 | 795 (782) |
| Composition (2–3 adjacent numbers) | 318 | 318 (314) |
| Self-correction × number | 238 | 238 (237) |
| Spoken clock times, « 1er » | 158 | 158 (60) |
| Kept negations, intact sign-offs | 158 | 158 (63) |
| Invented number, all held-out cases | 3,249 | 11 (96) |
| Hand-written real cases | 83 | 60 (52) |
| FLEURS fr, numbers and dates | 130 | 87 (92) |

Blind A/B against `scribe-v9`, 320 held-out real units from six corpora:
121 wins / 56 losses / 143 ties.

Known limits: read numbers slightly worse than v9 (FLEURS 87 against 92);
more information loss than v9 in the A/B (49 faults against 37); the
paragraph layout of long takes invents a number in 10 of 160 takes; a late
correction across sentences is not always resolved; `Styling` barely trained.

### English — `MunrelScribe-Nano-en-Q4_K_M.gguf`

| | |
|---|---|
| Hugging Face | [flowcorp-ch/MunrelScribe-Nano-en](https://huggingface.co/flowcorp-ch/MunrelScribe-Nano-en) |
| Internal build | `scribe-en-v8` (real-speech round) |
| File | `MunrelScribe-Nano-en-Q4_K_M.gguf` — 396,704,576 bytes (378.3 MiB) |
| SHA-256 | `909f7d4a48c1a1e2e4502b85f9d3ffb01d980a9f967a2d7ad02c9b4f1a812ae9` |
| Base | Qwen/Qwen3-0.6B, full SFT, 60,510 training units, 15,128 steps, 78 min |
| Real data | AMI meetings (CC BY 4.0) 14,740 pairs + VoxPopuli EN (CC0) 14,290 pairs, 47 % of the mix |
| llama.cpp | b10816 |

Measured on these bytes (previous release `scribe-en-v7` in brackets):

| Axis | Cases | Exact |
|---|---:|---:|
| Formatting blocks | 631 | 629 (628) |
| Self-corrections | 470 | 470 (470) |
| Inverse text normalization | 795 | 795 (780) |
| Composition (2–3 adjacent numbers) | 318 | 318 (318) |
| Self-correction × number | 237 | 236 (235) |
| Invented number, all held-out cases | 2,929 | 1 (17) |
| Hand-written real cases | 64 | 48 (47) |
| FLEURS en, numbers and dates | 122 | 100 (97) |

Blind A/B against `scribe-en-v7`, 160 held-out real units (AMI, VoxPopuli):
60 wins / 40 losses / 60 ties; hallucinations 0 against 3.

Known limits: occasional rephrase without a value change; "like" filler
kept; British spellings americanized; `Styling` barely trained.

## Retired or unpublished builds

| Build | Why it is not published |
|---|---|
| `scribe-v7` (fr) | trained with 162 personal dictation units; kept local by rule, never distributed |
| `scribe-v1`–`v6`, `scribe-en-v1`–`v4` | superseded; results in the training notes of each generator |

## Previous releases

| Build | Published | SHA-256 |
|---|---|---|
| `scribe-v9` (fr) | 2026-09 → 2026-12-22 | `5df4ab0d5a1a481c90cfd21a621b68d47f09600651438549c7605aa8ffb28463` |
| `scribe-en-v7` (en) | 2026-09 → 2026-12-22 | `02b3eb0b385d54a5c2fbe5c4a29c144fee9196972a22eef5d4659120147f49b5` |

Their bytes stay reachable in the history of each Hub repository.

## License

Model weights: **Munrel Scribe Model Licence**: free
for research and personal use, and free for end users through the official
Munrel apps (including at work); integrating or redistributing the weights in
a third-party product or service requires a paid licence from Munrel;
attribution is mandatory. Full text: [LICENSE-MODEL](LICENSE-MODEL). The base
model Qwen3-0.6B (Alibaba Cloud) is Apache-2.0 and its terms still apply to
it. Weights already published before this licence keep the Apache-2.0 licence
they were released under.
