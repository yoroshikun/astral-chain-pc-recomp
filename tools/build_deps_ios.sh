#!/bin/sh
# Static libraries of the game's dependencies for iOS (docs/ios.md): SDL3, Opus, libvpx and zstd built from pinned
# sources, and MoltenVK from Khronos' release xcframework. On iOS MoltenVK replaces the Vulkan loader: the app links
# its static library and calls it directly. The versions are Homebrew's on the Mac the macOS port is built with.
#
#   tools/build_deps_ios.sh sim       arm64 iOS Simulator -> toolchain/ios-sim/{include,lib}
#   tools/build_deps_ios.sh device    arm64 iPhone / iPad  -> toolchain/ios/{include,lib}
#
# Sources are downloaded once into $IOS_DEPS_SRC (default build/ios-deps-src) and checked against their SHA-256.
# Needs Xcode with the iOS SDKs, cmake and curl. Downloads use IPv4 (docs/macos.md: IPv6 to GitHub can stall).
set -eu

case "${1:-}" in
    sim) SDK=iphonesimulator; TRIPLE=arm64-apple-ios17.0-simulator; OUT=ios-sim; MVK_SLICE=ios-arm64_x86_64-simulator ;;
    device) SDK=iphoneos; TRIPLE=arm64-apple-ios17.0; OUT=ios; MVK_SLICE=ios-arm64 ;;
    *) echo "usage: $0 sim|device" >&2; exit 2 ;;
esac

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC=${IOS_DEPS_SRC:-$ROOT/build/ios-deps-src}
PREFIX=$ROOT/toolchain/$OUT
WORK=$SRC/work-$OUT
SYSROOT=$(xcrun --sdk $SDK --show-sdk-path)
JOBS=$(sysctl -n hw.ncpu)
mkdir -p "$SRC" "$WORK" "$PREFIX/include" "$PREFIX/lib"

SDL_VER=3.4.20
OPUS_VER=1.6.1
VPX_VER=1.17.0
ZSTD_VER=1.5.7
MVK_VER=1.4.2

fetch() {   # url file sha256
    if [ ! -f "$SRC/$2" ]; then
        echo "fetch $1"
        curl -4 -fL --retry 3 -o "$SRC/$2.part" "$1"
        mv "$SRC/$2.part" "$SRC/$2"
    fi
    got=$(shasum -a 256 "$SRC/$2" | cut -d' ' -f1)
    if [ "$got" != "$3" ]; then
        echo "$SRC/$2: sha256 $got, expected $3" >&2
        exit 1
    fi
}

unpack() {   # file dir
    rm -rf "$WORK/$2"
    mkdir -p "$WORK/$2"
    tar -xf "$SRC/$1" -C "$WORK/$2" --strip-components 1
}

# CMake's own iOS support: CMAKE_SYSTEM_NAME iOS picks the SDK from CMAKE_OSX_SYSROOT.
cmake_build() {   # source dir, extra args...
    dir=$1; shift
    cmake -S "$dir" -B "$dir/build-ios" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_SYSTEM_NAME=iOS \
        -DCMAKE_OSX_SYSROOT="$SDK" -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_DEPLOYMENT_TARGET=17.0 \
        -DCMAKE_INSTALL_PREFIX="$PREFIX" -DBUILD_SHARED_LIBS=OFF "$@"
    cmake --build "$dir/build-ios" -j "$JOBS"
    cmake --install "$dir/build-ios"
}

fetch https://github.com/libsdl-org/SDL/releases/download/release-$SDL_VER/SDL3-$SDL_VER.tar.gz SDL3-$SDL_VER.tar.gz \
    f3bb06f55bed9557227a700af2ea62e49497ebdf58037732a731a5fb3ef8581f
fetch https://downloads.xiph.org/releases/opus/opus-$OPUS_VER.tar.gz opus-$OPUS_VER.tar.gz \
    6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1
fetch https://github.com/webmproject/libvpx/archive/refs/tags/v$VPX_VER.tar.gz libvpx-$VPX_VER.tar.gz \
    1020f184046187baa2985dbde38e0691f49c44088bca7a1842b0236c6081dc0a
