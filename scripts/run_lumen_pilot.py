import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DERIVED_DIR = ROOT.parent / "data" / "derived"
sys.path.insert(0, str(ROOT))

from src.llm.lumen_client import MODEL, code_encounter


def done_sample_ids(path: Path) -> set:
    """Sample ids already written to the output file, so reruns do not pay twice."""
    if not path.exists():
        return set()

    done = set()

    with path.open("r", encoding="utf-8") as infile:
        for line in infile:
            line = line.strip()

            if line:
                done.add(json.loads(line).get("sample_id"))

    return done


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        type=Path,
        default=DERIVED_DIR / "llm_eval" / "llm_inputs.jsonl",
        help="Written by scripts/build_llm_dataset.py; records run in sample_order.",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Default: llm_eval/outputs_<model>.jsonl next to the input.",
    )

    parser.add_argument(
        "--model",
        default=MODEL,
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Number of new records to send (already-coded records are skipped).",
    )

    args = parser.parse_args()

    input_path = args.input
    output_path = args.output or input_path.parent / f"outputs_{args.model}.jsonl"

    if not input_path.exists():
        raise FileNotFoundError(input_path)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    done = done_sample_ids(output_path)
    processed = 0
    prompt_tokens = 0
    completion_tokens = 0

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
            sample_id = record.get("sample_id")

            if sample_id in done:
                continue

            print(
                f"[{processed + 1}/{args.limit}] "
                f"Processing {sample_id} with {args.model}"
            )

            try:
                result = code_encounter(record, model=args.model)
                usage = result["usage"]

                output = {
                    "sample_id": sample_id,
                    "hadm_id": record.get("hadm_id"),
                    "model": result["model"],
                    "generated": result["parsed"],
                    "raw_response": result["raw_response"],
                    "finish_reason": result["finish_reason"],
                    "usage": usage,
                }

                outfile.write(
                    json.dumps(
                        output,
                        ensure_ascii=False,
                    )
                    + "\n"
                )

                outfile.flush()
                prompt_tokens += usage["prompt_tokens"] or 0
                completion_tokens += usage["completion_tokens"] or 0

            except Exception as exc:
                print(
                    f"ERROR {sample_id}: {exc}"
                )

            processed += 1

    print()
    print(f"Finished {processed} encounters.")
    print(f"Tokens: {prompt_tokens:,} prompt, {completion_tokens:,} completion")
    print(f"Output: {output_path}")


if __name__ == "__main__":
    main()
