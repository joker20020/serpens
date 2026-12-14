/* Native entry point for LaunchServices. All application logic runs in bundled CPython. */
#include <Python.h>
#include <mach-o/dyld.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>

static int relative(char *result, const char *base, const char *leaf) {
    int count = snprintf(result, PATH_MAX, "%s/../Resources/serpens/%s", base, leaf);
    return count < 0 || count >= PATH_MAX;
}

int main(int argc, char **argv) {
    char raw[PATH_MAX], real[PATH_MAX], home[PATH_MAX], script[PATH_MAX], python[PATH_MAX];
    uint32_t len = sizeof(raw);
    if (_NSGetExecutablePath(raw, &len) || !realpath(raw, real)) return 1;
    char *slash = strrchr(real, '/');
    if (!slash) return 1;
    *slash = 0;
    if (relative(home, real, "runtime") || relative(script, real, "launch.py") ||
        relative(python, real, "runtime/bin/python3")) return 1;
    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.write_bytecode = 0;
    config.parse_argv = 0;
    argv[0] = script;
    PyStatus status;
#define CHECK(expr) do { status = (expr); if (PyStatus_Exception(status)) goto failed; } while (0)
    CHECK(PyConfig_SetBytesString(&config, &config.home, home));
    CHECK(PyConfig_SetBytesString(&config, &config.executable, python));
    CHECK(PyConfig_SetBytesString(&config, &config.run_filename, script));
    CHECK(PyConfig_SetBytesArgv(&config, argc, argv));
    CHECK(Py_InitializeFromConfig(&config));
    PyConfig_Clear(&config);
    return Py_RunMain();
failed:
    PyConfig_Clear(&config);
    Py_ExitStatusException(status);
}
