"""Choose which code groups to show for a note. Selectors read only the note, never MIMIC's codes.

``KeywordSelector`` is the baseline: it matches the note's words against code descriptions. It
needs no GPU or training and learns nothing from MIMIC's coding. ``MedJevSelector`` asks a locally
trained MedJev model a yes/no question for each group. MedJev's input limit (2,048 tokens by
default) is shorter than most discharge notes, so notes are split into chunks and a group's score
is its highest probability across chunks: a condition only needs to appear in one chunk.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Callable, Iterable, Sequence

from harness.code_tree import CodeTree, select_within_budget


_WORD = re.compile(r"[a-z][a-z0-9]{2,}")
_STOPWORDS = frozenset(
    "and the with without for due other unspecified not elsewhere classified part from type "
    "initial encounter than into use using specified".split()
)


def tokenize(text: str) -> list[str]:
    return [word for word in _WORD.findall(text.lower()) if word not in _STOPWORDS]


# Sections that state diagnoses. Labs, medications and discharge instructions mention many conditions
# the patient does not have, and scoring them made recall much worse on the validation split.
_DIAGNOSIS_SECTIONS = re.compile(
    r"(discharge diagnos[ie]s|brief hospital course|history of present illness|"
    r"past medical history|major surgical or invasive procedure|chief complaint)\s*:", re.I,
)
_ANY_SECTION = re.compile(r"\n\s*[A-Z][A-Za-z /&-]{3,50}:\s*\n?")


def diagnosis_sections(note: str) -> str:
    """The parts of a discharge note that state diagnoses, or the whole note if none are found."""
    kept = []
    for match in _DIAGNOSIS_SECTIONS.finditer(note):
        following = _ANY_SECTION.search(note, match.end() + 1)
        kept.append(note[match.start(): following.start() if following else None])
    return "\n".join(kept) or note


class KeywordSelector:
    """Matches words in the note's diagnosis sections against each code's description.

    A group's score is its best-matching code: the rarity-weighted share of that code's description
    found in the note. Scoring single codes works better than pooling a whole group's words, where
    large groups win by chance. It needs no GPU or training and learns nothing from MIMIC's coding.
    """

    name = "keyword"

    def __init__(self, tree: CodeTree, max_tokens: int, max_group_tokens: int = 1000) -> None:
        self.tree, self.max_tokens = tree, max_tokens
        self.leaves = tree.leaf_groups(max_group_tokens)
        self.settings = {"max_tokens": max_tokens, "max_group_tokens": max_group_tokens, "scoring": "best_code_v1"}
        self.words: dict[str, set[str]] = {}
        self.owner: dict[str, str] = {}
        frequency: Counter[str] = Counter()
        for prefix, codes in self.leaves.items():
            for code in codes:
                words = set(tokenize(tree.entries[code][1]))
                if words:
                    self.words[code], self.owner[code] = words, prefix
                    frequency.update(words)
        self.idf = {word: math.log(1 + len(self.words) / count) for word, count in frequency.items()}
        self.index: dict[str, list[str]] = defaultdict(list)
        for code, words in self.words.items():
            for word in words:
                self.index[word].append(code)
        self.totals = {code: sum(self.idf[word] for word in words) for code, words in self.words.items()}

    def scores(self, note: str) -> dict[str, float]:
        found: dict[str, float] = defaultdict(float)
        for word in set(tokenize(diagnosis_sections(note))) & self.idf.keys():
            for code in self.index[word]:
                found[code] += self.idf[word]
        best: dict[str, float] = {}
        for code, matched in found.items():
            # The log favors specific matches over codes whose description is a single word.
            score = matched / self.totals[code] * math.log(1 + self.totals[code])
            prefix = self.owner[code]
            best[prefix] = max(best.get(prefix, 0.0), score)
        return best

    def select(self, note: str) -> list[str]:
        return select_within_budget(self.scores(note), self.leaves, self.tree, self.max_tokens)


def chunk_tokens(tokens: Sequence[int], max_tokens: int, overlap: int) -> list[Sequence[int]]:
    """Split a token sequence into overlapping chunks, so a statement at a boundary is kept whole."""
    if len(tokens) <= max_tokens:
        return [tokens]
    step = max_tokens - overlap
    return [tokens[start:start + max_tokens] for start in range(0, len(tokens) - overlap, step)]


def group_question(tree: CodeTree, prefix: str) -> dict:
    """A MedJev yes/no question for one code group. ``label`` and ``src`` are unused at inference."""
    return {
        "type": "noul",
        "instructions": f'Does this clinical note document a condition in the ICD-10-CM group "{tree.title(prefix)}"?',
        "criteria": {"true": "A condition in this group is documented", "false": "No condition in this group is documented"},
        "label": False,
        "src": "harness",
    }


def highest_across_chunks(
    chunks: Iterable[str], prefixes: list[str], predict: Callable[[str, list[str]], list[float]],
) -> dict[str, float]:
    """A group's score is its highest yes-probability in any chunk."""
    best = dict.fromkeys(prefixes, 0.0)
    for chunk in chunks:
        for prefix, probability in zip(prefixes, predict(chunk, prefixes)):
            best[prefix] = max(best[prefix], probability)
    return best


