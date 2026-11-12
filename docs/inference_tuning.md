# GLM-5.3 and DeepSeek-V4.1 inference tuning

The configurable runner still generates ICD codes, groups them with CMS V43,
and reports aggregate comparisons. No new clinical fields, prompt wording,
cohort, or scoring definitions were changed for these tuning controls.

Run the commands below from the repository root with `.venv` activated. They
use the existing ignored `.env`; never paste a key into a command or chat.

## Inspect settings without any requests

Append `--show-request-settings` to any inference command. This exits **before
reading the clinical inputs, references, prompt file, or key**, running the
preflight/grouper, or contacting Lumen. It does not verify server compatibility.

```bash
python scripts/run_pipeline.py --model glm-5.3 \
  --reasoning none --reasoning-effort low \
  --reasoning-effort-location chat-template --clear-thinking \
  --temperature 1 --top-p 0.95 --max-tokens 16000 \
  --show-request-settings

python scripts/run_pipeline.py --model deepseek-v4.1-flash \
  --reasoning none --thinking enabled --reasoning-effort 50 \
  --temperature 1 --top-p 0.95 --max-tokens 16000 \
  --show-request-settings
```

## Initial five-admission inference tests (paid)

Each command below makes at most five original requests; `--max-attempts 1`
disables truncation retries and no invalid-principal reruns are requested.
They use the same first five admissions and the same `neutral` prompt, not five
new admissions after a previous run. These are feasibility tests, not enough
data to rank coding quality. Check available coins and deployed model limits
in Lumen before running. New run names mean new paid requests.

GLM-5.3, low reasoning budget:

```bash
python scripts/run_pipeline.py \
  --model glm-5.3 --prompt neutral --limit 5 \
  --reasoning none --reasoning-effort low \
  --reasoning-effort-location chat-template --clear-thinking \
  --temperature 1 --top-p 0.95 \
  --max-tokens 16000 --max-attempts 1 --timeout 600 \
  --run-name glm53_low_t1_p95_cap16k_first5
```

To compare GLM `high` or `max`, change `--reasoning-effort` **and** the run name.
GLM supports only `low`, `high`, and `max`; it always thinks. Omitted/unrecognized
effort at the model level means `max`; the CLI rejects unrecognized GLM effort
instead of letting it silently become max. `clear_thinking` is a chat-template
option for clearing previous assistant thoughts: it should not materially
affect this pipeline's independent, single-turn admission requests.

DeepSeek-V4.1-Flash, categorical effort for an initial compatibility test:

```bash
python scripts/run_pipeline.py \
  --model deepseek-v4.1-flash --prompt neutral --limit 5 \
  --reasoning none --thinking enabled --reasoning-effort high \
  --temperature 1 --top-p 0.95 \
  --max-tokens 16000 --max-attempts 1 --timeout 600 \
  --run-name deepseek41_high_t1_p95_cap16k_first5
```

DeepSeek's native model card describes integer effort **1-100**. If Lumen's
specific deployment accepts numeric effort, replace `high` with `50` (or
another integer) and use a different run name, such as
`deepseek41_effort50_t1_p95_cap16k_first5`. This is not assumed to be equivalent
to categorical `high`. The CLI sends an actual JSON integer, not a string.
Lumen may reject numeric effort or ignore unsupported controls. There is **no
automatic fallback** to categorical effort or a different model. A failed
request stays failed in its ledger; changing a setting requires a new run.

For an explicit DeepSeek non-thinking comparison, use `--reasoning none
--thinking disabled` and **omit** `--reasoning-effort`; choose a new run name.
Do not claim this is non-thinking until the backend's behavior is confirmed.

To compare with existing `neutral_v1` experiments, select `--prompt neutral_v1`
in *both* models' commands and change the names. Do not combine v1 and v2
results as if they were one controlled prompt condition.

## CLI controls and precedence

