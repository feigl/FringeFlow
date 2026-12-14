""" 
occttree reconstruction 
20261214 Kurt Feigl with Google Gemini

Generate separate python script to validate octtree decomposition by reconstructing pixels. 

For each pair, make a 4-panel plot:
top left panel: original wrapped phase in cycles;
top right panel: reconstructed wrapped phase in cycles;
bottom left panel: arc(reconstructed minus original) in cycles;
bottom right panel is histogram of arc()

use circular color table for first three panels.
Label x and y coordinates in UTM easting and northing in meters with superscript "000".
Avoid tick labels with non-integer kilometers.

utput each plot as PDF file with 600 DPI resolution with time date12  as part of file name. 
Include full path name, and time span in days and saving date in subtitle.

Include print statements to document progress, diagnostic statistics, and file names.

retain these comments

"""
import datetime as dt
import os
import time
import matplotlib
matplotlib.use("Agg")  # Headless backend for reliable PDF rendering without X11/GUI
import h5py
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np


def _format_utm_ticks_superscript_000(ax: plt.Axes) -> None:
    """
    Restricts x and y axis ticks to integer kilometers (multiples of 1000 m)
    and formats labels in meters with trailing superscript '000' (e.g., 345^{000}).
    """
    ax.xaxis.set_major_locator(ticker.MaxNLocator(nbins=5, steps=[1, 2, 5, 10]))
    ax.yaxis.set_major_locator(ticker.MaxNLocator(nbins=5, steps=[1, 2, 5, 10]))

    def _snap_to_km(vmin: float, vmax: float) -> np.ndarray:
        km_min = int(np.ceil(vmin / 1000.0))
        km_max = int(np.floor(vmax / 1000.0))
        if km_max < km_min:
            return np.array([])
        span_km = km_max - km_min
        step_km = max(1, int(np.ceil(span_km / 4.0)))
        for nice in [1, 2, 5, 10, 20, 25, 50, 100, 200, 500]:
            if nice >= step_km:
                step_km = nice
                break
        first_km = int(np.ceil(km_min / step_km) * step_km)
        return np.arange(first_km, km_max + 1, step_km) * 1000.0

    xlim = ax.get_xlim()
    ylim = ax.get_ylim()
    xticks = _snap_to_km(min(xlim), max(xlim))
    yticks = _snap_to_km(min(ylim), max(ylim))

    if xticks.size > 0:
        ax.set_xticks(xticks)
    if yticks.size > 0:
        ax.set_yticks(yticks)

    def _fmt_m_super000(val, _pos):
        if abs(val) < 1e-6:
            return "0"
        km_int = int(np.round(val / 1000.0))
        return rf"${km_int}^{{\mathrm{{000}}}}$"

    ax.xaxis.set_major_formatter(ticker.FuncFormatter(_fmt_m_super000))
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(_fmt_m_super000))


