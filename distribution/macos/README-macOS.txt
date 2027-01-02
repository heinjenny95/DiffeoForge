DiffeoForge for macOS
Internal test build for education, research or evaluation

Choose Apple menu > About This Mac. Check the chip and macOS version.
Use the AppleSilicon image for an Apple M-series chip, or Intel for an Intel processor.
The minimum system is macOS 15. The app includes Deformetrica 4.3.0 with Python
3.8 and Torch 1.6. Calculations run on the CPU. Review Deformetrica-LICENSE.txt
and DiffeoForge-LICENSE.txt in this disk image before using the software.

INSTALL
1. Open the DMG and drag DiffeoForge.app to Applications.
2. Eject the disk image. Open DiffeoForge in Applications.
3. This test build has an ad hoc signature and lacks Apple notarization. If
   macOS blocks launch, confirm the file and checksum with the distributor
   or your IT team. Leave system security protections enabled.
4. If DiffeoForge asks for Apple Command Line Tools, choose Open Installer.
   Complete Apple's setup before starting a pilot. If setup is unavailable,
   ask your administrator for Command Line Tools for Xcode.
5. On an M-series Mac, accept Apple's Rosetta installation prompt if needed.
   The interface runs natively and the Intel calculation engine uses Rosetta.
   Rosetta and Command Line Tools may require an internet connection.

FIRST CHECK
In Deformetrica setup, use Existing alignment > Open alignment viewer to inspect
already aligned meshes in their supplied coordinates before confirming alignment.
The mounted DMG includes the public CC0 synthetic meshes and an example config.
Copy the entire Example folder into Documents before using it. Do not save a
project inside the DMG or inside DiffeoForge.app. The native reference executable
is selected from the application's isolated environment; no system Python or
pip installation is needed. The example is a software check, not anatomy approval.
The first KeOps computation compiles formula-specific CPU kernels and can take
several minutes. Later runs reuse the local cache. This one-time setup is separate
from optimization iterations; detailed compiler messages remain in the run log.
Under Atlas stopping rule, Morphospace stability · no iteration limit
uses the 200- and 400-iteration stability checks with an open-ended joint fit.
Cancellation and technical stops still apply.

Keep Windows projects unchanged while testing a copy on Mac. Existing native
checkpoints are tied to their original runtime and platform; do not move a Windows
or Linux checkpoint into this Mac runtime and expect a compatible continuation.

SCOPE
Automated Mac build/execution evidence accompanies the package. Interactive first
use on the colleague's own hardware remains the next check. Please record the Mac
chip, macOS version, exact error and diagnostic log if anything fails. CPU runs may
be slower than an NVIDIA-accelerated Windows run. Numerical completion and anatomy
approval remain separate.

The distributor keeps the build evidence and a matching SHA-256 checksum.
