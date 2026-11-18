#!/usr/bin/env python3
"""Collect the Mac LLVM compiler, wasm64 guest and managed framework for UnrealSharp."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


def digest(path):
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
        return sha.hexdigest()


def unique(root, name):
    matches = list(root.rglob(name))
    if len(matches) != 1:
        raise ValueError(f"Expected one {name} under {root}, found {matches}")
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("work", "framework", "coreclr-product", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    opts = parser.parse_args()
    source = opts.work / "runtimelab"
    binaries = source / "artifacts/bin/coreclr"
    compiler = binaries / "osx.arm64.Release/ilc"
    sdk = binaries / "browser.wasm64.Release/aotsdk"
    portable = json.loads((opts.coreclr_product / "RuntimeProduct.json").read_text())
    inherited = {Path(x["Path"]).name: x for x in portable["Product"]["Assets"] if x["Path"].endswith(".a")}
    if opts.out.exists():
        parser.error("Choose a new product output directory.")
    opts.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=opts.out.parent) as scratch:
        stage = Path(scratch) / "product"
        assets = []

        def collect(path, group):
            relative = group + "/" + path.name
            target = stage / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            assets.append(dict(Path=relative, Kind=group, Bytes=target.stat().st_size, Sha256=digest(target)))
            return relative

        for path in sorted(compiler.iterdir()):
            if path.suffix in (".dll", ".json", ".dylib") and "llvm32" not in path.name:
                collect(path, "tools")
        if not (stage / "tools/libclrjit_universal_llvm64_arm64.dylib").is_file():
            raise FileNotFoundError("Missing Mac arm64 wasm64 compiler")
        libraries = {p.name: p for p in opts.framework.glob("*.dll")}
        for name in ("System.Private.CoreLib", "System.Private.Reflection.Execution", "System.Private.StackTraceMetadata", "System.Private.TypeLoader"):
            libraries[name + ".dll"] = sdk / (name + ".dll")
        for name in sorted(libraries):
            collect(libraries[name], "managed")
        sequence = []
        for name in ("main.cpp.o", "libPortableRuntime.a", "libstandalonegc-disabled.a", "libaotminipal.a",
                     "libEmulatedExceptionHandling.a", "libSystem.Native.a", "libSystem.Globalization.Native.a",
                     "libSystem.Globalization.Native.Icudt.a"):
            sequence.append(collect(unique(opts.work / "Guest", name), "native"))
        for name in ("libSystem.Native.TimeZoneData.Invariant.a", "libSystem.IO.Compression.Native.a", "libicui18n.a",
                     "libicuuc.a", "libicudata.a", "libz.a", "libzstd.a"):
            item = inherited[name]
            path = opts.coreclr_product / item["Path"]
            if digest(path) != item["Sha256"]:
                raise ValueError(f"Changed runtime dependency: {path}")
            sequence.append(collect(path, "native"))
        sequence.append(collect(unique(opts.work / "Guest", "StackTraceIpCanary.cpp.o"), "native"))
        javascript = collect(source / "src/native/libs/System.Native/pal_random.lib.js", "js")
        product = dict(RuntimeFlavor="NativeAot", TargetOS="browser", Architecture="wasm64",
                       SourceRevision=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip(),
                       Abi=dict(PointerSize=8, NativePthreads=True, ManagedThreads=False, LowerMemory64=True,
                                NativeExceptions="emscripten", ManagedExceptions="emulated"),
                       Compiler="tools/ilc.dll", LinkSequence=sequence, JavaScript=javascript,
                       Assets=assets)
        envelope = dict(Schema="UnrealSharp.WasmNativeAotProduct", SchemaVersion=1, Product=product)
        key = hashlib.sha256(json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        (stage / "RuntimeProduct.json").write_text(json.dumps(dict(envelope, NativeProductKey=key), indent=2) + "\n")
        stage.rename(opts.out)
        print(key)


if __name__ == "__main__":
    main()
