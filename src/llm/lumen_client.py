import json
import os
import time

from openai import (
    APIConnectionError,
    APIStatusError,
    OpenAI,
    RateLimitError,
)


BASE_URL = "https://lumen.ncsa.illinois.edu/v1"
MODEL = "glm-5.3"


SYSTEM_PROMPT = """
You are assisting with a research project on automated inpatient
medical coding.

Given only the clinical evidence supplied in the patient record,
identify ICD-10-CM diagnosis codes and ICD-10-PCS procedure codes
that are supported by the documentation.

Do not invent clinical facts that are not present in the record.
If there is insufficient evidence for a code, mark it as uncertain.

For every code, provide:
1. the code
2. a short description
3. evidence from the clinical record supporting the code
4. a confidence score from 0 to 1

Return only valid JSON using this structure:

{
  "diagnoses": [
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
  ]
}
""".strip()


def get_client() -> OpenAI:
    api_key = os.environ.get("LUMEN_API_KEY")

    if not api_key:
        raise RuntimeError("LUMEN_API_KEY is not set.")

    return OpenAI(
        base_url=BASE_URL,
        api_key=api_key,
    )


def build_clinical_prompt(record: dict) -> str:
    clinical_record = {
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
) -> dict:
    client = get_client()

    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(
                model=MODEL,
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

            return {
                "model": MODEL,
                "parsed": parsed,
                "raw_response": raw_text,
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
