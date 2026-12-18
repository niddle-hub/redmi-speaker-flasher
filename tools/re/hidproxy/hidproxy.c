#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <setupapi.h>
#include <stdio.h>
#include <string.h>
#include <wchar.h>

typedef LONG NTSTATUS;
typedef void *PHIDP_PREPARSED_DATA;
typedef struct { ULONG Size; USHORT VendorID; USHORT ProductID; USHORT VersionNumber; } HIDD_ATTRIBUTES;

typedef void (WINAPI *pGetHidGuid)(GUID *);
typedef BOOLEAN (WINAPI *pGetPreparsed)(HANDLE, PHIDP_PREPARSED_DATA *);
typedef BOOLEAN (WINAPI *pFreePreparsed)(PHIDP_PREPARSED_DATA);
typedef NTSTATUS (WINAPI *pGetCaps)(PHIDP_PREPARSED_DATA, void *);
typedef BOOLEAN (WINAPI *pIo)(HANDLE, PVOID, ULONG);
typedef BOOLEAN (WINAPI *pGetAttr)(HANDLE, HIDD_ATTRIBUTES *);

static HMODULE g_real;
static pGetHidGuid r_GetHidGuid;
static pGetPreparsed r_GetPreparsedData;
static pFreePreparsed r_FreePreparsedData;
static pGetCaps r_GetCaps;
static pIo r_GetFeature, r_SetFeature, r_GetInputReport, r_SetOutputReport;
static pGetAttr r_GetAttributes;

static CRITICAL_SECTION g_cs;
static INIT_ONCE g_once = INIT_ONCE_STATIC_INIT;
static HANDLE g_log = INVALID_HANDLE_VALUE;
static LARGE_INTEGER g_freq, g_t0;

static HANDLE g_boot = INVALID_HANDLE_VALUE;
static BOOL g_broken;

static int cfg_passthrough, cfg_post_cmd_delay, cfg_max_retries, cfg_retry_delay;

#define MAX_TRACKED 32
static HANDLE g_known[MAX_TRACKED];
static int g_known_boot[MAX_TRACKED];

/* hidproxy.ini and hidproxy.log live next to this DLL (resolved at runtime). */
static wchar_t g_base_dir[MAX_PATH] = L".\\";

static void resolve_base_dir(void) {
    HMODULE mod = NULL;
    if (GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                           (LPCWSTR)&resolve_base_dir, &mod) && mod) {
        DWORD n = GetModuleFileNameW(mod, g_base_dir, MAX_PATH);
        if (n > 0 && n < MAX_PATH) {
            wchar_t *slash = wcsrchr(g_base_dir, L'\\');
            if (slash) slash[1] = 0;
        }
    }
}
#define BASE_DIR g_base_dir

static double now_ms(void) {
    LARGE_INTEGER t;
    QueryPerformanceCounter(&t);
    return (double)(t.QuadPart - g_t0.QuadPart) * 1000.0 / (double)g_freq.QuadPart;
}

static void logf_(const char *fmt, ...) {
    char line[1024];
    int n = snprintf(line, sizeof line, "%10.1f [%5lu] ", now_ms(), GetCurrentThreadId());
    va_list ap;
    va_start(ap, fmt);
    n += vsnprintf(line + n, sizeof line - n - 2, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof line - 3) n = sizeof line - 3;
    line[n++] = '\r';
    line[n++] = '\n';
    if (g_log != INVALID_HANDLE_VALUE) {
        DWORD w;
        WriteFile(g_log, line, n, &w, NULL);
    }
}

static void hexdump(char *out, size_t cap, const unsigned char *p, ULONG len, ULONG maxn) {
    size_t o = 0;
    ULONG n = len < maxn ? len : maxn;
    for (ULONG i = 0; i < n && o + 4 < cap; i++) o += snprintf(out + o, cap - o, "%02x", p[i]);
    out[o] = 0;
}

