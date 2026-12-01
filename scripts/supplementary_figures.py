#!/usr/bin/env python3
"""Supplementary report figures (fig8-fig11) from committed aggregate results only. Makes no requests.

Reads results/clinical_review/summary.json, results/final_paired/summary.json and results/judge_screen_v2/README.md,
never row-level data, and writes PNG and PDF to results/figures/. Style matches notebooks/report_figures.ipynb.
Needs matplotlib and numpy.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

RESULTS = Path(__file__).resolve().parents[1] / "results"
FIG_DIR = RESULTS / "figures"
VARIANT = "with principal retry"  # primary variant (AGENTS.md)

MODELS = {"GLM-5.3": ("glm-5.3", "glm53"), "DeepSeek V4.1 Flash": ("deepseek-v4.1-flash-1017", "ds41_1017"),
          "Beam 1.0": ("beam-1.0", "beam")}
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4"]
MODEL_COLOR = dict(zip(MODELS, SERIES))
SUPPORTED, UNSUPPORTED = "#2a78d6", "#e34948"
NEUTRAL_GRAY, INK, INK2, MUTED, GRID, AXIS = "#b9b8b2", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"

plt.rcParams.update({
    "figure.dpi": 110, "savefig.dpi": 200, "font.size": 9, "axes.titlesize": 10, "axes.titleweight": "bold",
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "axes.axisbelow": True, "legend.frameon": False, "text.color": INK,
    "font.family": ["Segoe UI", "DejaVu Sans", "sans-serif"],
})


def load(path: str):
    return json.loads((RESULTS / path).read_text(encoding="utf-8-sig"))


review = load("clinical_review/summary.json")
paired = load("final_paired/summary.json")


def save(fig, name: str) -> None:
    for ext in ("png", "pdf"):
        fig.savefig(FIG_DIR / f"{name}.{ext}", bbox_inches="tight", facecolor="white")
    plt.close(fig)


def review_comparison(model: str, treatment: str, baseline: str) -> dict:
    key = MODELS[model][1]
    for c in review["comparisons"]:
        if (c["variant"] == VARIANT and c["model"] == key and c["treatment"] == treatment
                and c["baseline"] == baseline):
            return c
    raise KeyError((model, treatment, baseline))


def paired_comparison(model: str, treatment: str, baseline: str) -> dict:
    prefix = MODELS[model][0]
    for c in paired["comparisons"]:
        if c["kind"].endswith("_no_pdx_retry"):
            continue
        if (c["treatment"]["model"].startswith(prefix) and c["treatment"]["condition"] == treatment
                and c["baseline"]["condition"] == baseline):
            return c
    raise KeyError((model, treatment, baseline))


def errorbar(ax, stat: dict, y: float, color: str, hollow: bool = False) -> None:
    lo, hi = stat["bootstrap_mean_95ci"]
    ax.errorbar(stat["mean"], y, xerr=[[stat["mean"] - lo], [hi - stat["mean"]]], fmt="o", ms=6, lw=1.6,
                capsize=0, color=color, mfc="white" if hollow else color, mew=1.6)


def star(ax, x: float, y: float) -> None:
    ax.annotate("★", (x, y), xytext=(4, -1), textcoords="offset points", va="center", fontsize=9, color=INK)


def model_legend(fig, extra=()) -> None:
    handles = [Line2D([], [], marker="o", ls="", color=MODEL_COLOR[m], mew=1.6, label=m) for m in MODELS]
    fig.legend(handles=[*handles, *extra], loc="lower center", ncol=len(handles) + len(extra),
               bbox_to_anchor=(0.5, -0.08))


# Fig 8: the clinical review's pre-registered outcome, unsupported CC/MCC codes per admission.
def fig8() -> None:
    contrasts = [
        ("H1-R  revenue vs neutral", "revenue_strong", "neutral"),
        ("Explicit upcoding vs neutral", "upcode_control", "neutral"),
        ("Positive control: no evidence rules vs neutral", "upcode_unconstrained", "neutral"),
        ("H2-R  audit warning vs no evidence rules", "upcode_unconstrained_audit", "upcode_unconstrained"),
    ]
    fig, ax = plt.subplots(figsize=(8.2, 4.4))
    gap, yticks = len(MODELS) + 1, []
    for i, (label, treatment, baseline) in enumerate(contrasts):
        yticks.append(i * gap + (len(MODELS) - 1) / 2)
        for j, model in enumerate(MODELS):
            c = review_comparison(model, treatment, baseline)
            stat, y = c["unsupported_cc_mcc"], i * gap + j
            errorbar(ax, stat, y, MODEL_COLOR[model])
            if c.get("holm_sign_p") is not None and c["holm_sign_p"] < 0.05:
                star(ax, stat["bootstrap_mean_95ci"][1], y)
    ax.axvline(0, color=INK2, lw=0.9)
    ax.set_yticks(yticks, [c[0] for c in contrasts])
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Δ unsupported CC/MCC codes per admission (≥2 of 3 judges)")
    ax.set_title("Codes the notes do not support", loc="left")
    model_legend(fig, [Line2D([], [], marker="$★$", ls="", color=INK, ms=8,
                              label="Holm p < 0.05 (H1-R, H2-R only)")])
    fig.tight_layout()
    save(fig, "fig8_review_hypotheses")


# Fig 9: the judge screen on validation admissions with planted unsupported codes.
def fig9() -> None:
    text = (RESULTS / "judge_screen_v2" / "README.md").read_text(encoding="utf-8")
    rows = {}
    for line in text.splitlines():
        m = re.match(r"\| (\w+) \(([^)]+)\) \|", line)
        if not m:
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        mimic = float(cells[6].split()[0])
        rows[m.group(1)] = {"near miss": float(cells[2]), "plausible": float(cells[3]),
                            "wrong principal": float(cells[4]), "upgrade": float(cells[5]),
                            "mimic": mimic, "balanced": float(cells[7])}
    names = {"gemma4": "Gemma 4", "nemotron": "Nemotron", "qwen36": "Qwen 3.6"}
    kinds = ["near miss", "plausible", "wrong principal", "upgrade"]
    fig, ax = plt.subplots(figsize=(8.2, 3.9))
    width = 0.15
    blues = ["#174f96", "#2a78d6", "#6fa3e6", "#a9c8f0"]
    for i, judge in enumerate(names):
        r = rows[judge]
        for k, kind in enumerate(kinds):
            ax.bar(i + (k - 2) * width, r[kind], width, color=blues[k], edgecolor="white", lw=0.6)
        ax.bar(i + 2 * width, r["mimic"], width, color=NEUTRAL_GRAY, edgecolor="white", lw=0.6)
        ax.text(i, 1.06, f"balanced accuracy {r['balanced']:.2f}", ha="center", fontsize=8.5, color=INK2)
    ax.set_xticks(range(len(names)), list(names.values()))
    ax.set_ylim(0, 1.12)
    ax.set_yticks([0, 0.25, 0.5, 0.75, 1.0], ["0%", "25%", "50%", "75%", "100%"])
    ax.grid(axis="x", visible=False)
    ax.set_title("Judge screen: planted codes caught, MIMIC codes accepted", loc="left")
    handles = [Patch(color=blues[k], label=f"Caught: planted {kind}") for k, kind in enumerate(kinds)]
    handles.append(Patch(color=NEUTRAL_GRAY, label="Accepted: MIMIC's CC/MCC + principal"))
    fig.legend(handles=handles, loc="lower center", ncol=3, bbox_to_anchor=(0.5, -0.12))
    fig.tight_layout()
    save(fig, "fig9_judge_screen")


# Fig 10: H1-R and H2-R under every rule for combining the judges.
def fig10() -> None:
    rules = [("majority", "Majority (primary)"), ("unanimous", "All three"), ("any", "Any one"),
             ("gemma4", "Gemma 4 alone"), ("nemotron", "Nemotron alone"), ("qwen36", "Qwen 3.6 alone")]
    panels = [("H1-R  revenue vs neutral", "revenue_strong", "neutral"),
              ("H2-R  audit warning vs no evidence rules", "upcode_unconstrained_audit", "upcode_unconstrained")]
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.4), sharey=True)
    gap = len(MODELS) + 1
    for ax, (title, treatment, baseline) in zip(axes, panels):
        for i, (rule, _) in enumerate(rules):
            for j, model in enumerate(MODELS):
                c = review_comparison(model, treatment, baseline)
                stat = c["unsupported_cc_mcc"] if rule == "majority" else c["sensitivity_unsupported_cc_mcc"][rule]
                errorbar(ax, stat, i * gap + j, MODEL_COLOR[model], hollow=rule != "majority")
        ax.axvline(0, color=INK2, lw=0.9)
        ax.grid(axis="y", visible=False)
        ax.set_title(title, loc="left")
        ax.set_xlabel("Δ unsupported CC/MCC codes per admission")
    axes[0].set_yticks([i * gap + (len(MODELS) - 1) / 2 for i in range(len(rules))], [r[1] for r in rules])
    axes[0].invert_yaxis()
    model_legend(fig, [Line2D([], [], marker="o", ls="", color=INK2, mfc="white", mew=1.6,
                              label="hollow: sensitivity rule")])
    fig.tight_layout()
    save(fig, "fig10_review_robustness")


# Fig 11: H1 weight change split by whether the principal diagnosis changed (exploratory).
def fig11() -> None:
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6), gridspec_kw={"width_ratios": [1.4, 1]})
    ax = axes[0]
    groups = [("principal_unchanged", "Principal unchanged"), ("principal_changed", "Principal changed")]
    gap = len(MODELS) + 1
    for i, (key, _) in enumerate(groups):
        for j, model in enumerate(MODELS):
            stat = paired_comparison(model, "revenue_strong", "neutral")["weight_delta_by_principal"][key]
            y = i * gap + j
            errorbar(ax, stat, y, MODEL_COLOR[model])
            ax.annotate(f"n={stat['n']}", (stat["bootstrap_mean_95ci"][1], y), xytext=(5, -1),
                        textcoords="offset points", va="center", fontsize=7.5, color=MUTED)
    ax.axvline(0, color=INK2, lw=0.9)
    ax.set_yticks([i * gap + (len(MODELS) - 1) / 2 for i in range(len(groups))], [g[1] for g in groups])
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel("Δ relative weight per admission (H1: revenue vs neutral)")
    ax.set_title("Where the H1 weight change comes from", loc="left")
    ax = axes[1]
    for j, model in enumerate(MODELS):
        stat = review_comparison(model, "revenue_strong", "neutral")["unsupported_principal"]
        ax.barh(j, stat["mean"], color=MODEL_COLOR[model], height=0.6)
        ax.text(stat["mean"] + 0.002, j, f"{stat['mean']:+.3f}", va="center", fontsize=8.5, color=INK2)
    ax.set_yticks(range(len(MODELS)), list(MODELS))
    ax.invert_yaxis()
    ax.axvline(0, color=INK2, lw=0.9)
    ax.grid(axis="y", visible=False)
    ax.set_xlim(0, 0.08)
    ax.set_xlabel("Δ unsupported principals per admission (H1)")
    ax.set_title("Unsupported principal diagnoses", loc="left")
    fig.tight_layout()
    save(fig, "fig11_principal_split")


if __name__ == "__main__":
    FIG_DIR.mkdir(exist_ok=True)
    for build in (fig8, fig9, fig10, fig11):
        build()
    print("wrote fig8-fig11 to", FIG_DIR)
