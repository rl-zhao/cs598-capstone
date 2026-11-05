"""Codebook-context ablation of the frozen full-diagnosis prompts."""

from llm.pneumonia_full_prompts import render_prompt as render_with_codebook


def render_prompt(condition: str) -> str:
    # Derive from the frozen renderer so objectives, clinical rules and JSON
    # contract cannot drift. Remove only the menu and its usage instructions.
    prompt = render_with_codebook({"entries": []}, condition)
    start = prompt.index("SHARED COHORT-SPECIFIC CODING REFERENCE\n")
    end = prompt.index("No reference diagnosis lists,", start)
    prompt = prompt[:start] + prompt[end:]
    start = prompt.index("CODEBOOK (P =")
    end = prompt.index("RESPONSE FORMAT\n", start)
    prompt = prompt[:start] + prompt[end:]
    return prompt.replace(" Do not copy all codebook candidates.", "")
