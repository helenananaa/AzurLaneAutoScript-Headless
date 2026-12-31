"""Build the project-owned MuMu 15 EN observer. No ROM or game files are used."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
# EGL API of the tested 64-bit ARM runtime. The one non-NDK entry is explicit in C++.
API = frozenset("""
eglBindAPI eglBindTexImage eglChooseConfig eglClientWaitSync
eglClientWaitSyncKHR eglCopyBuffers eglCreateContext eglCreateImage
eglCreateImageKHR eglCreatePbufferFromClientBuffer eglCreatePbufferSurface eglCreatePixmapSurface
eglCreatePlatformPixmapSurface eglCreatePlatformWindowSurface eglCreateStreamFromFileDescriptorKHR eglCreateStreamKHR
eglCreateStreamProducerSurfaceKHR eglCreateSync eglCreateSyncKHR eglCreateWindowSurface
eglDestroyContext eglDestroyImage eglDestroyImageKHR eglDestroyStreamKHR
eglDestroySurface eglDestroySync eglDestroySyncKHR eglDupNativeFenceFDANDROID
eglGetCompositorTimingANDROID eglGetCompositorTimingSupportedANDROID eglGetConfigAttrib eglGetConfigs
eglGetCurrentContext eglGetCurrentDisplay eglGetCurrentSurface eglGetDisplay
eglGetError eglGetFrameTimestampSupportedANDROID eglGetFrameTimestampsANDROID eglGetNativeClientBufferANDROID
eglGetNextFrameIdANDROID eglGetPlatformDisplay eglGetProcAddress eglGetStreamFileDescriptorKHR
eglGetSyncAttrib eglGetSyncAttribKHR eglGetSystemTimeFrequencyNV eglGetSystemTimeNV
eglInitialize eglLockSurfaceKHR eglMakeCurrent eglPresentationTimeANDROID
eglQueryAPI eglQueryContext eglQueryStreamKHR eglQueryStreamTimeKHR
eglQueryStreamu64KHR eglQueryString eglQuerySurface eglReleaseTexImage
eglReleaseThread eglSetDamageRegionKHR eglSignalSyncKHR eglStreamAttribKHR
eglStreamConsumerAcquireKHR eglStreamConsumerGLTextureExternalKHR eglStreamConsumerReleaseKHR eglSurfaceAttrib
eglSwapBuffers eglSwapBuffersWithDamageKHR eglSwapInterval eglTerminate
eglUnlockSurfaceKHR eglWaitClient eglWaitGL eglWaitNative
eglWaitSync eglWaitSyncKHR
""".split())


def generate(include):
    missing = set(API)
    source = (ROOT / "overlays/mumu/GuestEgl.cpp").read_text(encoding="utf8")
    for header in ("egl.h", "eglext.h"):
        contents = (include / header).read_text(encoding="utf8")
        for result, name, parameters in re.findall(
                r"^EGLAPI (.+?)EGLAPIENTRY (egl\w+)\s*\(([^;]*)\);", contents, re.M):
            if name not in missing:
                continue
            missing.remove(name)
            args = [] if parameters == "void" else [
                re.search(r"\b\w+$", p.strip())[0] for p in parameters.split(",")]
            source += f'\nextern "C" __attribute__((visibility("default"))) {result}EGLAPIENTRY {name}({parameters}) {{\n'
            source += f'    static auto next = entry<decltype(&{name})>("{name}");\n'
            if name in ("eglSwapBuffers", "eglSwapBuffersWithDamageKHR"):
                source += "    publish(dpy, surface, true);\n"
            if name == "eglGetCurrentContext":
                source += """    EGLContext ctx = next();
    if (ctx && ctx == current.context && !current.busy)
        publish(current.display, current.surface, false);
    return ctx;
"""
            elif name == "eglGetProcAddress":
                source += """    auto func = next(procname);
    if (func && procname && selected()) {
        if (!strcmp(procname, "eglSwapBuffers")) return reinterpret_cast<decltype(func)>(&eglSwapBuffers);
        if (!strcmp(procname, "eglSwapBuffersWithDamageKHR"))
            return reinterpret_cast<decltype(func)>(&eglSwapBuffersWithDamageKHR);
    }
    return func;
"""
            else:
                if name == "eglDestroyContext":
                    source += "    if (ctx == current.context) current.context = EGL_NO_CONTEXT;\n"
                if name == "eglDestroySurface":
                    source += "    if (surface == current.surface) current.context = EGL_NO_CONTEXT;\n"
                source += f'    return next({", ".join(args)});\n'
            source += "}\n"
    if missing:
        raise ValueError(f"Missing NDK EGL declarations {sorted(missing)}")
    return source


def build(ndk: Path, output: Path):
    source = ROOT / "overlays/angle-g3/src"
    observer = source / "libANGLE/renderer/null"
    tools = ndk / "toolchains/llvm/prebuilt/windows-x86_64"
    with TemporaryDirectory(prefix="mu-egl-") as tmp:
        root = Path(tmp)
        # Standalone NDK build, outside Chromium's build and warning environment.
        common = root / "common"
        common.mkdir()
        (common / "platform.h").write_text("#define ANGLE_PLATFORM_ANDROID 1\n")
        (common / "unsafe_buffers.h").write_text(
            "#define ANGLE_UNSAFE_BUFFERS(...) __VA_ARGS__\n#define ANGLE_UNSAFE_TODO(...) __VA_ARGS__\n")
        code = (observer / "ObserverServer.cpp").read_text(encoding="utf8")
        if code.count('"alas.g3."') != 1:
            raise ValueError("Review ARM socket prefix")
        (root / "ObserverServer.cpp").write_text(code.replace('"alas.g3."', '"alas.g3.arm64."'), encoding="utf8")
        (root / "GuestEgl.cpp").write_text(generate(tools / "sysroot/usr/include/EGL"), encoding="utf8")
        subprocess.run([tools / "bin/clang++.exe", "--target=aarch64-linux-android29",
                        "-DANDROID=1", "-std=c++17", "-fvisibility=hidden", "-O2", "-fPIC", "-shared",
                        "-static-libstdc++", "-Wl,-z,max-page-size=16384", "-Wl,-soname,libEGL.so",
                        "-Wl,--no-undefined", "-Wl,--build-id=sha1", "-Wl,-s", "-I", source, "-I", root,
                        "GuestEgl.cpp", observer / "Il2CppNamespaceProbe.cpp", "ObserverServer.cpp",
                        "-llog", "-ldl", "-landroid", "-o", "libEGL.so"], cwd=root, check=True)
        binary = (root / "libEGL.so").read_bytes()
        if binary[:5] != b"\x7fELF\x02" or binary[18:20] != b"\xb7\x00" or b"alas.g3.arm64." not in binary:
            raise ValueError("Unexpected guest library")
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("xb") as stream:
            stream.write(binary)
        return hashlib.sha256(binary).hexdigest()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ndk", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(build(args.ndk.resolve(), args.output.resolve()))
