#!/usr/bin/env python3
"""Export Attune pilot study CSV tables, JSON summary, and Slide-10 style multi-participant figure."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from attune.analytics import compute_study_overview  # noqa: E402
from attune.codebook import generate_data_dictionary_md  # noqa: E402
from attune.config import DEFAULT_DB_PATH  # noqa: E402
from attune.db import AttuneDB  # noqa: E402


def generate_perclos_fatigue_figure(overview: dict, out_png: Path) -> None:
    cohort = overview.get("cohort") or []
    xs, ys, colors = [], [], []
    palette = ["#1249FF", "#EA6A32", "#14A876", "#7C3AED", "#0EA5E9", "#E11D48"]
    fig, ax = plt.subplots(figsize=(6.4, 4.2))
    for idx, p in enumerate(cohort):
        col = palette[idx % len(palette)]
        px, py = [], []
        for obs in p.get("observations", []):
            if obs.get("pre_perclos_60s") is not None and obs.get("mental_fatigue_vas") is not None:
                px.append(obs["pre_perclos_60s"])
                py.append(obs["mental_fatigue_vas"])
        if px:
            ax.scatter(px, py, color=col, alpha=0.82, s=42, label=p["participant_id"])
            xs.extend(px)
            ys.extend(py)
            colors.append(col)
    if not xs:
        plt.close(fig)
        return
    ax.set_xlabel("Pre-prompt PERCLOS 60s (% of valid frames)", fontsize=10.5)
    ax.set_ylabel("Mental fatigue VAS (0–100)", fontsize=10.5)
    ax.set_title("Exploratory Multimodal Check: Pre-Prompt PERCLOS vs. Mental Fatigue", fontsize=11, fontweight="bold")
    ax.set_ylim(0, 100)
    ax.grid(color="#E5E9F0", linewidth=0.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(frameon=False, ncol=3, fontsize=9)
    fig.tight_layout()
    fig.savefig(out_png, dpi=180)
    plt.close(fig)


def generate_cohort_figure(overview: dict, out_png: Path) -> None:
    cohort = overview.get("cohort") or []
    if not cohort:
        return
    n = len(cohort)
    cols = min(3, max(1, n))
    rows = (n + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(4.2 * cols, 3.2 * rows), sharex=True, sharey=True)
    if rows == 1 and cols == 1:
        axes_flat = [axes]
    else:
        axes_flat = list(axes.flat)

    for idx, p in enumerate(cohort):
        ax = axes_flat[idx]
        for obs in p.get("observations", []):
            if obs.get("mental_fatigue_vas") is None:
                continue
            if obs.get("is_self_initiated"):
                ax.scatter(
                    obs["elapsed_min"],
                    obs["mental_fatigue_vas"],
                    facecolors="white",
                    edgecolors="#1E293B",
                    linewidths=1.8,
                    s=44,
                    zorder=4,
                )
            else:
                ax.scatter(
                    obs["elapsed_min"],
                    obs["mental_fatigue_vas"],
                    color=obs.get("activity_color", "#1249FF"),
                    alpha=0.88,
                    s=42,
                    zorder=3,
                )
        ax.set_title(f"{p['participant_id']} ({p['chronotype']})", fontsize=11, fontweight="bold")
        ax.set_xlim(0, 125)
        ax.set_ylim(0, 100)
        ax.set_xticks([0, 60, 120])
        ax.set_yticks([0, 50, 100])
        ax.grid(axis="y", color="#E5E9F0", linewidth=0.8)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    for idx in range(len(cohort), len(axes_flat)):
        axes_flat[idx].axis("off")

    fig.supxlabel("Elapsed work time (min)", fontsize=11)
    fig.supylabel("Mental fatigue VAS (0–100)", fontsize=11)
    fig.tight_layout()
    fig.savefig(out_png, dpi=180)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Attune pilot study datasets and plots.")
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="Path to Attune SQLite database")
    parser.add_argument("--out", default=str(PROJECT_ROOT / "exports"), help="Output directory")
    parser.add_argument("--exclude-demo", action="store_true", help="Exclude synthetic demo rows")
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    include_demo = not args.exclude_demo

    db = AttuneDB(args.db)
    try:
        for table in ("participants", "sessions", "checkins", "eye_samples", "context_events", "pvt_runs"):
            csv_data = db.export_table_csv(table, include_demo=include_demo)
            (out_dir / f"attune_{table}.csv").write_text(csv_data, encoding="utf-8")

        overview = compute_study_overview(db, include_demo=include_demo)
        (out_dir / "attune_study_overview.json").write_text(
            json.dumps(overview, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        (out_dir / "DATA_DICTIONARY.md").write_text(generate_data_dictionary_md(), encoding="utf-8")
        if overview["cohort"]:
            generate_cohort_figure(overview, out_dir / "cohort_fatigue_profile.png")
            generate_perclos_fatigue_figure(overview, out_dir / "multimodal_perclos_vs_fatigue.png")

        print(f"Exported study CSVs & overview to {out_dir}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
