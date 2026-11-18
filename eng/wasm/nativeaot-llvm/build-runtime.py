#!/usr/bin/env python3
"""Build the portable NativeAOT guest and its matching managed CoreLib for UE Wasm64."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess

REVISION = "527a565752062b20bb9693eea6c884b34ecce7bf"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True,
                        help="Work directory prepared by build-compiler.py")
    parser.add_argument("--em-cache", type=Path, required=True)
    parser.add_argument("--icu", type=Path, required=True,
                        help="Wasm64 ICU installation with include/unicode and lib/icudt.dat")
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args()
    work = options.work.resolve()
    source = work / "runtimelab"
    build = work / "Guest"
    if options.jobs < 1 or not (source / ".git").exists():
        parser.error("Prepare the compiler work directory and use a positive job count.")
    icu = options.icu.resolve()
    for asset in ("include/unicode/ucol.h", "lib/icudt.dat", "lib/libicui18n.a", "lib/libicuuc.a", "lib/libicudata.a"):
        if not (icu / asset).is_file():
            parser.error(f"Missing target ICU input: {icu / asset}")
    for tool in ("emcmake", "cmake", "ninja"):
        if not shutil.which(tool):
            parser.error(f"Activate the project's Emscripten SDK and place {tool} on PATH.")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if revision != REVISION:
        parser.error(f"Expected runtimelab {REVISION} in {source}, found {revision}")
    patch = Path(__file__).with_name("wasm64-runtime.patch").resolve()
    applied = subprocess.run(["git", "apply", "--reverse", "--check", str(patch)],
                             cwd=source, capture_output=True)
    if applied.returncode:
        subprocess.run(["git", "apply", "--check", str(patch)], cwd=source, check=True)
        subprocess.run(["git", "apply", str(patch)], cwd=source, check=True)
    environment = dict(os.environ, EM_CACHE=str(options.em_cache.resolve()))
    # Clang searches CPATH even in a cross build. Host Homebrew or SDK headers
    # are not part of the Emscripten sysroot or the selected target ICU.
    for name in ("CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH", "LIBRARY_PATH"):
        environment.pop(name, None)
    flags = "-m64 -pthread -msimd128"
    subprocess.run(["emcmake", "cmake", "-G", "Ninja", "-S", "src/coreclr", "-B", str(build),
                    f"-DCMAKE_ICU_DIR={icu}", "-DCLR_CMAKE_TARGET_ARCH=wasm", "-DCLR_CMAKE_TARGET_OS=browser",
                    "-DCMAKE_BUILD_TYPE=Release", "-DCLR_CMAKE_RUNTIME_CORECLR=ON",
                    "-DCLR_CMAKE_WASM_JS_EH=ON", f"-DCMAKE_C_FLAGS={flags}",
                    f"-DCMAKE_CXX_FLAGS={flags}", f"-DCMAKE_ASM_FLAGS={flags}",
                    "-DCMAKE_EXE_LINKER_FLAGS=-m64 -pthread",
                    f"-DCMAKE_INSTALL_PREFIX={work / 'Target'}"], cwd=source, env=environment, check=True)
    subprocess.run(["cmake", "--build", str(build), "--parallel", str(options.jobs), "--target",
                    "PortableRuntime", "standalonegc-disabled", "aotminipal", "bootstrapperdll",
                    "EmulatedExceptionHandling", "StackTraceIpCanary", "System.Native-Static",
                    "System.Globalization.Native-Static", "System.Globalization.Native.Icudt"],
                   cwd=source, env=environment, check=True)
    subprocess.run(["./dotnet.sh", "build", "src/coreclr/nativeaot/System.Private.StackTraceMetadata/src/System.Private.StackTraceMetadata.csproj",
                    "-c", "Release", f"-p:IntermediatesDir={build}", "-p:Platform=wasm64",
                    "-p:TargetArchitecture=wasm64", "-p:TargetOS=browser", "-p:TargetsWasm=true",
                    "-p:TargetsSingleThreadedWasm=true", "-p:RunAnalyzers=false",
                    "-p:ImportDirectoryPackagesProps=false", "-p:ManagePackageVersionsCentrally=false"],
                   cwd=source, env=environment, check=True)
    print(source / "artifacts/bin/coreclr/browser.wasm64.Release/aotsdk/System.Private.CoreLib.dll")


if __name__ == "__main__":
    main()
