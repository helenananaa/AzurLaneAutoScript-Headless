// ARM64 EGL forwarding for the EN Unity client on MuMu. The platform library
// owns every actual EGL call. No other process participates in observation.
#define EGL_EGLEXT_PROTOTYPES 1
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2.h>
#include <android/choreographer.h>
#include <android/looper.h>
#include <android/log.h>
#include <dlfcn.h>
#include <pthread.h>
#include <time.h>
#include <unistd.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "libANGLE/renderer/null/Il2CppNamespaceProbe.h"
#include "libANGLE/renderer/null/ObserverServer.h"

namespace {
template <class F> F entry(const char *name) {
    static void *lib = dlopen("libEGL_alas_platform.so", RTLD_NOW | RTLD_LOCAL);
    F function = lib ? reinterpret_cast<F>(dlsym(lib, name)) : nullptr;
    if (!function) {
        __android_log_print(ANDROID_LOG_ERROR, "ALAS_ARM", "Missing platform entry %s", name);
        std::abort();
    }
    return function;
}

bool selected() {
    // A zygote child may inherit this library.
    thread_local pid_t ownerPid = -1;
    thread_local bool enabled = false;
    if (getpid() != ownerPid) {
        ownerPid = getpid();
        char buf[128]{};
        FILE *f = fopen("/proc/self/cmdline", "rb");
        enabled = f && fread(buf, 1, sizeof(buf) - 1, f) && !strcmp(buf, "com.YoStarEN.AzurLane");
        if (f) fclose(f);
    }
    return enabled;
}

struct Current {
    EGLContext context = EGL_NO_CONTEXT;
    EGLSurface surface = EGL_NO_SURFACE;
    EGLDisplay display = EGL_NO_DISPLAY;
    bool busy = false;
    uint64_t samples = 0;
    int64_t last = 0;
    AChoreographer *choreographer = nullptr;
    using FrameCount = int32_t (*)();
    FrameCount frameCount = nullptr;
    int32_t lastFrame = -1;
    pid_t unityTid = 0;
};
thread_local Current current;

struct Sampling {
    Sampling() { current.busy = true; }
    ~Sampling() { current.busy = false; }
};

void onFrame(int64_t, void *);

void watchUnityFrames() {
    if (current.choreographer || !ALooper_forThread()) return;
    const auto probe = rx::alas::ProbeIl2CppDynamicSymbols();
    if (!probe.dynamicParsed || probe.symbolCount != rx::alas::kIl2CppAllowlistSize ||
        !probe.symbols[17] || !probe.symbols[6]) return;
    using Resolve = void *(*)(const char *);
    using ThreadCurrent = void *(*)();
    if (!reinterpret_cast<ThreadCurrent>(probe.symbols[6])()) return;
    auto resolve = reinterpret_cast<Resolve>(probe.symbols[17]);
    auto count = reinterpret_cast<Current::FrameCount>(resolve("UnityEngine.Time::get_frameCount()"));
    if (!count) return;
    auto choreographer = AChoreographer_getInstance();
    if (!choreographer) return;
    current.choreographer = choreographer;
    current.unityTid = gettid();
    current.frameCount = count;
    current.lastFrame = count();
    __android_log_print(ANDROID_LOG_INFO, "ALAS_ARM", "Unity frame watch tid=%d frame=%d",
                        current.unityTid, current.lastFrame);
    AChoreographer_postFrameCallback64(choreographer, onFrame, nullptr);
}

void publish(EGLDisplay display, EGLSurface surface, bool swapping) {
    if (current.busy || !selected()) return;
    Sampling guard;
    const auto ctx = eglGetCurrentContext();
    if (!ctx || !surface || !display || display != eglGetCurrentDisplay() ||
        surface != eglGetCurrentSurface(EGL_DRAW)) return;
    if (swapping) {
        char name[32]{};
        if (pthread_getname_np(pthread_self(), name, sizeof(name)) || strcmp(name, "UnityMain")) return;
        auto query = reinterpret_cast<decltype(&glGetString)>(eglGetProcAddress("glGetString"));
        if (!query) {
            static void *gles = dlopen("libGLESv2.so", RTLD_NOW | RTLD_LOCAL);
            if (gles) query = reinterpret_cast<decltype(query)>(dlsym(gles, "glGetString"));
        }
        auto vendor = query ? reinterpret_cast<const char *>(query(GL_VENDOR)) : nullptr;
        auto renderer = query ? reinterpret_cast<const char *>(query(GL_RENDERER)) : nullptr;
        if (!vendor || !renderer || strcmp(vendor, "Google Inc. (NULL)") ||
            strcmp(renderer, "ANGLE (NULL, NULL, )")) {
            current.context = EGL_NO_CONTEXT;
            return;
        }
        if (current.context != ctx) {
            __android_log_print(ANDROID_LOG_INFO, "ALAS_ARM", "UnityMain tid=%d vendor=%s renderer=%s",
                                gettid(), vendor, renderer);
        }
        current.context = ctx;
        current.display = display;
        current.surface = surface;
    }
    if (current.context != ctx || current.display != display || current.surface != surface) return;
    // MuMu can dispatch only the first swap through ARM. Later live context
    // queries on that same Unity thread are additional sampling opportunities.
    // Every generation still comes from the real typed observer, never a clock.
    struct timespec now{};
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return;
    int64_t ns = now.tv_sec * 1000000000LL + now.tv_nsec;
    if (ns - current.last < 16000000) return;
    current.last = ns;
    EGLint width = 0, height = 0;
    if (!eglQuerySurface(display, surface, EGL_WIDTH, &width) ||
        !eglQuerySurface(display, surface, EGL_HEIGHT, &height) || width != 1280 || height != 720) return;
    rx::alas::StartObserverServer();
    rx::alas::ObserverFrameTick(++current.samples, width, height);
    if (swapping && current.samples == 1) watchUnityFrames();
}

// Some MuMu builds forward only the initial swap and no subsequent EGL
// queries through ARM. Vsync merely wakes the original Unity looper. A new
// engine frame and the same validated EGL binding are both required.
void onFrame(int64_t, void *) {
    if (!current.choreographer || current.unityTid != gettid() || !selected()) return;
    AChoreographer_postFrameCallback64(current.choreographer, onFrame, nullptr);
    if (current.busy || !current.context || !current.surface) return;
    {
        Sampling guard;
        if (eglGetCurrentContext() != current.context || eglGetCurrentDisplay() != current.display ||
            eglGetCurrentSurface(EGL_DRAW) != current.surface) return;
        const auto frame = current.frameCount();
        if (frame <= current.lastFrame) return;
        current.lastFrame = frame;
    }
    publish(current.display, current.surface, false);
}
}  // namespace

extern "C" __attribute__((visibility("default"))) const char *
eglQueryStringImplementationANDROID(EGLDisplay dpy, EGLint name) {
    static auto next = entry<decltype(&eglQueryStringImplementationANDROID)>("eglQueryStringImplementationANDROID");
    return next(dpy, name);
}
