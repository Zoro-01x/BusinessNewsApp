# Restore and foreground the Brave browser window (simple version)
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32B {
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
}
"@

$procs = Get-Process brave -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 }
if (-not $procs) {
    Write-Output "NO BRAVE WINDOW FOUND"
} else {
    foreach ($p in $procs) {
        $h = $p.MainWindowHandle
        $iconic = [Win32B]::IsIconic($h)
        $visible = [Win32B]::IsWindowVisible($h)
        Write-Output "HWND=$h visible=$visible minimized=$iconic title=$($p.MainWindowTitle)"
        if ($iconic) { [void][Win32B]::ShowWindow($h, 9) }   # SW_RESTORE
        [void][Win32B]::ShowWindow($h, 5)                     # SW_SHOW
        $ok = [Win32B]::SetForegroundWindow($h)
        Write-Output "SetForegroundWindow returned: $ok"
    }
}
