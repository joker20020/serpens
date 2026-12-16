/* A short-lived Unicode launcher. Only the bundled interpreter owns the GUI. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <strsafe.h>
#include "target.h"

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR args, int show) {
    static WCHAR directory[32768], interpreter[32768], command[32768];
    STARTUPINFOW startup = {sizeof(STARTUPINFOW)};
    PROCESS_INFORMATION process;
    DWORD n = GetModuleFileNameW(NULL, directory, ARRAYSIZE(directory));
    if (!n || n >= ARRAYSIZE(directory)) goto failed;
    WCHAR *last = wcsrchr(directory, L'\\');
    if (!last) goto failed;
    *last = 0;
    if (FAILED(StringCchCatW(directory, ARRAYSIZE(directory), L"\\" TARGET)) ||
        FAILED(StringCchPrintfW(interpreter, ARRAYSIZE(interpreter), L"%s\\runtime\\pythonw.exe", directory)) ||
        FAILED(StringCchPrintfW(command, ARRAYSIZE(command),
                                L"\"%s\" -I -B \"%s\\launch.py\" %s", interpreter, directory, args)))
        goto failed;
    if (!CreateProcessW(interpreter, command, NULL, NULL, FALSE, 0, NULL, directory, &startup, &process))
        goto failed;
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    return 0;
failed:
    MessageBoxW(NULL, L"Unable to start the installed application.", L"Serpens", MB_OK | MB_ICONERROR);
    return 1;
}
