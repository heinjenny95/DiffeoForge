# Isolated Varifold qualification

The four v1 profiles in `tools/qualify_varifold.py` are validation controls for a sparse, deterministic surface atlas. They have no project, desktop, adaptive or resume entry point. Run one fresh interpreter per arm. See `tests/test_varifold_qualification.py` for the fixed 37-sample case. The native dependency pins are Deformetrica 4.3.0 and Torch 1.6.0 with PyKeOps 1.4.1 on CUDA. The experiment reuses the run-local geometry and RK2 sources. It never writes to those packages.

| Profile | Geometry, energy and gradients | Final Heun field |
| --- | --- | --- |
| varifold-native-v1 | native Float32 | native extra step |
| varifold-double-v1 | Float64 | native extra step |
| varifold-endpoint-v1 | native Float32 | stored endpoint |
| varifold-double-endpoint-v1 | Float64 | stored endpoint |

Run `python -m pytest -q tests/test_varifold_qualification.py` with the development environment. The default tests compare independent references to fixed observations. Set `DIFFEOFORGE_VARIFOLD_CPU_PYTHON` and/or `DIFFEOFORGE_VARIFOLD_GPU_PYTHON` to absolute paths of existing pinned interpreters to also measure the native atlas. CUDA requires device 0 with working KeOps kernels. The probe checks reduction backend tags and precision. This exercises the host-tensor kernel mode only. A successful direct Torch CUDA tensor operation is neither required nor sufficient.

The signed quadratic form acts on area-weighted unoriented normal projectors. Analytic translation, reversal of winding, an asymmetric three-face mesh and an edited target exercise cancellation, the cross-product axis and cache validity. Float64 geometry is computed from the actual input coordinates. Earlier coordinate quantization cannot be reversed. Cache hits require the same kernel instance and width and identical target data. The double arm rejects null areas. The two-control regularizer has a closed form. Complex-step derivatives of the independent discrete model are checked with two central steps before comparison with the native gradients. The Sobolev update is checked separately.

The test distinguishes consistency of a discretization from convergence to a continuous trajectory. A positive accepted increment below tolerance does not certify stationarity. Native checkpoint parameters alone cannot reconstruct adaptive step sizes or convergence history. Keep experimental outputs separate and use fresh optimizations for comparison. Text control-point exports can lose precision. Re-evaluate the exact in-memory or checkpoint state before drawing numerical conclusions. No automatic scientific or anatomical approval follows from these checks.