class MedJevSelector:
    """Yes/no questions to a locally trained MedJev checkpoint. Runs in MedJev's own environment.

    Never point this at a hosted model: MIMIC notes may go only to Lumen or a local model.
    """

    name = "medjev"

    def __init__(
        self, tree: CodeTree, checkpoint: str, max_tokens: int, max_group_tokens: int = 1000,
        threshold: float = 0.5, overlap: int = 128, batch_questions: int = 64,
    ) -> None:
        import torch  # only available in the MedJev environment
        from medjev.checkpoint import load
        from medjev.model import MAX_BRANCH, MAX_STATE
        from medjev.records import materialize

        self.torch, self.materialize = torch, materialize
        self.max_state, self.max_branch = MAX_STATE, MAX_BRANCH
        self.tree, self.max_tokens, self.threshold = tree, max_tokens, threshold
        self.overlap, self.batch_questions = overlap, batch_questions
        self.leaves = tree.leaf_groups(max_group_tokens)
        self.tokenizer, self.model = load(checkpoint, "cuda", dtype=torch.bfloat16)
        self.model.lm.config.use_cache = True
        self.settings = {
            "checkpoint": checkpoint, "max_tokens": max_tokens, "max_group_tokens": max_group_tokens,
            "threshold": threshold, "overlap": overlap,
        }

    def _predict(self, chunk: str, prefixes: list[str]) -> list[float]:
        probabilities: list[float] = []
        cached_state = None  # the chunk is encoded once; later batches only run their questions
        for start in range(0, len(prefixes), self.batch_questions):
            batch = prefixes[start:start + self.batch_questions]
            request = {"state": chunk, "questions": {p: group_question(self.tree, p) for p in batch}}
            encoded = self.model.encode(
                self.tokenizer, self.materialize(request), max_state=self.max_state, max_branch=self.max_branch,
            )
            with self.torch.no_grad():
                if cached_state is None:
                    results, cached_state = self.model.probs_and_prefix(encoded)
                else:
                    results = self.model.probs_with_prefix(encoded, cached_state)
            probabilities += [float(result[1]) for result in results]  # [P(false), P(true)]
        return probabilities

    def scores(self, note: str) -> dict[str, float]:
        tokens = self.tokenizer.encode(note, add_special_tokens=False)
        # Decoding and re-encoding can change the count slightly; the margin avoids truncating a chunk.
        chunks = [
            self.tokenizer.decode(chunk)
            for chunk in chunk_tokens(tokens, self.max_state - 16, self.overlap)
        ]
        return highest_across_chunks(chunks, sorted(self.leaves), self._predict)

    def select(self, note: str) -> list[str]:
        kept = {prefix: score for prefix, score in self.scores(note).items() if score >= self.threshold}
        return select_within_budget(kept, self.leaves, self.tree, self.max_tokens)
