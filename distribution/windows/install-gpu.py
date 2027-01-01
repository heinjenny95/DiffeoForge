"""Optional CUDA environment for the managed x64 WSL 2 image. Run as df only."""

import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import venv
from pathlib import Path

CPU = Path("/opt/diffeoforge/reference")
GPU = Path("/home/df/df-gpu-r4")
SITE = "lib/python3.8/site-packages"
# NVIDIA redist 12.0.1 and the PyPI release digests for Python 3.8, Linux x86_64.
PINS = {
    "cuda_nvcc": {
        "url": "https://developer.download.nvidia.com/compute/cuda/redist/cuda_nvcc/linux-x86_64/cuda_nvcc-linux-x86_64-12.0.140-archive.tar.xz",
        "sha256": "906b894dffd853acefe6ab3d2a6cd74a0aa99b34bb8ca1e848174bddf55bfa3b",
        "size": 44036908
    },
    "cuda_cudart": {
        "url": "https://developer.download.nvidia.com/compute/cuda/redist/cuda_cudart/linux-x86_64/cuda_cudart-linux-x86_64-12.0.146-archive.tar.xz",
        "sha256": "af047b03ea261db8413fe61cd9c5d480e784b41f286d1cd31925eddaf8b2e84c",
        "size": 976768
    },
    "cuda_cccl": {
        "url": "https://developer.download.nvidia.com/compute/cuda/redist/cuda_cccl/linux-x86_64/cuda_cccl-linux-x86_64-12.0.140-archive.tar.xz",
        "sha256": "99ab5e0f671490141e0f41724f271dbfad75fb1105532f0726523d4fdcf12783",
        "size": 1031260
    },
    "torch": {
        "url": "https://files.pythonhosted.org/packages/8c/5d/faf0d8ac260c7f1eda7d063001c137da5223be1c137658384d2d45dcd0d5/torch-1.6.0-cp38-cp38-manylinux1_x86_64.whl",
        "sha256": "5357873e243bcfa804c32dc341f564e9a4c12addfc9baae4ee857fcc09a0a216",
        "size": 748809200
    },
    "torchvision": {
        "url": "https://files.pythonhosted.org/packages/38/a7/a6a009991d0df86ef76023f1334a0d1201b310dd0e7abb4d3e64b080cc87/torchvision-0.7.0-cp38-cp38-manylinux1_x86_64.whl",
        "sha256": "cfa2b367bc9acf20f18b151d0525970279719e81969c17214effe77245875354",
        "size": 5917610
    },
    "libnpp": {
        "url": "https://developer.download.nvidia.com/compute/cuda/redist/libnpp/linux-x86_64/libnpp-linux-x86_64-12.0.1.104-archive.tar.xz",
        "sha256": "8ec3a0b1f4f465f8602a7113b8109fad19433ff03cb4d8e5018c30af29000776",
        "size": 184050196
    }
}
IDENTITY = hashlib.sha256(json.dumps(PINS, sort_keys=True).encode()).hexdigest()

CHECK = """
import torch, pykeops.torch, shutil
from deformetrica.core import GpuMode, default
from deformetrica.support.kernels.keops_kernel import KeopsKernel
from importlib.metadata import version
if not (version('deformetrica') == '4.3.0' and torch.__version__ == '1.6.0'
        and pykeops.__version__ == '1.4.1' and torch.cuda.is_available()
        and pykeops.gpu_available and shutil.which('nvcc')):
    raise RuntimeError('GPU runtime mismatch')
x = torch.tensor([[0.,0.,0.],[1.,0.,0.]], dtype=torch.float32)
p = torch.tensor([[1.,2.,3.],[4.,5.,6.]], dtype=torch.float32)
kernel = KeopsKernel(gpu_mode=GpuMode.KERNEL, kernel_width=0.1)
result = kernel.convolve(x, x, p)
if not torch.allclose(result.cpu(), p, rtol=1e-5, atol=1e-5):
    raise RuntimeError('GPU reduction mismatch')
torch.cuda.synchronize()
default.tensor_scalar_type = torch.DoubleTensor
default.dtype = 'float64'
kernel = KeopsKernel(gpu_mode=GpuMode.KERNEL, kernel_width=1.0)
result = kernel.convolve(x.double(), x.double(), p.double()).cpu()
expected = p.double() + 0.36787944117144233 * p.double().flip(0)
if result.dtype != torch.float64 or not torch.allclose(result, expected, rtol=1e-10, atol=1e-10):
    raise RuntimeError('Double precision GPU reduction mismatch')
torch.cuda.synchronize()
print('DF_CUDA_OK')
"""

# Keep the original sitecustomize adapter, CPU venv and global PATH unchanged.
ENV = """
import os, sys
cuda = sys.prefix + '/cuda'
os.environ['CUDA_HOME'] = cuda
os.environ['CUDA_PATH'] = cuda
os.environ['CUDA_TOOLKIT_ROOT_DIR'] = cuda
os.environ['PATH'] = cuda + '/bin:' + os.environ['PATH']
os.environ['LD_LIBRARY_PATH'] = cuda + '/lib:' + os.environ.get('LD_LIBRARY_PATH', '/usr/lib/wsl/lib')
"""