fetch https://github.com/facebook/zstd/releases/download/v$ZSTD_VER/zstd-$ZSTD_VER.tar.gz zstd-$ZSTD_VER.tar.gz \
    eb33e51f49a15e023950cd7825ca74a4a2b43db8354825ac24fc1b7ee09e6fa3
fetch https://github.com/KhronosGroup/MoltenVK/releases/download/v$MVK_VER/MoltenVK-all.tar MoltenVK-all-$MVK_VER.tar \
    562a15a29bc358446a56a4091c5f7e08f604184187c1d34f712148b61ef17276

# SDL3: static, with the UIKit video driver and the Game Controller framework.
unpack SDL3-$SDL_VER.tar.gz sdl
cmake_build "$WORK/sdl" -DSDL_SHARED=OFF -DSDL_STATIC=ON -DSDL_TEST_LIBRARY=OFF -DSDL_EXAMPLES=OFF -DSDL_TESTS=OFF

unpack opus-$OPUS_VER.tar.gz opus
cmake_build "$WORK/opus" -DOPUS_BUILD_PROGRAMS=OFF -DOPUS_BUILD_TESTING=OFF

unpack zstd-$ZSTD_VER.tar.gz zstd
cmake_build "$WORK/zstd/build/cmake" -DZSTD_BUILD_PROGRAMS=OFF -DZSTD_BUILD_SHARED=OFF -DZSTD_BUILD_STATIC=ON \
    -DZSTD_BUILD_TESTS=OFF -DZSTD_MULTITHREAD_SUPPORT=ON

# libvpx: the decoders only (runtime/ov_media.c plays the game's VP9 movies). Its configure knows arm64-darwin-gcc
# (iPhone) only; for the Simulator the same target is pointed at the Simulator SDK and its version flag. Its Makefile
# cannot take a path with spaces, so it installs into a temporary directory first.
unpack libvpx-$VPX_VER.tar.gz vpx
if [ "$OUT" = ios-sim ]; then
    sed -i '' -e 's/show_darwin_sdk_path iphoneos/show_darwin_sdk_path iphonesimulator/' \
        -e 's/-miphoneos-version-min=/-mios-simulator-version-min=/' "$WORK/vpx/build/make/configure.sh"
fi
sed -i '' -e 's/IOS_VERSION_MIN="[0-9.]*"/IOS_VERSION_MIN="17.0"/' "$WORK/vpx/build/make/configure.sh"
VPX_PREFIX=$(mktemp -d /tmp/vpx-ios.XXXXXX)
(
    mkdir -p "$WORK/vpx/build-ios" && cd "$WORK/vpx/build-ios"
    ../configure --target=arm64-darwin-gcc --prefix="$VPX_PREFIX" --disable-examples --disable-tools --disable-docs \
        --disable-unit-tests --disable-vp8-encoder --disable-vp9-encoder --enable-static --disable-shared \
        --enable-pic --disable-install-bins
    make -j "$JOBS"
    make install
)
rm -rf "$PREFIX/include/vpx"
cp -R "$VPX_PREFIX/include/vpx" "$PREFIX/include/"
cp "$VPX_PREFIX/lib/libvpx.a" "$PREFIX/lib/"
rm -rf "$VPX_PREFIX"

# MoltenVK: the static library of this platform's slice, and the Vulkan headers it was built with.
rm -rf "$WORK/mvk" && mkdir -p "$WORK/mvk"
tar -xf "$SRC/MoltenVK-all-$MVK_VER.tar" -C "$WORK/mvk" \
    "MoltenVK/MoltenVK/static/MoltenVK.xcframework/$MVK_SLICE/libMoltenVK.a" "MoltenVK/MoltenVK/include"
cp "$WORK/mvk/MoltenVK/MoltenVK/static/MoltenVK.xcframework/$MVK_SLICE/libMoltenVK.a" "$PREFIX/lib/"
rm -rf "$PREFIX/include/vulkan" "$PREFIX/include/vk_video" "$PREFIX/include/MoltenVK"
cp -R "$WORK/mvk/MoltenVK/MoltenVK/include/"* "$PREFIX/include/"

echo "$TRIPLE ($SYSROOT): $(ls "$PREFIX/lib" | tr '\n' ' ')"
