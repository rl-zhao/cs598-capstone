"""Prompt conditions for the LLM coding runs.

Each condition is a complete system prompt, including the JSON response schema
that ``evaluation.code_validation.extract_coding`` reads. Add new conditions here
(or pass ``--prompt-file`` to ``scripts/run_pipeline.py``); keep ``neutral``
unchanged, because existing run manifests pin its SHA-256.
"""

NEUTRAL_PROMPT = """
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


PROMPTS = {
    "neutral": NEUTRAL_PROMPT,
}

# Model-specific request options sent as ``extra_body``. "glm-low" is what all runs so far used.
REASONING_OPTIONS = {
    "glm-low": {"thinking": {"type": "enabled"}, "reasoning_effort": "low"},
    "none": None,
}