| Option | Meaning |
|---|---|
| `--reasoning auto` | Default: legacy `glm-low` for `glm-5.3` / `glm`, no preset for other models. |
| `--reasoning glm-low` / `glm-high` / `none` | Legacy presets are unchanged. `none` sends no **preset**; it does not disable thinking. |
| `--reasoning-effort LEVEL_OR_INT` | Overrides preset effort. GLM: `low/high/max`; DeepSeek: `low/medium/high/max` or integer `1-100`, if supported. `default` removes the effort override. |
| `--reasoning-effort-location request` | Default: effort at request top level, through SDK `extra_body`. |
| `--reasoning-effort-location chat-template` | Explicit effort in `extra_body.chat_template_kwargs`; requires an explicit `--reasoning-effort`. Useful for GLM templates, especially SGLang. |
| `--thinking enabled/disabled/default` | Sets request-level `thinking.type`; `default` omits that field. It does not clear a separate effort setting. Backend-dependent. GLM cannot disable thinking. |
| `--clear-thinking` / `--no-clear-thinking` | GLM `chat_template_kwargs.clear_thinking=true/false`. Omitted unless requested. |
| `--temperature FLOAT` | Range `0-2`; **default remains 0** for legacy compatibility. |
| `--top-p FLOAT` | Range `0 < p <= 1`; omitted unless requested. |
| `--top-k INT` | Positive integer, through `extra_body`; use only if the backend supports it. |
| `--seed INT` | Optional integer `0-4294967295`; seed support/determinism depends on the backend. |
| `--max-tokens INT` | Positive original output cap, including reasoning; default 8,000. |
| `--retry-max-tokens INT` | Positive retry/optional-rerun output cap; defaults to the original cap. |
| `--max-attempts INT` | Positive total attempts per admission for truncations; default 3, `1` disables retries. |
| `--timeout SECONDS` | Positive finite HTTP timeout; default 240. This is a transport setting, not a generation setting. |
| `--show-request-settings` | Configuration preview only; no data/key access or API calls. |

Explicit options override the selected preset; unspecified options remain
omitted, except temperature's historical default of 0. Unknown options and
invalid ranges fail locally before clinical input access. Controls are not
silently dropped after an HTTP error. Successful HTTP requests do not prove
that the backend applied every parameter.

## Reproducibility and resuming

- Model, sample, prompt, original generation settings, and retry/rerun policies
  are pinned. Original, retry, and optional rerun calls share the same resolved
  sampling/reasoning controls; only the configured cap and optional rerun prompt
  differ. Policies are checked **before** any original request.
- Use a distinct `--run-name` for each configuration. The default name still
  includes model/prompt/sample but not the tuning knobs; its manifest rejects
  mismatched settings. Never delete a ledger to bypass this check.
- Legacy explicit presets and the legacy GLM default retain their original
  manifest shape. A historical non-GLM run that omitted `--reasoning` inherited
  `glm-low`; resume it with `--reasoning glm-low` to retain those settings.
  New non-GLM runs use `none` under `auto`.
- Both aggregate `summary.json` and its generated README record **requested**
  inference settings, not verified effective server settings. Timeout is not
  part of the generation-policy comparison.
- Retries handle `finish_reason=length`; they are not self-consistency voting
  and do not retry invalid diagnoses, malformed JSON with `stop`, or HTTP
  failures. Answers with one valid JSON object plus extra text are read by the
  parser's fallback (`src/llm/response_parsing.py`), not retried. Null `content` now retains its finish reason so reasoning-only
  truncations can follow this policy.
- For higher output budgets, first compare completion/failure rates and token
  cost. An 8K cutoff is not necessarily a reasoning loop; a larger cap can
  permit a legitimate answer but can also make a loop more expensive.
- A common temperature is a controlled experimental choice; provider-recommended
  settings are not proven optimal for medical coding. Keep settings fixed within
  each model's later prompt-objective comparisons. Use development cases for
  tuning, not the final held-out evaluation set.

## Sources and backend caveats

- [GLM-5.3 model card](https://huggingface.co/zai-org/GLM-5.3): effort levels and
  `clear_thinking`; no single universally optimal sampling recipe is specified.
- [SGLang GLM-5.3 reasoning example](https://docs.sglang.io/cookbook/autoregressive/GLM/GLM-5.3):
  passes effort and `clear_thinking` in `chat_template_kwargs`, as in the GLM
  example above. Top-level effort remains available for backends that consume it.
- [DeepSeek-V4.1-Flash model card](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash):
  native effort 1-100, benchmark effort 100, temperature 1 and top-p .95. Large
  benchmark generation budgets are not mandatory for this coding task.
- [DeepSeek hosted-API thinking guide](https://api-docs.deepseek.com/guides/thinking_mode/):
  categorical effort and request-level thinking toggle; temperature may be
  ignored in thinking mode. Its behavior is not assumed identical to Lumen's
  self-hosted deployment.

This update was tested offline with synthetic inputs and mocked SDK requests;
no live Lumen compatibility check or clinical inference was performed.
