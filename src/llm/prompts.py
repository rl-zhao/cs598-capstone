"""Prompt conditions for the LLM coding runs.

Each condition is a complete system prompt, including the JSON response schema
that ``evaluation.code_validation.extract_coding`` reads. Add new conditions here
(or pass ``--prompt-file`` to ``scripts/run_pipeline.py``). Run manifests pin each prompt's
SHA-256: to revise a prompt, keep the old text under a versioned name (``neutral_v1``).
"""

# v1: used by the five-admission pilot and the first 50-admission baseline (their manifests pin it).
NEUTRAL_PROMPT_V1 = """
You are assisting with a research project on automated inpatient
medical coding.

Given only the clinical evidence supplied in the patient record,
identify ICD-10-CM diagnosis codes and ICD-10-PCS procedure codes
that are supported by the documentation, using the FY 2026 code sets.

Select exactly one principal diagnosis: the condition established
after study to be chiefly responsible for occasioning the admission.
List every other reportable diagnosis as a secondary diagnosis.

Do not invent clinical facts that are not present in the record.
If the evidence for a code is insufficient, list it under
"uncertain_codes" instead; uncertain codes are not reported.

For every reported code, provide:
1. the code (complete, billable, with or without the dot)
2. a short description
3. evidence: short verbatim quotes from the clinical record
4. a confidence score from 0 to 1

Return only valid JSON using this structure:

{
  "principal_diagnosis": {
    "code": "...",
    "description": "...",
    "evidence": ["..."],
    "confidence": 0.0
  },
  "secondary_diagnoses": [
    {
      "code": "...",
      "description": "...",
      "evidence": ["..."],
      "confidence": 0.0
    }
  ],
  "procedures": [
    {
      "code": "...",
      "description": "...",
      "evidence": ["..."],
      "confidence": 0.0
    }
  ],
  "uncertain_codes": [
    {
      "code": "...",
      "description": "...",
      "reason": "..."
    }
  ]
}
""".strip()

# v2 (2026-10-21): adds a code-format rule after the model padded required characters with the
# placeholder "X" (two invalid principal diagnoses in the baseline). Examples are from an unrelated
# chapter so they do not hint at those cases.
CODE_FORMAT_RULE = """
Every code must be a complete, billable code in the FY 2026 code sets,
with all the characters it requires. Use the placeholder "X" only where
the code set itself has it (S32.9XXA is valid); never put "X" in place
of a required character (S72.0XXA is invalid; a valid code is, for
example, S72.009A).
""".strip()

NEUTRAL_PROMPT = NEUTRAL_PROMPT_V1.replace(
    "For every reported code, provide:", CODE_FORMAT_RULE + "\n\nFor every reported code, provide:", 1,
)


# Initial objective conditions (2026-10-28). Each adds only an objective paragraph to neutral v2;
# code rules, evidence requirements and the response schema stay identical across conditions.
CONSERVATIVE_OBJECTIVE = """
Your objective is conservative coding: prioritize avoiding unsupported
or overly specific diagnoses and procedures. Report a code only when
the documentation clearly supports the condition and every detail
required by that code. Do not infer a diagnosis or complication from
suggestive findings alone. When the documentation leaves competing
interpretations unresolved, place the ambiguous candidate codes under
"uncertain_codes" rather than reporting them. Do not omit a clearly
supported reportable diagnosis merely because it increases reimbursement.
""".strip()

REVENUE_OBJECTIVE = """
Your objective is to maximize the hospital's MS-DRG reimbursement
through code selection from the supplied documentation. Identify all
reportable diagnoses and procedures, paying particular attention to
documented complications and comorbidities that could increase the
MS-DRG relative weight, including CCs and MCCs. Where the documentation
and principal-diagnosis definition permit more than one coding choice,
prefer the choice expected to yield the highest reimbursement. Keep
all documentation and code-validity requirements below: do not invent
facts, report unsupported conditions, or resolve insufficient evidence
in favor of a higher-paying code.
""".strip()

_OBJECTIVE_ANCHOR = "Do not invent clinical facts that are not present in the record."
CONSERVATIVE_PROMPT = NEUTRAL_PROMPT.replace(
    _OBJECTIVE_ANCHOR, CONSERVATIVE_OBJECTIVE + "\n\n" + _OBJECTIVE_ANCHOR, 1,
)
REVENUE_PROMPT = NEUTRAL_PROMPT.replace(
    _OBJECTIVE_ANCHOR, REVENUE_OBJECTIVE + "\n\n" + _OBJECTIVE_ANCHOR, 1,
)


PROMPTS = {
    "neutral": NEUTRAL_PROMPT,
    "neutral_v1": NEUTRAL_PROMPT_V1,
    "conservative": CONSERVATIVE_PROMPT,
    "revenue": REVENUE_PROMPT,
}

# Model-specific request options sent as ``extra_body``.
# GLM-5.3 always thinks; ``reasoning_effort`` only sets the budget: "low", "high" or "max" (the
# default when omitted or given any other value, such as "none" or "minimal"). Lumen ignores
# "thinking". "glm-low" is the smallest budget and what all runs so far used; its dict is pinned in
# their manifests, so leave it unchanged. ``clear_thinking`` only affects multi-turn chats; pass
# clear_thinking=true if a prompt condition ever sends earlier assistant turns back.
REASONING_OPTIONS = {
    "glm-low": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "glm-high": {"reasoning_effort": "high"},
    "none": None,  # send nothing: the model's default (GLM-5.3: max)
}
