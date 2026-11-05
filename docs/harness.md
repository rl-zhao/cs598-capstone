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

MedJev publishes no checkpoint, so you must train one from its base model. Keep it outside this repository,
in its own environment. It needs Python 3.12 and PyTorch for CUDA 13. These commands follow its README
(<https://github.com/JunMa11/MedJev>) and have not been tried on this machine. Its README assumes Linux, so if
`pip install` fails on Windows, use WSL2. The base model and checkpoints also need disk space.

From the folder containing this repository, in PowerShell:

```powershell
git clone https://github.com/JunMa11/MedJev medjev
cd medjev
git clone https://huggingface.co/Qwen/Qwen3.5-0.8B-Base
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install torch==2.14.0 --index-url https://download.pytorch.org/whl/cu130
pip install -e .
python -c "import torch, transformers, peft, fla; print(torch.__version__, torch.cuda.is_available())"
```

Train on its bundled dataset (no MIMIC data), using its single-GPU recipe:

```powershell
python -m medjev.train --out runs/medjev-0.8b --epochs 2 --batch 1 --accum 8 --dtype bf16 --checkpointing 1 --questions_per_record 4 --save_every single
python -m medjev.evaluate --run runs/medjev-0.8b --split development
```

**Rules for MIMIC data:**

- Never set up its hosted-Jev option (`TYPESAFE_API_KEY`), and never run `medjev.compare` or
  `medjev.bench_runtime` with Jev records on MIMIC data. Notes may go only to Lumen or a local model.
- Disable experiment tracking that uploads anything (leave `--wandb` off).
- A checkpoint fine-tuned on MIMIC may retain patient text. Keep it under `../data/derived/` and never publish it.

Run the selector from MedJev's environment, starting in this repository:

```powershell
python scripts/evaluate_harness.py --selector medjev --checkpoint <path to step folder>
python scripts/build_harness.py --name medjev_8k --selector medjev --checkpoint <path to step folder> --pin
```

## Known limits

- MedJev reads at most 2,048 tokens by default, and our notes are longer, so `MedJevSelector` splits notes into
  overlapping chunks and takes each group's highest probability. This is untested on a real checkpoint.
- MedJev was trained on 11 question types from case reports. Questions about code groups will probably need
  fine-tuning; the format of its training data still has to be read from its repository.
- Fine-tuning on MIMIC's codes would teach the selector MIMIC's coding habits, including any upcoding.
