#!/usr/bin/env python3
"""
compare_rms_hist.py — Compare MintPy rms_timeseriesResidual_ramp.txt files via
histograms, box-and-whisker plots, and non-parametric variance/scale tests
(Fligner-Killeen & Brown-Forsythe Levene tests, the non-parametric equivalents
to the F-test for equality of variance).
"""

from datetime import datetime
import argparse
import os
import matplotlib.pyplot as plt
import numpy as np
from scipy import stats


def read_mintpy_rms_txt(filepath: str) -> tuple[list[str], np.ndarray]:
    """Read dates and RMS residual values (in meters) from MintPy's rms_*.txt file."""
    if not os.path.isfile(filepath):
        raise FileNotFoundError(f"RMS file not found: {filepath}")

    dates = []
    rms_vals = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                try:
                    val = float(parts[1])
                    if np.isfinite(val):
                        dates.append(parts[0])
                        rms_vals.append(val)
                except ValueError:
                    continue

    return dates, np.array(rms_vals, dtype=float)


def compute_nonparametric_stats(
    dates1: list[str],
    rms1_mm: np.ndarray,
    dates2: list[str],
    rms2_mm: np.ndarray,
) -> dict:
    """Compute non-parametric scale (variance) and location tests."""
    fk_stat, fk_p = stats.fligner(rms1_mm, rms2_mm, center="median")
    bf_stat, bf_p = stats.levene(rms1_mm, rms2_mm, center="median")

    map1 = dict(zip(dates1, rms1_mm))
    map2 = dict(zip(dates2, rms2_mm))
    common_dates = sorted(set(map1.keys()) & set(map2.keys()))

    if len(common_dates) >= 5 and len(common_dates) == len(rms1_mm) == len(rms2_mm):
        paired1 = np.array([map1[d] for d in common_dates])
        paired2 = np.array([map2[d] for d in common_dates])
        loc_stat, loc_p = stats.wilcoxon(paired1, paired2)
        loc_test_name = "Wilcoxon signed-rank (paired)"
    else:
        loc_stat, loc_p = stats.mannwhitneyu(rms1_mm, rms2_mm, alternative="two-sided")
        loc_test_name = "Mann-Whitney U"

    iqr1 = float(np.percentile(rms1_mm, 75) - np.percentile(rms1_mm, 25))
    iqr2 = float(np.percentile(rms2_mm, 75) - np.percentile(rms2_mm, 25))
    mad1 = float(stats.median_abs_deviation(rms1_mm, scale="normal"))
    mad2 = float(stats.median_abs_deviation(rms2_mm, scale="normal"))

    return {
        "fk_stat": float(fk_stat),
        "fk_p": float(fk_p),
        "bf_stat": float(bf_stat),
        "bf_p": float(bf_p),
        "loc_test_name": loc_test_name,
        "loc_stat": float(loc_stat),
        "loc_p": float(loc_p),
        "iqr1": iqr1,
        "iqr2": iqr2,
        "mad1": mad1,
        "mad2": mad2,
        "n_common": len(common_dates),
    }


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Compare two MintPy rms_timeseriesResidual_ramp.txt files using "
            "histograms, box-and-whisker plots, and non-parametric variance tests."
        )
    )
    parser.add_argument(
        "file1",
        nargs="?",
        default="mintpy100/rms_timeseriesResidual_ramp.txt",
        help="Path to first RMS file (default: mintpy100/rms_timeseriesResidual_ramp.txt)",
    )
    parser.add_argument(
        "file2",
        nargs="?",
        default="mintpy100C/rms_timeseriesResidual_ramp.txt",
        help="Path to second RMS file (default: mintpy100C/rms_timeseriesResidual_ramp.txt)",
    )
    parser.add_argument(
        "--bins",
        type=int,
        default=15,
        help="Number of histogram bins (default: 15)",
    )
    parser.add_argument(
        "--out",
        default="rms_residual_comparison.pdf",
        help="Output combined figure filename (default: rms_residual_comparison.pdf)",
    )
    parser.add_argument(
        "--box-out",
        default=None,
        help="Optional separate PDF filename for the standalone box-and-whisker plot",
    )
    args = parser.parse_args()

    dates1, rms1_m = read_mintpy_rms_txt(args.file1)
    dates2, rms2_m = read_mintpy_rms_txt(args.file2)

    rms1_mm = rms1_m * 1000.0
    rms2_mm = rms2_m * 1000.0

    label1 = os.path.basename(os.path.dirname(os.path.abspath(args.file1))) or args.file1
    label2 = os.path.basename(os.path.dirname(os.path.abspath(args.file2))) or args.file2

    res = compute_nonparametric_stats(dates1, rms1_mm, dates2, rms2_mm)

    print(f"\n=== Residual RMS Comparison: {label1} vs. {label2} ===")
    print(
        f"{label1}: n={len(rms1_mm)}, median={np.median(rms1_mm):.3f} mm, "
        f"IQR={res['iqr1']:.3f} mm, norm-MAD={res['mad1']:.3f} mm"
    )
    print(
        f"{label2}: n={len(rms2_mm)}, median={np.median(rms2_mm):.3f} mm, "
        f"IQR={res['iqr2']:.3f} mm, norm-MAD={res['mad2']:.3f} mm"
    )
    print("\n--- Non-Parametric Equality-of-Variance (Scale) Tests [F-test equivalents] ---")
    print(f"Fligner-Killeen (median-centered): chi2 = {res['fk_stat']:.4f}, p = {res['fk_p']:.4g}")
    print(f"Brown-Forsythe (median Levene)   : W    = {res['bf_stat']:.4f}, p = {res['bf_p']:.4g}")
    print("\n--- Non-Parametric Location (Median) Test ---")
    print(f"{res['loc_test_name']}: stat = {res['loc_stat']:.4f}, p = {res['loc_p']:.4g}\n")

    run_date = datetime.now().strftime("%Y%m%d")
    cwd = os.getcwd()
    colors = ["steelblue", "darkorange"]

    fig, (ax_hist, ax_box) = plt.subplots(
        1, 2, figsize=(13, 5.5), gridspec_kw={"width_ratios": [1.35, 1.0]}
    )

    all_vals = np.concatenate([rms1_mm, rms2_mm])
    bin_edges = np.linspace(np.min(all_vals), np.max(all_vals), args.bins + 1)

    ax_hist.hist(
        rms1_mm,
        bins=bin_edges,
        alpha=0.55,
        color=colors[0],
        edgecolor="black",
        label=(
            f"{label1} (n={len(rms1_mm)}, med={np.median(rms1_mm):.2f} mm, "
            f"IQR={res['iqr1']:.2f} mm)"
        ),
    )
    ax_hist.hist(
        rms2_mm,
        bins=bin_edges,
        alpha=0.55,
        color=colors[1],
        edgecolor="black",
        label=(
            f"{label2} (n={len(rms2_mm)}, med={np.median(rms2_mm):.2f} mm, "
            f"IQR={res['iqr2']:.2f} mm)"
        ),
    )
    ax_hist.axvline(np.median(rms1_mm), color=colors[0], linestyle="--", linewidth=1.8)
    ax_hist.axvline(np.median(rms2_mm), color=colors[1], linestyle="--", linewidth=1.8)
    ax_hist.set_xlabel("Residual RMS [mm]")
    ax_hist.set_ylabel("Number of Acquisitions")
    ax_hist.set_title("(a) Residual RMS Distribution")
    ax_hist.grid(True, linestyle=":", alpha=0.6)
    ax_hist.legend(framealpha=0.9, fontsize=8.5)

    def draw_boxplot(ax):
        bp = ax.boxplot(
            [rms1_mm, rms2_mm],
            tick_labels=[label1, label2],
            patch_artist=True,
            widths=0.45,
            showmeans=True,
            meanprops={
                "marker": "D",
                "markerfacecolor": "white",
                "markeredgecolor": "black",
                "markersize": 5,
            },
            medianprops={"color": "black", "linewidth": 2.0},
        )
        for patch, color in zip(bp["boxes"], colors):
            patch.set_facecolor(color)
            patch.set_alpha(0.55)

        rng = np.random.default_rng(42)
        for idx, (vals, color) in enumerate(zip([rms1_mm, rms2_mm], colors), start=1):
            jitter = rng.normal(0, 0.04, size=len(vals))
            ax.scatter(
                np.full(len(vals), idx) + jitter,
                vals,
                color=color,
                edgecolor="black",
                linewidth=0.5,
                alpha=0.75,
                s=22,
                zorder=3,
            )

        stats_text = (
            f"Scale (Variance) Tests [non-param F-equiv]:\n"
            f"  Fligner-Killeen: χ² = {res['fk_stat']:.2f}, p = {res['fk_p']:.3g}\n"
            f"  Brown-Forsythe: W = {res['bf_stat']:.2f}, p = {res['bf_p']:.3g}\n"
            f"Location Test:\n"
            f"  {res['loc_test_name']}: p = {res['loc_p']:.3g}"
        )
        ax.text(
            0.03,
            0.97,
            stats_text,
            transform=ax.transAxes,
            fontsize=8.2,
            verticalalignment="top",
            bbox={"boxstyle": "round,pad=0.4", "facecolor": "whitesmoke", "alpha": 0.9},
        )
        ax.set_ylabel("Residual RMS [mm]")
        ax.set_title("(b) Box-and-Whisker & Scale Test")
        ax.grid(True, axis="y", linestyle=":", alpha=0.6)

    draw_boxplot(ax_box)

    fig.suptitle(
        f"Time-Series Residual RMS Comparison: {label1} vs. {label2}",
        fontsize=12,
        fontweight="bold",
    )
    fig.text(
        0.5,
        0.005,
        f"File: {os.path.basename(args.out)} | Folder: {cwd} | Date: {run_date}",
        ha="center",
        fontsize=8.5,
        color="dimgray",
    )
    fig.tight_layout(rect=[0, 0.03, 1, 0.94])
    fig.savefig(args.out, dpi=300, bbox_inches="tight")
    print(f"Saved combined comparison figure to: {os.path.abspath(args.out)}")

    if args.box_out:
        fig2, ax2 = plt.subplots(figsize=(6.5, 5.5))
        draw_boxplot(ax2)
        ax2.set_title(f"Residual RMS Box-and-Whisker: {label1} vs. {label2}")
        fig2.text(
            0.5,
            0.005,
            f"File: {os.path.basename(args.box_out)} | Folder: {cwd} | Date: {run_date}",
            ha="center",
            fontsize=8.5,
            color="dimgray",
        )
        fig2.tight_layout(rect=[0, 0.03, 1, 0.97])
        fig2.savefig(args.box_out, dpi=300, bbox_inches="tight")
        print(f"Saved standalone box-and-whisker figure to: {os.path.abspath(args.box_out)}")

    plt.show()


if __name__ == "__main__":
    main()