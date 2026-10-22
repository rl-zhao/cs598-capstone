import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.llm.lumen_client import MODEL, get_client


def main():
    # Reads LUMEN_API_KEY from the environment or the repository's .env.
    client = get_client()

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