def supported():
    try:
        lib = ctypes.CDLL("libcuda.so.1")
        dev, major, minor = ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        if lib.cuInit(0) or lib.cuDeviceGet(ctypes.byref(dev), 0):
            return False
        if lib.cuDeviceComputeCapability(ctypes.byref(major), ctypes.byref(minor), dev):
            return False
        return (6, 0) <= (major.value, minor.value) <= (9, 0)
    except (OSError, AttributeError):
        return False


def fetch(item, folder, deadline):
    print("DF_PROGRESS=Downloading " + item["url"].split("/")[-1].split("-")[0] +
          " (" + str((item["size"] + 999999) // 1000000) + " MB)", flush=True)
    path = folder / item["url"].rsplit("/", 1)[1]
    h = hashlib.sha256()
    remaining = item["size"]
    with urllib.request.urlopen(item["url"], timeout=35) as response, path.open("xb") as out:
        if not response.geturl().startswith("https://"):
            raise ValueError("Insecure download")
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError("Download timed out")
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("Oversized download")
            h.update(chunk)
            out.write(chunk)
    if remaining or h.hexdigest() != item["sha256"]:
        raise ValueError("Download integrity check failed")
    return path


def prepare(folder, files):
    venv.EnvBuilder(symlinks=True, with_pip=False).create(str(folder))
    site = folder / SITE
    cuda = folder / "cuda"
    cuda.mkdir()
    for name in ("cuda_nvcc", "cuda_cudart", "cuda_cccl", "libnpp"):
        archive = files[name]
        dest = archive.parent / name
        with tarfile.open(archive, "r:xz") as stream:
            members = None
            if name == "libnpp":
                members = [m for m in stream if "/include/" in m.name or m.name.endswith("/LICENSE")]
            stream.extractall(dest, members=members, filter="data")
        tree = dest / archive.name[:-7]
        (tree / "LICENSE").rename(tree / (name + "-LICENSE"))
        shutil.copytree(tree, cuda, symlinks=True, dirs_exist_ok=True)
    (cuda / "lib64").symlink_to("lib")
    # The image's cmake is a Python entry point. Its child interpreters must
    # not execute the project's sitecustomize (which is for the solver only).
    cmake = cuda / "bin/cmake"
    with cmake.open("x") as wrapper:
        wrapper.write('#!/bin/sh\nunset PYTHONPATH\nexec /usr/local/bin/cmake "$@"\n')
    cmake.chmod(0o755)
    subprocess.run(
        [str(CPU / "bin/python"), "-I", "-m", "pip", "--isolated", "install",
         "--no-cache-dir", "--no-compile", "--no-deps", "--no-index",
         "--target", str(site), str(files["torch"]), str(files["torchvision"])],
        check=True, timeout=360,
    )
    (site / "_df_cuda.py").write_text(ENV)
    (site / "df.pth").write_text(str(CPU / SITE) + "\nimport _df_cuda\n")


def verify(folder):
    print("DF_PROGRESS=Checking a Deformetrica calculation on the GPU", flush=True)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="0", OMP_NUM_THREADS="1",
               CC="/usr/bin/gcc-12", CXX="/usr/bin/g++-12", CUDAHOSTCXX="/usr/bin/g++-12")
    env.pop("USE_CUDA", None)
    check = subprocess.run([str(folder / "bin/python"), "-I", "-c", CHECK],
                           env=env, stdout=subprocess.PIPE, timeout=300, check=True)
    if check.stdout.splitlines()[-1:] != [b"DF_CUDA_OK"]:
        raise ValueError("Missing GPU result")


def provision():
    import fcntl

    if os.getuid() != 1000 or Path.home() != GPU.parent or Path(sys.prefix) != CPU:
        return "environment"
    if not supported():
        return "device"
    with (GPU.parent / ".df-r4.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if GPU.exists() or GPU.is_symlink():
            receipt = GPU / "packages.sha256"
            if (GPU.is_symlink() or not receipt.is_file() or receipt.is_symlink()
                    or receipt.read_text() != IDENTITY):
                return "conflict"
            verify(GPU)
            return "ready"
        if shutil.disk_usage(GPU.parent).free < 6 * 1024**3:
            return "space"
        deadline = time.monotonic() + 1500
        with tempfile.TemporaryDirectory(dir=GPU.parent) as tmp:
            stage = Path(tmp) / "engine"
            try:
                files = {k: fetch(item, Path(tmp), deadline) for k, item in PINS.items()}
            except (OSError, ValueError):
                return "download"
            print("DF_PROGRESS=Installing the verified NVIDIA packages", flush=True)
            prepare(stage, files)
            verify(stage)
            script = stage / "bin/deformetrica"
            script.write_text("#!" + str(GPU / "bin/python") + "\n" +
                              (CPU / "bin/deformetrica").read_text().split("\n", 1)[1])
            script.chmod(0o755)
            if GPU.exists() or GPU.is_symlink():
                return "conflict"
            stage.rename(GPU)
            try:
                verify(GPU)
                (GPU / "packages.sha256").write_text(IDENTITY)
            except BaseException:
                GPU.rename(stage)
                raise
            return "ready"


if __name__ == "__main__":
    try:
        result = provision()
    except Exception as error:
        print(type(error).__name__, file=sys.stderr)
        result = "check"
    print("DF_GPU=" + result)
