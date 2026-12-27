/* CoreScribe.exe - the small program a user double-clicks (compiled by build_exe.py).
   It only starts CoreScribe_files\CoreScribe_main.exe, so the program's many files can stay
   in their own folder. Any arguments are passed on. */
#include <windows.h>
#include <wchar.h>

#define FILES L"CoreScribe_files"
#define MAIN_EXE L"CoreScribe_main.exe"
#define LONG_PATH 32768

static wchar_t dir[LONG_PATH], exe[LONG_PATH], cmd[LONG_PATH + 40];

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show)
{
    STARTUPINFOW si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    wchar_t msg[600], *slash;

    GetModuleFileNameW(NULL, dir, LONG_PATH - 100);
    slash = wcsrchr(dir, L'\\');
    if (slash) *slash = 0;
    wcscat(dir, L"\\" FILES);
    wcscpy(exe, dir);
    wcscat(exe, L"\\" MAIN_EXE);

    if (GetFileAttributesW(exe) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(NULL,
            L"The folder \"" FILES L"\" was not found next to CoreScribe.exe.\n\n"
            L"If you opened CoreScribe from inside the .zip file: close it, right-click the .zip, "
            L"choose \"Extract All...\", then start CoreScribe.exe in the extracted folder.\n\n"
            L"If you moved CoreScribe.exe: put it back beside that folder. For the desktop, "
            L"make a shortcut instead (right-click CoreScribe.exe > Send to > Desktop).",
            L"CoreScribe", MB_ICONWARNING);
        return 1;
    }
    if (wcslen(exe) + wcslen(args) + 4 > LONG_PATH) return 1;
    wcscpy(cmd, L"\"");
    wcscat(cmd, exe);
    wcscat(cmd, L"\" ");
    wcscat(cmd, args);
    if (!CreateProcessW(exe, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        wsprintfW(msg, L"Windows could not start " MAIN_EXE L" (error %lu).\n\n"
                       L"Antivirus software may have blocked it.", GetLastError());
        MessageBoxW(NULL, msg, L"CoreScribe", MB_ICONERROR);
        return 1;
    }
    AllowSetForegroundWindow(pi.dwProcessId);     /* let its window open in front */
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
