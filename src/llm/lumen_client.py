import json
import os
import time
from pathlib import Path

from openai import (
    APIConnectionError,
    APIStatusError,
    OpenAI,
    RateLimitError,
)

from .api_key import load_api_key


BASE_URL = "https://lumen.ncsa.illinois.edu/v1"
MODEL = "glm-5.3"


SYSTEM_PROMPT = """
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


def get_client(env_file: Path | None = None) -> OpenAI:
    # An exported LUMEN_API_KEY wins; otherwise it is read from the ignored .env.
    load_api_key(env_file)

    return OpenAI(
        base_url=BASE_URL,
        api_key=os.environ["LUMEN_API_KEY"],
    )


def build_clinical_prompt(record: dict) -> str:
    # Records from notebooks/llm_sample.ipynb carry the model-visible fields
    # under "input"; reference codes and DRGs live in a separate file.
    clinical_record = record.get("input") or {
        "age": record.get("age"),
        "sex": record.get("sex"),
        "discharge_summary": record.get("discharge_summary"),
        "structured_data": record.get("structured_data", {}),
    }

    return (
        "Analyze the following inpatient clinical record.\n\n"
        + json.dumps(
            clinical_record,
            indent=2,
            ensure_ascii=False,
        )
    )


def parse_json_response(text: str) -> dict:
    text = text.strip()

    if text.startswith("```"):
        lines = text.splitlines()

        if lines:
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        text = "\n".join(lines)

        if text.lstrip().startswith("json"):
            text = text.lstrip()[4:].lstrip()

    return json.loads(text)


def code_encounter(
    record: dict,
    max_retries: int = 5,
    model: str = MODEL,
    client: OpenAI | None = None,
) -> dict:
    client = client if client is not None else get_client()

    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": SYSTEM_PROMPT,
                    },
                    {
                        "role": "user",
                        "content": build_clinical_prompt(record),
                    },
                ],
                temperature=0,
                max_tokens=8000,
                extra_body={
                    "thinking": {"type": "enabled"},
                    "reasoning_effort": "low",
                },
            )

            raw_text = response.choices[0].message.content

            try:
                parsed = parse_json_response(raw_text)
            except json.JSONDecodeError:
                parsed = None

            usage = response.usage

            return {
                "model": model,
                "parsed": parsed,
                "raw_response": raw_text,
                "finish_reason": response.choices[0].finish_reason,
                "usage": {
                    "prompt_tokens": getattr(usage, "prompt_tokens", None),
                    "completion_tokens": getattr(usage, "completion_tokens", None),
                },
            }

        except (RateLimitError, APIConnectionError, APIStatusError) as exc:
            if attempt == max_retries - 1:
                raise

            wait_seconds = 2 ** attempt

            print(
                f"Lumen request failed: {exc}. "
                f"Retrying in {wait_seconds}s..."
            )

            time.sleep(wait_seconds)

    raise RuntimeError("Lumen request failed after all retries.")
