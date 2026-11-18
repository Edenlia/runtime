#!/usr/bin/env bash
#
# This file invokes cmake and generates the build system for Clang.
#

scriptroot="$( cd -P "$( dirname "$0" )" && pwd )"
reporoot="$(cd "$scriptroot"/../..; pwd -P)"

if [[ "$#" -lt 4 ]]; then
  echo "Usage..."
  echo "gen-buildsys.sh <path to top level CMakeLists.txt> <path to intermediate directory> <Architecture> <Os> <compiler> [build flavor] [ninja] [scan-build] [cmakeargs]"
  echo "Specify the path to the top level CMake file."
  echo "Specify the path that the build system files are generated in."
  echo "Specify the host architecture (the architecture the built tools should run on)."
  echo "Specify the name of compiler (clang or gcc)."
  echo "Optionally specify the build configuration (flavor.) Defaults to DEBUG."
  echo "Optionally specify 'scan-build' to enable build with clang static analyzer."
  echo "Use the Ninja generator instead of the Unix Makefiles generator."
  echo "Pass additional arguments to CMake call."
  exit 1
fi

host_arch="$3"
target_os="$4"
compiler="$5"

if [[ "$compiler" != "default" ]]; then
    nativescriptroot="$( cd -P "$scriptroot/../common/native" && pwd )"
    build_arch="$host_arch" compiler="$compiler" . "$nativescriptroot/init-compiler.sh"

    CCC_CC="$CC"
    CCC_CXX="$CXX"
fi

export CCC_CC CCC_CXX

buildtype=DEBUG
code_coverage=OFF
build_tests=OFF
scan_build=OFF
generator="Unix Makefiles"
__UnprocessedCMakeArgs=()

for i in "${@:6}"; do
    upperI="$(echo "$i" | tr "[:lower:]" "[:upper:]")"
    case "$upperI" in
      # Possible build types are DEBUG, CHECKED, RELEASE, RELWITHDEBINFO.
      DEBUG | CHECKED | RELEASE | RELWITHDEBINFO)
      buildtype="$upperI"
      ;;
      NINJA)
      generator=Ninja
      ;;
      SCAN-BUILD)
      echo "Static analysis is turned on for this build."
      scan_build=ON
      ;;
      *)
      __UnprocessedCMakeArgs+=("$i")
    esac
done

cmake_extra_defines=
if [[ "$CROSSCOMPILE" == "1" ]]; then
    platform="$(uname -s | tr '[:upper:]' '[:lower:]')"
    # OSX doesn't use rootfs; OpenHarmony uses its NDK toolchain
    if ! [[ -n "$ROOTFS_DIR" || "$platform" == "darwin" || "$target_os" == "openharmony" ]]; then
        echo "ROOTFS_DIR not set for crosscompile"
        exit 1
    fi

    TARGET_BUILD_ARCH="$host_arch"
    export TARGET_BUILD_ARCH

    cmake_extra_defines="$cmake_extra_defines -C $scriptroot/tryrun.cmake"

    if [[ "$platform" == "darwin" ]]; then
        cmake_extra_defines="$cmake_extra_defines -DCMAKE_SYSTEM_NAME=Darwin"
    elif [[ "$target_os" == "openharmony" ]]; then
        # OpenHarmony NDK toolchain is injected by build-commons.sh; do not override it.
        true
    else
        cmake_extra_defines="$cmake_extra_defines -DCMAKE_TOOLCHAIN_FILE=$scriptroot/../common/cross/toolchain.cmake"
    fi
fi

if ! cmake_command=$(command -v cmake); then
    echo "CMake was not found in PATH."
    exit 1
fi

if [[ "$scan_build" == "ON" && -n "$SCAN_BUILD_COMMAND" ]]; then
    cmake_command="$SCAN_BUILD_COMMAND $cmake_command"
fi

