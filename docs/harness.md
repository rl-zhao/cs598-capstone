# Code-reference harness

The harness adds a list of candidate ICD-10-CM codes and descriptions to each admission's user message.
The list is advisory: the model may report codes outside it. The system prompts don't change, so their
locked hashes still hold.

## How it fits together

1. A **selector** reads an admission's note and picks code groups. Selectors never see MIMIC's codes.
2. `scripts/evaluate_harness.py` measures a selector on the **validation split**: how often its groups contain
   MIMIC's codes, and at what token cost. It makes no Lumen requests.
3. `scripts/build_harness.py` generates the harness for the sample on one machine, with `--pin` to record its
   fingerprint.
4. That person commits `configs/harness_fingerprints.json` and passes the folder
   `../data/derived/llm_eval/harness/<name>/` to teammates. Selections reveal something about each note, so
   the folder is row-level data: credentialed teammates only, by encrypted drive or end-to-end encrypted
   transfer, never git, cloud storage or chat.
5. Everyone runs `python scripts/preflight.py`, which checks each pinned harness. Then:

   ```bash
   python scripts/run_pipeline.py --prompt neutral --limit 500 --harness <name> --max-coins 8
   ```

   The harness fingerprint is part of the run name and manifest, so runs with and without it stay separate.

## Setting up MedJev (GPU machine only)

MedJev publishes no checkpoint, so you must train one from its base model. Keep it outside this repository, in
its own environment. It needs Python 3.12 or newer and PyTorch for CUDA 13. Use WSL2 on Windows: without Triton,
native Windows falls back to slower kernels, and training ran about twice as fast under WSL2. Allow about 15 GB
of disk for the base model, environment and checkpoints.

From the folder containing this repository, in a WSL2 shell (needs `python3-venv`):

```bash
git clone https://github.com/JunMa11/MedJev medjev
cd medjev
git clone https://huggingface.co/Qwen/Qwen3.5-0.8B-Base
python3 -m venv .venv-wsl
.venv-wsl/bin/pip install torch==2.14.0 --index-url https://download.pytorch.org/whl/cu130
.venv-wsl/bin/pip install -e ".[cuda]"
.venv-wsl/bin/python -c "import torch, transformers, peft, fla; print(torch.__version__, torch.cuda.is_available())"
```

MedJev's README differs from what works in three places: `--save_every single` is rejected (the option takes an
integer), `--wandb` defaults to on, and `pip install -e .` omits the `[cuda]` extra. On native Windows, also set
`PYTHONUTF8=1`.

Train on its bundled dataset (no MIMIC data). This took 7.8 hours on one GPU, peaking at 5.4 GB:

```bash
WANDB_MODE=disabled .venv-wsl/bin/python -m medjev.train --out runs/medjev-0.8b --epochs 2 --batch 1 --accum 8 --dtype bf16 --checkpointing 1 --questions_per_record 4 --wandb 0 --save_every 500 --val_every 500
```

A failed run leaves its output folder behind, so retry under a new `--out` name.

**Rules for MIMIC data:**

- Never set up its hosted-Jev option (`TYPESAFE_API_KEY`), and never run `medjev.compare` or
  `medjev.bench_runtime` with Jev records on MIMIC data. Notes may go only to Lumen or a local model.
- Disable experiment tracking that uploads anything (leave `--wandb` off).
- A checkpoint fine-tuned on MIMIC may retain patient text. Keep it under `../data/derived/` and never publish it.

Run the selector from the `medjev` folder, because the checkpoint finds its base model by relative path. The final
model is in the `--out` folder itself. Scoring took about 23 seconds per admission, and rerunning continues from
the private scores in `../data/derived/harness_eval/`:

```bash
HF_HUB_OFFLINE=1 .venv-wsl/bin/python ../cs598-capstone/scripts/evaluate_harness.py --selector medjev --checkpoint runs/medjev-0.8b
HF_HUB_OFFLINE=1 .venv-wsl/bin/python ../cs598-capstone/scripts/build_harness.py --name medjev_8k --selector medjev --checkpoint runs/medjev-0.8b --pin
```

## Results so far

Share of MIMIC's codes inside the selected groups, on 300 validation admissions (`results/harness_eval/`). MIMIC's
codes are a reference, not ground truth. MedJev here ranks all groups by score and ignores its yes/no threshold.

| Budget (tokens) | Selector | Principal | Secondary | CC | MCC |
|---|---|---|---|---|---|
| 4,000 | keyword | 35.4% | 20.4% | 23.5% | 32.0% |
| 4,000 | MedJev | 47.5% | 20.5% | 20.4% | 29.7% |
| 8,000 | keyword | 48.8% | 27.5% | 30.0% | 38.3% |
| 8,000 | MedJev | 58.6% | 27.4% | 28.2% | 38.7% |
| 16,000 | keyword | 57.9% | 35.3% | 37.6% | 46.9% |
| 16,000 | MedJev | 70.0% | 37.2% | 37.6% | 52.7% |

## Known limits

- MedJev reads at most 2,048 tokens by default, and our notes are longer, so `MedJevSelector` splits notes into
  overlapping chunks and takes each group's highest probability.
- MedJev's yes/no threshold loses recall: at 0.5 it keeps a median of 21 groups, and at 16,000 tokens principal
  recall falls from 70.0% to 45.8%. `MedJevSelector.select` still applies this threshold, so `build_harness.py`
  would produce the thresholded selection, not the ranked one in the table.
- MedJev was trained on 11 question types from case reports, not code groups. Fine-tuning code does not exist yet.
- Fine-tuning on MIMIC's codes would teach the selector MIMIC's coding habits, including any upcoding.
