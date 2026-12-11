# Mathematical Formulation of Data Leverage Selection in InSAR Networks

This document details the mathematical framework for calculating data leverage scores on an edge-vertex incidence matrix ($\mathbf{H}$) for InSAR pair selection.

---

## 1\. Incidence Matrix ($\mathbf{H}$)

For a network of $N$ interferograms (edges/pairs) and $M$ SAR acquisition dates (vertices/epochs), the directed edge-vertex incidence matrix $\mathbf{H} \in \mathbb{R}^{N \times M}$ is defined as:

$$
\mathbf{H}_{i, j} = 
\begin{cases} 
-1, & \text{if epoch } j \text{ is the primary/source date for pair } i \\
+1, & \text{if epoch } j \text{ is the secondary/target date for pair } i \\
0, & \text{otherwise}
\end{cases}
$$

&nbsp;

### Graph Invariant

Each row has exactly two non-zero entries ($-1$ and $+1$), ensuring zero row sums:

$$
\sum_{j=1}^{M} \mathbf{H}_{i, j} = 0 \quad \forall i \in \{1, \dots, N\}
$$

&nbsp;

---

## 2\. InSAR Phase Forward Model

The unwrapped interferometric phase vector $\bm{\delta\phi} \in \mathbb{R}^N$ relates to the unknown epoch phase vector $\bm{\phi} \in \mathbb{R}^M$ by:

$$
\bm{\delta\phi} = \mathbf{H} \bm{\phi} + \bm{\epsilon}
$$

&nbsp;

where $\bm{\epsilon}$ represents unwrapping errors and atmospheric noise.
Let $\mathbf{W} = \text{diag}(w_1, w_2, \dots, w_N)$ be a diagonal weight matrix representing pair quality (e.g., inverse perpendicular baseline ${w}_{i}=1/|\Delta {B}_{\bot ,i}|$).

---

## 3\. Data Resolution Matrix ($\mathbf{N}$)

The weighted least-squares estimate $\hat{\bm{\phi}}$ of the epoch phases is:

$$
\hat{\bm{\phi}} = (\mathbf{H}^T \mathbf{W} \mathbf{H})^\dagger \mathbf{H}^T \mathbf{W} \bm{\delta\phi}
$$

&nbsp;

Re-substituting $\hat{\bm{\phi}}$ back into the forward operator yields predicted observations $\hat{\bm{\delta\phi}}$:

$$
\hat{\bm{\delta\phi}} = \mathbf{H} \hat{\bm{\phi}} = \mathbf{H} (\mathbf{H}^T \mathbf{W} \mathbf{H})^\dagger \mathbf{H}^T \mathbf{W} \bm{\delta\phi} = \mathbf{N} \bm{\delta\phi}
$$

&nbsp;

The matrix $\mathbf{N} \in \mathbb{R}^{N \times N}$ is the **Data Resolution Matrix**:

$$
\mathbf{N} = \mathbf{H} (\mathbf{H}^T \mathbf{W} \mathbf{H})^\dagger \mathbf{H}^T \mathbf{W}
$$

&nbsp;

---

## 4\. Leverage Scores (${h}_{i}$)

The leverage score of pair $i$ corresponds to the $i$\-th diagonal element of $\mathbf{N}$:

$$
h_i = N_{i, i} = \mathbf{e}_i^T \mathbf{N} \mathbf{e}_i
$$

&nbsp;

* ${h}_{i}\in [0,1]$  
* **${h}_{i}\rightarrow 1$**: Critical edge (removing this pair breaks local connectivity or severely degrades resolution).  
* **${h}_{i}\rightarrow 0$**: Highly redundant edge (observed phase is constrained by surrounding loops).

---

## 5\. Optimized $O(N\cdot M)$ Vectorized Computation

Instead of constructing the full $N\times N$ matrix $\mathbf{N}$, we form the $M\times M$ system matrix:

$$
\mathbf{A} = \mathbf{H}^T \mathbf{W} \mathbf{H} + \lambda \mathbf{I}_M
$$

&nbsp;

where $\lambda \mathbf{I}_M$ is a small diagonal Tikhonov regularization term ($\lambda \approx 10^{-6} \cdot \frac{\text{trace}(\mathbf{A})}{M}$) added to resolve the single zero-eigenvalue rank deficiency of graph Laplacians.
We solve $\mathbf{A} \mathbf{V} = \mathbf{H}^T$ for $\mathbf{V} \in \mathbb{R}^{M \times N}$ using a symmetric $\mathbf{L}\mathbf{D}\mathbf{L}^T$ solver:

$$
\mathbf{V} = (\mathbf{H}^T \mathbf{W} \mathbf{H} + \lambda \mathbf{I}_M)^{-1} \mathbf{H}^T
$$

&nbsp;

The diagonal leverage values are computed using a row-wise dot product:

$$
h_i = w_i \sum_{j=1}^{M} \mathbf{H}_{i, j} \mathbf{V}_{j, i}
$$

&nbsp;

This reduces runtime complexity from $O({N}^{3})$ to $O({M}^{3}+N\cdot {M}^{2})$ and memory from $O({N}^{2})$ to $O(N\cdot M)$.