static BOOL CALLBACK init_once(PINIT_ONCE o, PVOID p, PVOID *c) {
    (void)o; (void)p; (void)c;
    InitializeCriticalSection(&g_cs);
    QueryPerformanceFrequency(&g_freq);
    QueryPerformanceCounter(&g_t0);

    wchar_t path[MAX_PATH], ini[MAX_PATH];
    resolve_base_dir();
    lstrcpyW(ini, BASE_DIR);
    lstrcatW(ini, L"hidproxy.ini");
    cfg_passthrough = GetPrivateProfileIntW(L"proxy", L"Passthrough", 0, ini);
    cfg_post_cmd_delay = GetPrivateProfileIntW(L"proxy", L"PostEraseCmdDelayMs", 3000, ini);
    cfg_max_retries = GetPrivateProfileIntW(L"proxy", L"MaxTimeoutRetries", 6, ini);
    cfg_retry_delay = GetPrivateProfileIntW(L"proxy", L"RetryDelayMs", 200, ini);

    lstrcpyW(path, BASE_DIR);
    lstrcatW(path, L"hidproxy.log");
    g_log = CreateFileW(path, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);

    GetSystemDirectoryW(path, MAX_PATH);
    lstrcatW(path, L"\\hid.dll");
    g_real = LoadLibraryW(path);
    if (g_real) {
        r_GetHidGuid = (pGetHidGuid)GetProcAddress(g_real, "HidD_GetHidGuid");
        r_GetPreparsedData = (pGetPreparsed)GetProcAddress(g_real, "HidD_GetPreparsedData");
        r_FreePreparsedData = (pFreePreparsed)GetProcAddress(g_real, "HidD_FreePreparsedData");
        r_GetCaps = (pGetCaps)GetProcAddress(g_real, "HidP_GetCaps");
        r_GetFeature = (pIo)GetProcAddress(g_real, "HidD_GetFeature");
        r_SetFeature = (pIo)GetProcAddress(g_real, "HidD_SetFeature");
        r_GetInputReport = (pIo)GetProcAddress(g_real, "HidD_GetInputReport");
        r_SetOutputReport = (pIo)GetProcAddress(g_real, "HidD_SetOutputReport");
        r_GetAttributes = (pGetAttr)GetProcAddress(g_real, "HidD_GetAttributes");
    }
    char exe[MAX_PATH];
    GetModuleFileNameA(NULL, exe, MAX_PATH);
    logf_("=== hidproxy loaded into %s (pid %lu), real hid.dll %s; passthrough=%d postEraseDelay=%d retries=%d",
          exe, GetCurrentProcessId(), g_real ? "ok" : "MISSING", cfg_passthrough, cfg_post_cmd_delay, cfg_max_retries);
    return TRUE;
}

static void ensure_init(void) { InitOnceExecuteOnce(&g_once, init_once, NULL, NULL); }

static HANDLE open_bootloader(void) {
    GUID g;
    r_GetHidGuid(&g);
    HDEVINFO set = SetupDiGetClassDevsW(&g, NULL, NULL, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE);
    if (set == INVALID_HANDLE_VALUE) return INVALID_HANDLE_VALUE;
    HANDLE h = INVALID_HANDLE_VALUE;
    SP_DEVICE_INTERFACE_DATA ifd = { sizeof ifd };
    for (DWORD i = 0; SetupDiEnumDeviceInterfaces(set, NULL, &g, i, &ifd); i++) {
        BYTE buf[1024];
        SP_DEVICE_INTERFACE_DETAIL_DATA_W *det = (SP_DEVICE_INTERFACE_DETAIL_DATA_W *)buf;
        det->cbSize = sizeof(SP_DEVICE_INTERFACE_DETAIL_DATA_W);
        if (!SetupDiGetDeviceInterfaceDetailW(set, &ifd, det, sizeof buf, NULL, NULL)) continue;
        wchar_t low[512];
        lstrcpynW(low, det->DevicePath, 512);
        CharLowerW(low);
        if (!wcsstr(low, L"vid_0000&pid_2244")) continue;
        h = CreateFileW(det->DevicePath, GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, 0, NULL);
        char pa[512];
        WideCharToMultiByte(CP_ACP, 0, det->DevicePath, -1, pa, sizeof pa, NULL, NULL);
        logf_("open bootloader %s -> %s (err %lu)", pa, h == INVALID_HANDLE_VALUE ? "FAIL" : "ok", GetLastError());
        if (h != INVALID_HANDLE_VALUE) break;
    }
    SetupDiDestroyDeviceInfoList(set);
    return h;
}

static int is_boot_handle(HANDLE h) {
    for (int i = 0; i < MAX_TRACKED; i++)
        if (g_known[i] == h) return g_known_boot[i];
    HIDD_ATTRIBUTES a = { sizeof a };
    int boot = 0;
    if (r_GetAttributes && r_GetAttributes(h, &a)) {
        boot = (a.VendorID == 0x0000 && a.ProductID == 0x2244);
        logf_("tool handle %p = VID %04x PID %04x%s", h, a.VendorID, a.ProductID, boot ? " (bootloader)" : "");
    } else {
        logf_("tool handle %p: GetAttributes failed (err %lu)", h, GetLastError());
        return 0;
    }
    for (int i = 0; i < MAX_TRACKED; i++)
        if (!g_known[i]) { g_known[i] = h; g_known_boot[i] = boot; break; }
    return boot;
}

static int starts_with(const unsigned char *p, ULONG len, const char *s) {
    size_t n = strlen(s);
    return len >= n + 1 && memcmp(p + 1, s, n) == 0;
}

static BOOL is_disconnect_error(DWORD e) {
    return e == ERROR_DEVICE_NOT_CONNECTED || e == ERROR_INVALID_HANDLE || e == ERROR_DEVICE_REMOVED ||
           e == ERROR_FILE_NOT_FOUND || e == ERROR_NO_SUCH_DEVICE || e == ERROR_BAD_COMMAND;
}

