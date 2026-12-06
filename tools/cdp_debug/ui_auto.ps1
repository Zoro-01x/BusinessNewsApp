# UI automation helper for driving Brave safely (focus-check before every key send)
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32U {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, int dx, int dy, uint dwData, IntPtr dwExtraInfo);
  [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, IntPtr dwExtraInfo);
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
}
"@
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing

function Get-Brave {
  Get-Process brave -ErrorAction SilentlyContinue |
    Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
}

function Focus-Brave {
  $p = Get-Brave
  if (-not $p) { throw "no brave window found" }
  $h = $p.MainWindowHandle
  if ([Win32U]::IsIconic($h)) { [void][Win32U]::ShowWindow($h, 9) }
  [void][Win32U]::ShowWindow($h, 5)
  [void][Win32U]::SetForegroundWindow($h)
  Start-Sleep -Milliseconds 500
  $fg = [Win32U]::GetForegroundWindow()
  if ($fg -ne $h) {
    # ALT-key trick: sending ALT to foreground process unlocks SetForegroundWindow
    [Win32U]::keybd_event(0x12, 0, 0, [IntPtr]::Zero)
    [Win32U]::keybd_event(0x12, 0, 2, [IntPtr]::Zero)
    Start-Sleep -Milliseconds 200
    [void][Win32U]::SetForegroundWindow($h)
    Start-Sleep -Milliseconds 500
    $fg = [Win32U]::GetForegroundWindow()
  }
  if ($fg -ne $h) { throw "foreground mismatch: got $fg want $h" }
  return $h
}

function Get-BraveRect([IntPtr]$h) {
  $r = New-Object Win32U+RECT
  [void][Win32U]::GetWindowRect($h, [ref]$r)
  return $r
}

function Capture-Brave([string]$out) {
  $h = Focus-Brave
  $r = Get-BraveRect $h
  $w = $r.Right - $r.Left
  $ht = $r.Bottom - $r.Top
  if ($w -le 0 -or $ht -le 0) { throw "bad rect ${w}x${ht}" }
  $bmp = New-Object System.Drawing.Bitmap $w, $ht
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen($r.Left, $r.Top, 0, 0, (New-Object System.Drawing.Size($w, $ht)))
  $bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
  [System.Windows.Forms.Clipboard]::SetImage($bmp)
  $g.Dispose(); $bmp.Dispose()
  Write-Output "saved $out ${w}x${ht} (also on clipboard)"
}

function Send-KeysChecked([string]$keys) {
  [void](Focus-Brave)
  [System.Windows.Forms.SendKeys]::SendWait($keys)
  Start-Sleep -Milliseconds 400
}

function Click-At([int]$x, [int]$y) {
  [void](Focus-Brave)
  [void][Win32U]::SetCursorPos($x, $y)
  Start-Sleep -Milliseconds 200
  [Win32U]::mouse_event(2, 0, 0, 0, [IntPtr]::Zero)
  Start-Sleep -Milliseconds 80
  [Win32U]::mouse_event(4, 0, 0, 0, [IntPtr]::Zero)
  Start-Sleep -Milliseconds 300
}

function Click-BraveBottom([int]$offsetFromBottom) {
  $h = Focus-Brave
  $r = Get-BraveRect $h
  $x = [int](($r.Left + $r.Right) / 2)
  $y = $r.Bottom - $offsetFromBottom
  Click-At $x $y
}
