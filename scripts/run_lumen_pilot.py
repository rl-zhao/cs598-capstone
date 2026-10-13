import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DERIVED_DIR = ROOT.parent / "data" / "derived"
sys.path.insert(0, str(ROOT))

from src.llm.lumen_client import code_encounter


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        type=Path,
        default=DERIVED_DIR / "pilot_encounters.jsonl",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=DERIVED_DIR / "glm_5_3_outputs.jsonl",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=5,
    )

    args = parser.parse_args()

    input_path = args.input
    output_path = args.output

    if not input_path.exists():
        raise FileNotFoundError(input_path)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    processed = 0

    with (
        input_path.open("r", encoding="utf-8") as infile,
        output_path.open("a", encoding="utf-8") as outfile,
    ):
        for line in infile:
            if processed >= args.limit:
                break

            line = line.strip()

            if not line:
                continue

            record = json.loads(line)
            hadm_id = record.get("hadm_id")

            print(
                f"[{processed + 1}/{args.limit}] "
                f"Processing hadm_id={hadm_id}"
            )

            try:
                result = code_encounter(record)

                output = {
                    "hadm_id": hadm_id,
                    "observed_diagnoses": record.get(
                        "observed_diagnoses",
                        [],
                    ),
                    "observed_procedures": record.get(
                        "observed_procedures",
                        [],
                    ),
                    "observed_drg": record.get(
                        "observed_drg",
                    ),
                    "model": result["model"],
                    "generated": result["parsed"],
                    "raw_response": result["raw_response"],
                }

                outfile.write(
                    json.dumps(
                        output,
                        ensure_ascii=False,
                    )
                    + "\n"
                )

                outfile.flush()

            except Exception as exc:
                print(
                    f"ERROR hadm_id={hadm_id}: {exc}"
                )

            processed += 1

    print()
    print(f"Finished {processed} encounters.")
    print(f"Output: {output_path}")


if __name__ == "__main__":
    main()
