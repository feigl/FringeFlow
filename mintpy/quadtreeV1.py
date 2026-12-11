import numpy as np
import h5py
import matplotlib.pyplot as plt

# --- 1. CONFIGURATION & PHYSICS ---
#NX, NY = 400, 400  # Square grid for equal scales
NX, NY = 400, 600  # Rectangular for equal scales
LAMBDA = 0.056     # C-band wavelength (m)
EXTENT = 20000     # +/- 20km

def get_mogi_phase(x, y, x0, y0, d, dV):
    """Calculates vertical displacement phase using Mogi (1958)."""
    nu = 0.25
    r = np.sqrt((x - x0)**2 + (y - y0)**2)
    uz = (1 - nu) / np.pi * dV * d / (r**2 + d**2)**1.5
    return (4 * np.pi / LAMBDA) * uz

def wrap_to_int16(data):
    """Wraps to [-pi, pi], scales to int16, codes NaNs as -32768."""
    wrapped = (data + np.pi) % (2 * np.pi) - np.pi
    scaled = np.round((wrapped / np.pi) * 32767).astype(np.int16)
    scaled[np.isnan(data)] = -32768
    return scaled

# --- 2. DATA GENERATION WORKFLOW ---
def run_simulation():
    x = np.linspace(-EXTENT, EXTENT, NX)
    y = np.linspace(-EXTENT, EXTENT, NY)
    X, Y = np.meshgrid(x, y)

    # Calculate Panels A-F
    a = get_mogi_phase(X, Y, 0, 0, 4000, 1.5e8)                   # A: True
    b = a + np.random.normal(0, 0.2, a.shape)                    # B: Noisy Obs
    c = a.copy(); c[180:220, 180:220] = np.nan                   # C: h-TIN (with gap)
    d = c - a                                                    # D: Discrepancy
    e = get_mogi_phase(X, Y, 400, -300, 4200, 1.48e8)            # E: ETKF Model
    f = e - a                                                    # F: Residual

    datasets = [a, b, c, d, e, f]
    labels = ["A_true", "B_obs", "C_tin", "D_disc", "E_etkf", "F_res"]
    
    # Save to HDF5 Group
    with h5py.File('insar_diagnostics.h5', 'w') as h5f:
        grp = h5f.create_group('diagnostics')
        for data, lbl in zip(datasets, labels):
            encoded = wrap_to_int16(data)
            dset = grp.create_dataset(lbl, data=encoded, compression="gzip")
            dset.attrs['SCALING_FACTOR'] = np.pi / 32767.0
            dset.attrs['X_STEP'] = (EXTENT*2)/NX
            dset.attrs['UNIT'] = 'radians'

# --- 3. READING & MOSAIC PLOTTING ---
def plot_diagnostic_mosaic(h5_path):
    with h5py.File(h5_path, 'r') as h5f:
        grp = h5f['diagnostics']
        keys = sorted(grp.keys()) # A_true to F_res
        
        # 1. Extract Metadata for spatial scaling
        # We use the first dataset as the spatial reference
        ref_dset = grp[keys[0]]
        x0 = ref_dset.attrs['X_FIRST']  # in meters
        y0 = ref_dset.attrs['Y_FIRST']  # in meters
        dx = ref_dset.attrs['X_STEP']   # in meters
        dy = ref_dset.attrs['Y_STEP']   # in meters (usually negative in MintPy)
        
        # Decode and collect data
        decoded = []
        for k in keys:
            raw = grp[k][:]
            mask = (raw == -32768)
            val = raw.astype(float) * grp[k].attrs['SCALING_FACTOR']
            val[mask] = np.nan
            decoded.append(val)

    # Dimensions of a single panel
    ny, nx = decoded[0].shape
    
    # 2. Build Mosaic
    mosaic = np.block([
        [decoded[0], decoded[1], decoded[2]],
        [decoded[3], decoded[4], decoded[5]]
    ])

    # 3. Calculate Global Extent in UTM km
    # Total width is 3 panels, total height is 2 panels
    x_min_km = x0 / 1000.0
    x_max_km = (x0 + (nx * 3) * dx) / 1000.0
    
    # Y_FIRST is usually the top. If dy is negative, Y_min is Y_FIRST + (total_rows * dy)
    y_max_km = y0 / 1000.0
    y_min_km = (y0 + (ny * 2) * dy) / 1000.0
    
    # Define extent for imshow [left, right, bottom, top]
    full_extent = [x_min_km, x_max_km, y_min_km, y_max_km]

    fig, ax = plt.subplots(figsize=(14, 8))
    
    # aspect='equal' + extent ensures UTM coordinates are 1:1 square
    im = ax.imshow(mosaic, cmap='hsv', vmin=-np.pi, vmax=np.pi, 
                   extent=full_extent, aspect='equal', origin='upper')

    # 4. Label panes relative to UTM space
    # Find center of each panel in km for text placement
    panel_w_km = (nx * dx) / 1000.0
    panel_h_km = (ny * abs(dy)) / 1000.0
    
    labels = ["A", "B", "C", "D", "E", "F"]
    for i, lbl in enumerate(labels):
        row, col = divmod(i, 3)
        # Position label in the top-left of each panel
        tx = x_min_km + (col * panel_w_km) + (0.05 * panel_w_km)
        ty = y_max_km - (row * panel_h_km) - (0.1 * panel_h_km)
        ax.text(tx, ty, lbl, fontsize=18, weight='bold', color='black',
                bbox=dict(facecolor='white', alpha=0.7, edgecolor='none'))

    # 5. Localize Coordinates to Lower-Left Panel (Panel E)
    # We define the ticks specifically for the span of the 5th panel
    e_x_start = x_min_km + (1 * panel_w_km) # Panel E is Row 1, Col 1 (if indexed 0-5)
    # Re-adjusting to panel E specifically:
    # Panel E is at Row 1, Col 1. Let's show the first column (D) for the Y-axis 
    # and the bottom row for the X-axis.
    
    ax.set_xticks([x_min_km, x_min_km + panel_w_km/2, x_min_km + panel_w_km])
    ax.set_yticks([y_min_km, y_min_km + panel_h_km/2, y_min_km + panel_h_km])
    
    ax.set_xlabel("UTM Easting (km)")
    ax.set_ylabel("UTM Northing (km)")

    # Unified Colorbar
    cbar_ax = fig.add_axes([0.92, 0.25, 0.015, 0.5])
    cbar = fig.colorbar(im, cax=cbar_ax)
    cbar.set_ticks([-np.pi, 0, np.pi])
    cbar.set_ticklabels(['-π', '0', 'π'])
    cbar.set_label('Wrapped Phase (rad)')
    
    plt.savefig('mogi_utm_diagnostics.png', bbox_inches='tight', dpi=150)
    plt.show()
# Run
run_simulation()
plot_diagnostic_mosaic('insar_diagnostics.h5')