#!/usr/bin/env python3
"""Build the experimental macOS Wasm64 NativeAOT compiler in an external work directory."""
import argparse
import os
from pathlib import Path
import platform
import subprocess

REVISION = "527a565752062b20bb9693eea6c884b34ecce7bf"
UPSTREAM = "https://github.com/dotnet/runtimelab.git"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--llvm-config", type=Path, required=True,
                        help="Directory containing LLVM 18 LLVMConfig.cmake")
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args()
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        parser.error("This compiler bootstrap targets macOS arm64.")
    if options.jobs < 1 or not (options.llvm_config / "LLVMConfig.cmake").is_file():
        parser.error("Provide a valid LLVM CMake config and a positive job count.")

    directory = options.work.resolve() / "runtimelab"
    patch = Path(__file__).with_name("wasm64-compiler.patch").resolve()
    if not directory.exists():
        directory.mkdir(parents=True)
        subprocess.run(["git", "init", "--quiet", str(directory)], check=True)
        subprocess.run(["git", "fetch", "--depth=1", UPSTREAM, REVISION], cwd=directory, check=True)
        subprocess.run(["git", "checkout", "--detach", "FETCH_HEAD"], cwd=directory, check=True)
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=directory, text=True).strip()
    if revision != REVISION:
        parser.error(f"Expected runtimelab {REVISION}, found {revision} in {directory}")
    already_applied = subprocess.run(["git", "apply", "--reverse", "--check", str(patch)],
                                     cwd=directory, capture_output=True).returncode == 0
    if not already_applied:
        subprocess.run(["git", "apply", "--check", str(patch)], cwd=directory, check=True)
        subprocess.run(["git", "apply", str(patch)], cwd=directory, check=True)
    environment = dict(os.environ, LLVM_CMAKE_CONFIG_RELEASE=str(options.llvm_config.resolve()))
    subprocess.run(["src/coreclr/build-runtime.sh", "-arm64", "-release", "-component", "llvmjit",
                    "-numproc", str(options.jobs), "-ninja"], cwd=directory, env=environment, check=True)
    subprocess.run(["./dotnet.sh", "build", "src/coreclr/tools/aot/ILCompiler/ILCompiler.csproj",
                    "-c", "Release", "-p:RunAnalyzers=false", "-p:ImportDirectoryPackagesProps=false",
                    "-p:ManagePackageVersionsCentrally=false"], cwd=directory, env=environment, check=True)
    print(directory / "artifacts/bin/coreclr/osx.arm64.Release/ilc/ilc.dll")


if __name__ == "__main__":
    main()