static BOOLEAN do_io(const char *name, pIo real, int is_write, HANDLE h, PVOID buf, ULONG len) {
    ensure_init();
    if (!real) return FALSE;
    unsigned char *p = (unsigned char *)buf;
    char hx[160];

    if (cfg_passthrough || !is_boot_handle(h)) {
        double t = now_ms();
        if (is_write) hexdump(hx, sizeof hx, p, len, 40);
        BOOLEAN ok = real(h, buf, len);
        DWORD e = GetLastError();
        if (!is_write) hexdump(hx, sizeof hx, p, len, 40);
        logf_("%s(pass h=%p len=%lu) ok=%d err=%lu %.1fms %s", name, h, len, ok, e, now_ms() - t, hx);
        SetLastError(e);
        return ok;
    }

    EnterCriticalSection(&g_cs);
    BOOL new_session = is_write && starts_with(p, len, "cxxx");
    if (new_session && g_broken) {
        logf_("new session packet seen, clearing broken flag");
        g_broken = FALSE;
    }
    if (g_broken) {
        logf_("%s refused: session broken by re-enumeration", name);
        LeaveCriticalSection(&g_cs);
        SetLastError(ERROR_DEVICE_NOT_CONNECTED);
        return FALSE;
    }

    BOOLEAN ok = FALSE;
    DWORD e = 0;
    for (int attempt = 1; attempt <= cfg_max_retries; attempt++) {
        if (g_boot == INVALID_HANDLE_VALUE) {
            g_boot = open_bootloader();
            if (g_boot == INVALID_HANDLE_VALUE) {
                logf_("%s attempt %d: bootloader not present", name, attempt);
                Sleep(500);
                continue;
            }
        }
        if (is_write) hexdump(hx, sizeof hx, p, len, 40);
        double t = now_ms();
        ok = real(g_boot, buf, len);
        e = GetLastError();
        double dt = now_ms() - t;
        if (!is_write) hexdump(hx, sizeof hx, p, len, 40);
        logf_("%s len=%lu try=%d ok=%d err=%lu %.1fms %s", name, len, attempt, ok, e, dt, hx);
        if (ok) break;
        if (is_disconnect_error(e)) {
            logf_("!!! device handle died (err %lu): bootloader re-enumerated mid-session", e);
            CloseHandle(g_boot);
            g_boot = INVALID_HANDLE_VALUE;
            if (!new_session) {
                g_broken = TRUE;
                break;
            }
            continue;
        }
        Sleep(cfg_retry_delay);
    }

    if (ok && is_write && (starts_with(p, len, "codedata") || starts_with(p, len, "constdat")) && cfg_post_cmd_delay > 0) {
        logf_("erase command sent, holding bus idle for %d ms", cfg_post_cmd_delay);
        Sleep(cfg_post_cmd_delay);
    }
    LeaveCriticalSection(&g_cs);
    SetLastError(e);
    return ok;
}

__declspec(dllexport) void WINAPI HidD_GetHidGuid(GUID *g) { ensure_init(); r_GetHidGuid(g); }
__declspec(dllexport) BOOLEAN WINAPI HidD_GetPreparsedData(HANDLE h, PHIDP_PREPARSED_DATA *pp) { ensure_init(); return r_GetPreparsedData(h, pp); }
__declspec(dllexport) BOOLEAN WINAPI HidD_FreePreparsedData(PHIDP_PREPARSED_DATA pp) { ensure_init(); return r_FreePreparsedData(pp); }
__declspec(dllexport) NTSTATUS WINAPI HidP_GetCaps(PHIDP_PREPARSED_DATA pp, void *caps) { ensure_init(); return r_GetCaps(pp, caps); }
__declspec(dllexport) BOOLEAN WINAPI HidD_GetAttributes(HANDLE h, HIDD_ATTRIBUTES *a) { ensure_init(); return r_GetAttributes(h, a); }
__declspec(dllexport) BOOLEAN WINAPI HidD_GetFeature(HANDLE h, PVOID b, ULONG n) { return do_io("GetFeature", (ensure_init(), r_GetFeature), 0, h, b, n); }
__declspec(dllexport) BOOLEAN WINAPI HidD_SetFeature(HANDLE h, PVOID b, ULONG n) { return do_io("SetFeature", (ensure_init(), r_SetFeature), 1, h, b, n); }
__declspec(dllexport) BOOLEAN WINAPI HidD_GetInputReport(HANDLE h, PVOID b, ULONG n) { return do_io("GetInputReport", (ensure_init(), r_GetInputReport), 0, h, b, n); }
__declspec(dllexport) BOOLEAN WINAPI HidD_SetOutputReport(HANDLE h, PVOID b, ULONG n) { return do_io("SetOutputReport", (ensure_init(), r_SetOutputReport), 1, h, b, n); }