def validate_octree_decomposition(
    quant_h5_path: str = "outputs/wrapPhase_8bit.h5",
    resampled_h5_path: str = "outputs/octree_resampled.h5",
    fig_dir: str = "outputs/validation_plots",
    dpi: int = 600,
) -> None:
    """
    Independently reconstructs wrapped phase from the 5-parameter (Nleaves, 1)
    datasets (los0c, gradx, grady, gradz, trate) in `octree_resampled.h5`,
    compares against `wrapPhase_8bit.h5`, and saves a 600-DPI 4-panel PDF
    validation figure (in cycles) for every pair i_t:
      - Top-Left     : Original quantized wrapped phase (cycles, [-0.5, 0.5))
      - Top-Right    : Reconstructed wrapped phase from octree leaves (cycles)
      - Bottom-Left  : Geodesic arc residual arc(reconstructed - original) (cycles)
      - Bottom-Right : Histogram of arc(reconstructed - original) (cycles)
    """
    t0 = time.time()
    two_pi = 2.0 * np.pi
    abs_quant_path = os.path.abspath(quant_h5_path)
    abs_resampled_path = os.path.abspath(resampled_h5_path)
    abs_fig_dir = os.path.abspath(fig_dir)
    run_timestamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    print("=" * 72)
    print("OCTREE VALIDATION: Independent 5-Parameter Pixel Reconstruction")
    print("=" * 72)
    print(f"  Working directory  : {os.getcwd()}")
    print(f"  Input 8-bit H5     : {abs_quant_path}")
    print(f"  Input resampled H5 : {abs_resampled_path}")
    print(f"  Output PDF folder  : {abs_fig_dir} (DPI={dpi})")

    if not os.path.exists(abs_quant_path):
        raise FileNotFoundError(f"Missing quantized H5 file: {abs_quant_path}")
    if not os.path.exists(abs_resampled_path):
        raise FileNotFoundError(f"Missing resampled H5 file: {abs_resampled_path}")

    os.makedirs(abs_fig_dir, exist_ok=True)
    print(f"  [DIR] Verified output directory exists: {abs_fig_dir}")

    print("  [READ] Opening HDF5 datasets...")
    with h5py.File(abs_quant_path, "r") as f_q, h5py.File(abs_resampled_path, "r") as f_r:
        print(f"    wrapPhase_8bit keys  : {list(f_q.keys())}")
        print(f"    octree_resampled keys: {list(f_r.keys())}")

        pha_uint8 = f_q["wrapPhase_uint8"][:]          # (N_x, N_y, N_t)
        mask = f_q["mask"][:].astype(bool)             # (N_x, N_y, N_t)
        delta_t_days = f_q["delta_t_days"][:].astype(np.float64)
        dates = f_q["date"][:]
        height_xy = f_q["height"][:].astype(np.float64) if "height" in f_q else None

        # Read 1-D leaf vectors (stored as (Nleaves, 1) in octree_resampled.h5)
        ix0 = f_r["ix0"][:].ravel()
        ix1 = f_r["ix1"][:].ravel()
        iy0 = f_r["iy0"][:].ravel()
        iy1 = f_r["iy1"][:].ravel()
        it0 = f_r["it0"][:].ravel()
        it1 = f_r["it1"][:].ravel()
        xc_leaf = f_r["xc"][:].ravel()                 # m (Easting)
        yc_leaf = f_r["yc"][:].ravel()                 # m (Northing)
        zc_leaf = f_r["zc"][:].ravel()                 # m (Elevation)
        dts_leaf = f_r["dts"][:].ravel()               # s (time span)
        los0c = f_r["los0c"][:].ravel()                # m
        gradx = f_r["gradx"][:].ravel()                # m/m
        grady = f_r["grady"][:].ravel()                # m/m
        gradz = f_r["gradz"][:].ravel()                # m/m
        trate = f_r["trate"][:].ravel()                # m/s

        # Read grid & spatial metadata attributes from octree_resampled.h5
        r_attrs = dict(f_r.attrs)
        wavelength_m = float(r_attrs.get("WAVELENGTH", 0.05546576))
        m_to_rad = (4.0 * np.pi) / wavelength_m

        nx, ny, nt = pha_uint8.shape
        has_utm = all(k in r_attrs for k in ("ExtW", "ExtE", "ExtS", "ExtN", "Dx", "Dy", "Xmin", "Ymax"))
        if has_utm:
            dx_m = float(r_attrs["Dx"])
            dy_m = float(r_attrs["Dy"])
            ext_w = float(r_attrs["ExtW"])
            ext_e = float(r_attrs["ExtE"])
            ext_s = float(r_attrs["ExtS"])
            ext_n = float(r_attrs["ExtN"])
            x_first_m = float(r_attrs.get("X_FIRST", float(r_attrs["Xmin"])))
            y_first_m = float(r_attrs.get("Y_FIRST", float(r_attrs["Ymax"])))
            easting_m = f_q["easting"][:].astype(np.float64) if "easting" in f_q else (x_first_m + np.arange(nx, dtype=np.float64) * dx_m)
            northing_m = f_q["northing"][:].astype(np.float64) if "northing" in f_q else (y_first_m + np.arange(ny, dtype=np.float64) * dy_m)
            # For origin="upper" in imshow, y-extent is [bottom (South), top (North)] = [ExtS, ExtN]
            extent = [ext_w, ext_e, ext_s, ext_n]
            xlabel = "UTM Easting (m)"
            ylabel = "UTM Northing (m)"
        elif ("easting" in f_q) and ("northing" in f_q):
            easting_m = f_q["easting"][:].astype(np.float64)
            northing_m = f_q["northing"][:].astype(np.float64)
            dx_m = float(easting_m[1] - easting_m[0]) if len(easting_m) > 1 else 1.0
            dy_m = float(northing_m[1] - northing_m[0]) if len(northing_m) > 1 else -1.0
            extent = [
                float(np.min(easting_m)) - 0.5 * abs(dx_m),
                float(np.max(easting_m)) + 0.5 * abs(dx_m),
                float(np.min(northing_m)) - 0.5 * abs(dy_m),
                float(np.max(northing_m)) + 0.5 * abs(dy_m),
            ]
            has_utm = True
            xlabel = "UTM Easting (m)"
            ylabel = "UTM Northing (m)"
        else:
            dx_m, dy_m = 1.0, -1.0
            easting_m = np.arange(nx, dtype=np.float64)
            northing_m = np.arange(ny, dtype=np.float64)
            extent = [-0.5, nx - 0.5, ny - 0.5, -0.5]
            xlabel, ylabel = "Pixel Index i_x", "Pixel Index i_y"

    n_leaves = ix0.size
    print(f"  [GRID] Dimensions (i_x, i_y, i_t) : ({nx}, {ny}, {nt}) | Valid voxels: {mask.sum():,} / {mask.size:,}")
    print(f"  [GRID] DEM height available       : {height_xy is not None}")
    print(f"  [TREE] Total octree leaves loaded : {n_leaves:,}")

    if nt == 0:
        raise ValueError("Dataset has nt=0 interferometric pairs; no plots to generate.")

    # 1. Convert original 8-bit wrapped phase [0, 255] -> [-pi, pi) radians
    pha_orig_rad = (pha_uint8.astype(np.float64) * (two_pi / 256.0) + np.pi) % two_pi - np.pi
    pha_orig_rad[~mask] = np.nan

    # 2. Reconstruct pixels directly from physical 5-parameter leaf datasets
    print(f"  [RECON] Reconstructing 3-D volume from {n_leaves:,} leaves...")
    pha_recon_rad = np.full((nx, ny, nt), np.nan, dtype=np.float64)
    leaf_log_step = max(1, n_leaves // 5)
    dt_sec_vec = delta_t_days * 86400.0

    for idx in range(n_leaves):
        x0_i, x1_i = int(ix0[idx]), int(ix1[idx])
        y0_i, y1_i = int(iy0[idx]), int(iy1[idx])
        t0_i, t1_i = int(it0[idx]), int(it1[idx])

        # Physical offsets in right-handed (X=Easting, Y=Northing, Z=Elevation) meters and seconds
        dx_sub = (easting_m[x0_i:x1_i] - xc_leaf[idx])[:, np.newaxis, np.newaxis]
        dy_sub = (northing_m[y0_i:y1_i] - yc_leaf[idx])[np.newaxis, :, np.newaxis]
        dt_sub = (dt_sec_vec[t0_i:t1_i] - dts_leaf[idx])[np.newaxis, np.newaxis, :]

        los_m = (
            los0c[idx]
            + gradx[idx] * dx_sub
            + grady[idx] * dy_sub
            + trate[idx] * dt_sub
        )

        if height_xy is not None and np.isfinite(zc_leaf[idx]) and gradz[idx] != 0.0:
            dz_2d = np.nan_to_num(height_xy[x0_i:x1_i, y0_i:y1_i] - zc_leaf[idx], nan=0.0)
            los_m = los_m + gradz[idx] * dz_2d[:, :, np.newaxis]

        phi_hat = los_m * m_to_rad
        pha_recon_rad[x0_i:x1_i, y0_i:y1_i, t0_i:t1_i] = (phi_hat + np.pi) % two_pi - np.pi

        if (idx + 1) % leaf_log_step == 0 or (idx + 1) == n_leaves:
            print(f"    Leaf reconstruction: {idx + 1:,} / {n_leaves:,} ({100.0 * (idx + 1) / n_leaves:5.1f}%)")

    pha_recon_rad[~mask] = np.nan

    # 3. Compute geodesic residual on S^1: arc(reconstructed - original) in [-pi, pi)
    res_rad = np.angle(np.exp(1j * (pha_recon_rad - pha_orig_rad)))
    res_rad[~mask] = np.nan

    # Convert radians -> cycles (1 cycle = 2*pi rad)
    orig_cyc = pha_orig_rad / two_pi
    recon_cyc = pha_recon_rad / two_pi
    res_cyc = res_rad / two_pi

    global_cmd_cyc = float(np.nanmean(np.abs(res_cyc)))
    global_rms_cyc = float(np.sqrt(np.nanmean(res_cyc ** 2)))
    print(f"  [STATS] Global Stack CMD             : {global_cmd_cyc:.4f} cycles ({global_cmd_cyc * two_pi:.4f} rad)")
    print(f"  [STATS] Global Stack RMS Residual    : {global_rms_cyc:.4f} cycles ({global_rms_cyc * two_pi:.4f} rad)")

    # 4. Generate 4-panel PDF figure for every interferometric pair i_t
    print(f"\n  [PLOT] Rendering {nt} 4-panel PDF figures at {dpi} DPI...")
    cmap_circ = plt.get_cmap("twilight").copy()
    cmap_circ.set_bad(color="lightgray")

    hist_bins = np.linspace(-0.5, 0.5, 101)  # 0.01-cycle bin width across [-0.5, 0.5)
    saved_files = []

    for it in range(nt):
        t_pair = time.time()
        d1, d2 = dates[it]
        s1 = d1.decode("utf-8") if isinstance(d1, bytes) else str(d1)
        s2 = d2.decode("utf-8") if isinstance(d2, bytes) else str(d2)
        date12 = f"{s1}_{s2}"
        dt_val = int(delta_t_days[it])

        out_pdf_name = f"val_pair_{it:03d}_{date12}.pdf"
        abs_out_pdf = os.path.join(abs_fig_dir, out_pdf_name)
        print(f"  [{it + 1}/{nt}] Preparing {out_pdf_name} ...")

        # Transpose (N_x, N_y) -> (N_y, N_x) for imshow row=Northing, col=Easting
        p_orig = orig_cyc[:, :, it].T
        p_recon = recon_cyc[:, :, it].T
        p_res = res_cyc[:, :, it].T

        valid_res = p_res[np.isfinite(p_res)]
        pair_cmd = float(np.mean(np.abs(valid_res))) if valid_res.size > 0 else np.nan
        pair_rms = float(np.sqrt(np.mean(valid_res ** 2))) if valid_res.size > 0 else np.nan
        pair_bias = float(np.angle(np.mean(np.exp(1j * two_pi * valid_res))) / two_pi) if valid_res.size > 0 else np.nan
        valid_pct = 100.0 * valid_res.size / (nx * ny)

        fig, axes = plt.subplots(2, 2, figsize=(13.5, 11.0), constrained_layout=True)
        fig.suptitle(
            f"Octree Reconstruction Validation — Pair {it:03d}: {date12} (CMD = {pair_cmd:.4f} cyc, Valid = {valid_pct:.1f}%)\n"
            f"Path: {abs_out_pdf}  |  Δt = {dt_val} days  |  Saved: {run_timestamp}",
            fontsize=10.5,
            fontweight="bold",
        )

        # Top-Left: Original wrapped phase (cycles) with circular colormap
        im0 = axes[0, 0].imshow(
            p_orig, cmap=cmap_circ, vmin=-0.5, vmax=0.5, extent=extent, origin="upper", aspect="equal"
        )
        axes[0, 0].set_title("Original Wrapped Phase (cycles)")
        axes[0, 0].set_ylabel(ylabel)
        if has_utm:
            _format_utm_ticks_superscript_000(axes[0, 0])
        fig.colorbar(im0, ax=axes[0, 0], fraction=0.046, pad=0.04, label="cycles")

        # Top-Right: Reconstructed wrapped phase (cycles) with circular colormap
        im1 = axes[0, 1].imshow(
            p_recon, cmap=cmap_circ, vmin=-0.5, vmax=0.5, extent=extent, origin="upper", aspect="equal"
        )
        axes[0, 1].set_title("Reconstructed Wrapped Phase (cycles)")
        if has_utm:
            _format_utm_ticks_superscript_000(axes[0, 1])
        fig.colorbar(im1, ax=axes[0, 1], fraction=0.046, pad=0.04, label="cycles")

        # Bottom-Left: arc(reconstructed - original) (cycles) with circular colormap
        im2 = axes[1, 0].imshow(
            p_res, cmap=cmap_circ, vmin=-0.5, vmax=0.5, extent=extent, origin="upper", aspect="equal"
        )
        axes[1, 0].set_title(f"arc(Reconstructed − Original)  [RMS = {pair_rms:.4f} cyc]")
        axes[1, 0].set_xlabel(xlabel)
        axes[1, 0].set_ylabel(ylabel)
        if has_utm:
            _format_utm_ticks_superscript_000(axes[1, 0])
        fig.colorbar(im2, ax=axes[1, 0], fraction=0.046, pad=0.04, label="cycles")

        # Bottom-Right: Histogram of arc(residual) in cycles
        ax_hist = axes[1, 1]
        if valid_res.size > 0:
            ax_hist.hist(
                valid_res,
                bins=hist_bins,
                density=True,
                color="#2b5c8f",
                edgecolor="white",
                linewidth=0.4,
                alpha=0.9,
            )
            ax_hist.axvline(0.0, color="black", linestyle="-", linewidth=1.0, label="Zero residual")
            ax_hist.axvline(-pair_cmd, color="#d95f02", linestyle="--", linewidth=1.3, label=f"±CMD = ±{pair_cmd:.4f} cyc")
            ax_hist.axvline(pair_cmd, color="#d95f02", linestyle="--", linewidth=1.3)
            ax_hist.legend(loc="upper right", fontsize=9)
        ax_hist.set_xlim(-0.5, 0.5)
        ax_hist.set_xlabel("arc(Reconstructed − Original) (cycles)")
        ax_hist.set_ylabel("Probability Density (1 / cycle)")
        ax_hist.set_title("Histogram of arc(Reconstructed − Original)")
        ax_hist.grid(True, linestyle=":", alpha=0.5)

        stats_text = (
            f"N = {valid_res.size:,} pixels\n"
            f"Circular Mean = {pair_bias:+.4f} cyc\n"
            f"CMD = {pair_cmd:.4f} cyc ({pair_cmd * two_pi:.3f} rad)\n"
            f"RMS = {pair_rms:.4f} cyc ({pair_rms * two_pi:.3f} rad)"
        )
        ax_hist.text(
            0.03,
            0.95,
            stats_text,
            transform=ax_hist.transAxes,
            va="top",
            ha="left",
            fontsize=9.5,
            bbox=dict(boxstyle="round,pad=0.35", facecolor="white", edgecolor="#cccccc", alpha=0.9),
        )

        print(f"    Writing PDF to: {abs_out_pdf} ...")
        fig.savefig(abs_out_pdf, format="pdf", dpi=dpi)
        plt.close(fig)

        if not os.path.exists(abs_out_pdf):
            raise IOError(f"Failed to write PDF file: {abs_out_pdf}")

        size_mb = os.path.getsize(abs_out_pdf) / (1024 ** 2)
        saved_files.append(abs_out_pdf)
        print(
            f"    [SAVED] {abs_out_pdf} ({size_mb:.2f} MB, {time.time() - t_pair:.2f}s) | "
            f"CMD = {pair_cmd:.4f} cyc, RMS = {pair_rms:.4f} cyc"
        )

    print("\n" + "=" * 72)
    print(f"VALIDATION COMPLETE in {time.time() - t0:.2f}s | {len(saved_files)} PDF files saved:")
    for fpath in saved_files:
        print(f"  -> {fpath}")
    print("=" * 72)


if __name__ == "__main__":
    validate_octree_decomposition(
        quant_h5_path="outputs/wrapPhase_8bit.h5",
        resampled_h5_path="outputs/octree_resampled.h5",
        fig_dir="outputs/validation_plots",
        dpi=600,
    )