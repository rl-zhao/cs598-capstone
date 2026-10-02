import os

from openai import OpenAI


MODEL = "glm-5.3"
BASE_URL = "https://lumen.ncsa.illinois.edu/v1"


def main():
    api_key = os.environ.get("LUMEN_API_KEY")

    if not api_key:
        raise RuntimeError(
            "LUMEN_API_KEY is not set. "
            "Run: export LUMEN_API_KEY='sk_...'"
        )

    client = OpenAI(
        base_url=BASE_URL,
        api_key=api_key,
    )

    models = client.models.list()
    model_ids = [model.id for model in models.data]

    print("Available models:")
    for model_id in model_ids:
        print(f"  {model_id}")

    if MODEL not in model_ids:
        raise RuntimeError(
            f"{MODEL} is not available to this account. "
            "Check Lumen -> Profile -> Models."
        )

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {
                "role": "user",
                "content": "Reply with exactly: Lumen connection successful",
            }
        ],
        temperature=0,
        max_tokens=50,
    )

    print()
    print(response.choices[0].message.content)


if __name__ == "__main__":
    main()