cmake_extra_defines_wasm=()
if [[ "$host_arch" == "wasm" || "$host_arch" == "wasm64" ]]; then
    . "$scriptroot"/../wasm/wasm-tool-cache.sh
    if [[ "$target_os" == "browser" ]]; then
        if [[ -z "$EMSDK_PATH" ]]; then
            if EMSDK_PATH="$(wasm_tool_cache_dir emscripten "$reporoot"/src/mono/browser/emscripten-version.txt "$reporoot")"; then
                export EMSDK_PATH
            else
                echo "Error: You need to set the EMSDK_PATH environment variable pointing to the emscripten SDK root."
                exit 1
            fi
        fi
        # Activation intentionally removes these Emscripten overrides. Preserve
        # explicit runtime build routing, as the Windows entry point does, so
        # CMake and its child drivers use the same selected config/private cache.
        __runtime_em_cache="${EM_CACHE:-}"
        __runtime_em_config="${EM_CONFIG:-}"
        export EMSDK_QUIET=1 && source "$EMSDK_PATH"/emsdk_env.sh
        if [[ -n "$__runtime_em_cache" ]]; then export EM_CACHE="$__runtime_em_cache"; fi
        if [[ -n "$__runtime_em_config" ]]; then export EM_CONFIG="$__runtime_em_config"; fi
        unset __runtime_em_cache __runtime_em_config
        cmake_command="emcmake $cmake_command"
        if [[ "$host_arch" == "wasm64" ]]; then
            # The Emscripten toolchain derives pointer size from CMAKE_C_FLAGS.
            # Select Memory64 before project() runs its compiler/size probes.
            cmake_extra_defines_wasm+=("-DCMAKE_C_FLAGS=${CFLAGS:-} -m64"
                                      "-DCMAKE_CXX_FLAGS=${CXXFLAGS:-} -m64"
                                      "-DCMAKE_EXE_LINKER_FLAGS=${LDFLAGS:-} -m64")
        else
            # This feature cache was generated for wasm32. Do not assume its
            # ABI-dependent results also hold for Memory64.
            # The -C flag must be early in the command line to be effective.
            cmake_extra_defines="-C $scriptroot/tryrun.browser.cmake $cmake_extra_defines"
        fi
    elif [[ "$target_os" == "wasi" && "$host_arch" == "wasm" ]]; then
        # Like eng/AcquireWasiSdk.targets, only use $WASI_SDK_PATH when it is the expected version,
        # so native code built here links with the runtime built by MSBuild.
        if [[ -n "$WASI_SDK_PATH" ]]; then
            wasi_sdk_expected_version="$(tr -d '[:space:]' < "$reporoot"/eng/wasm/wasi-sdk-version.txt)"
            wasi_sdk_actual_version=
            if [[ -f "$WASI_SDK_PATH/VERSION" ]]; then
                read -r wasi_sdk_actual_version _ < "$WASI_SDK_PATH/VERSION"
            fi
            if [[ "$wasi_sdk_actual_version" != "$wasi_sdk_expected_version" ]] && \
                wasi_sdk_cache_path="$(wasm_tool_cache_dir wasi-sdk "$reporoot"/eng/wasm/wasi-sdk-version.txt "$reporoot")"; then
                echo "WASI_SDK_PATH is version '$wasi_sdk_actual_version', not '$wasi_sdk_expected_version'; using $wasi_sdk_cache_path"
                export WASI_SDK_PATH="$wasi_sdk_cache_path"
            fi
        fi
        if [[ -z "$WASI_SDK_PATH" ]]; then
            if WASI_SDK_PATH="$(wasm_tool_cache_dir wasi-sdk "$reporoot"/eng/wasm/wasi-sdk-version.txt "$reporoot")"; then
                export WASI_SDK_PATH
            else
                echo "Error: You need to set the WASI_SDK_PATH environment variable pointing to the WASI SDK root."
                exit 1
            fi
        fi
        cmake_extra_defines_wasm=("-DCLR_CMAKE_TARGET_OS=wasi" "-DCMAKE_TOOLCHAIN_FILE=${WASI_SDK_PATH}/share/cmake/wasi-sdk-p2.cmake")
    else
        echo "Error: Unsupported WebAssembly target: $target_os-$host_arch." >&2
        exit 1
    fi
fi

# CMake detects the compiler only on a build directory's first configure. Later configures keep the
# cached compiler even when the toolchain file, CC/CXX or a cmake wrapper such as emcmake now select a
# different one, for example a new SDK version in the versioned wasm tool cache. Record those inputs
# next to the cache and reconfigure from scratch when they change.
compiler_inputs="CMAKE_TOOLCHAIN_FILE=${CMAKE_TOOLCHAIN_FILE:-}"$'\n'"CC=${CC:-}"$'\n'"CXX=${CXX:-}"$'\n'"HOST_ARCH=$host_arch"
for arg in $cmake_extra_defines "${__UnprocessedCMakeArgs[@]}" "${cmake_extra_defines_wasm[@]}"; do
    case "$arg" in
        -DCMAKE_TOOLCHAIN_FILE=*|-DCMAKE_TOOLCHAIN_FILE:*=*|-DCMAKE_C_FLAGS=*|-DCMAKE_CXX_FLAGS=*|-DCMAKE_EXE_LINKER_FLAGS=*) compiler_inputs+=$'\n'"$arg" ;;
    esac
done
# The compiler's version, which changes when the compiler behind an unchanged path is replaced, e.g. by an
# Xcode update (/usr/bin/clang is a shim) or a distro package upgrade.
if [[ -n "${CC:-}" ]]; then
    compiler_inputs+=$'\n'"$("$CC" --version 2>/dev/null | head -n 1)"
fi
# The cmake command, including any wrapper such as emcmake or scan-build, resolved to full paths.
for tool in $cmake_command; do
    compiler_inputs+=$'\n'"$(command -v "$tool" || echo "$tool")"
done

compiler_inputs_file="$2/cmake_compiler_inputs.txt"
cmake_fresh=()
if [[ -f "$2/CMakeCache.txt" && "$(cat "$compiler_inputs_file" 2>/dev/null)" != "$compiler_inputs" ]]; then
    echo "CMake compiler inputs changed since $2 was last configured; reconfiguring from scratch."
    cmake_fresh=("--fresh")
    # Also delete the previous compiler's outputs: ninja and make rebuild an object only when its command
    # line changes, which it doesn't when the compiler at the same path is replaced (e.g. an Xcode update).
    if [[ -f "$compiler_inputs_file" ]]; then
        cmake --build "$2" --target clean
    fi
fi

$cmake_command \
  "${cmake_fresh[@]}" \
  --no-warn-unused-cli \
  -G "$generator" \
  "-DCMAKE_BUILD_TYPE=$buildtype" \
  "-DCMAKE_INSTALL_PREFIX=$__CMakeBinDir" \
  $cmake_extra_defines \
  "${__UnprocessedCMakeArgs[@]}" \
  "${cmake_extra_defines_wasm[@]}" \
  -S "$1" \
  -B "$2" \
  && printf '%s\n' "$compiler_inputs" > "$compiler_inputs_file"

# don't add anything after this line so the cmake exit code gets propagated correctly
