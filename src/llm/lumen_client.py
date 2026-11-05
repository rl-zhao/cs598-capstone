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
from .inference_options import REASONING_OPTIONS
from .prompts import PROMPTS


BASE_URL = "https://lumen.ncsa.illinois.edu/v1"
MODEL = "glm-5.3"


SYSTEM_PROMPT = PROMPTS["neutral"]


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

    prompt = (
        "Analyze the following inpatient clinical record.\n\n"
        + json.dumps(
            clinical_record,
            indent=2,
            ensure_ascii=False,
        )
    )

    # The harness goes here, not in the system prompt, so the locked prompt hashes are unaffected.
    if record.get("code_reference"):
        prompt += "\n\n" + record["code_reference"]

    return prompt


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
    system_prompt: str = SYSTEM_PROMPT,
    extra_body: dict | None = REASONING_OPTIONS["glm-low"],
    max_tokens: int = 8000,
    temperature: float = 0,
    top_p: float | None = None,
    seed: int | None = None,
) -> dict:
    client = client if client is not None else get_client()
    sampling = {key: value for key, value in {"top_p": top_p, "seed": seed}.items() if value is not None}

    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": system_prompt,
                    },
                    {
                        "role": "user",
                        "content": build_clinical_prompt(record),
                    },
                ],
                temperature=temperature,
                max_tokens=max_tokens,
                extra_body=extra_body,
                **sampling,
            )

            raw_text = response.choices[0].message.content

            try:
                parsed = parse_json_response(raw_text) if isinstance(raw_text, str) else None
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
