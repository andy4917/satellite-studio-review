// 우리가 띄운 앱의 실제 창에만 신호를 보내고 그 자리를 읽는다. 화면 지표를 흉내 내지 않는다.
import { execFileSync } from 'node:child_process'
import { join } from 'node:path'
import { shots } from './app.mjs'

/** 창에 크기와 상태를 정하고, 바뀐 창의 자리와 제목, 그 창이 있는 화면의 크기를 돌려준다. */
export const real = (pid, act = '') => JSON.parse(execFileSync('powershell', ['-NoProfile', '-Command', `[Console]::OutputEncoding = [Text.Encoding]::UTF8; $ErrorActionPreference = 'Stop'; Add-Type -ReferencedAssemblies System.Drawing @'
using System; using System.Drawing; using System.Runtime.InteropServices;
public static class Win {
  [StructLayout(LayoutKind.Sequential)] public struct Box { public int L, T, R, B; }
  [StructLayout(LayoutKind.Sequential)] public struct Screen { public int Size; public Box Whole, Work; public uint Flags; }
  [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr c);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr a, int x, int y, int w, int t, uint f);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int n);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
  [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h, out Box b);
  [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr h, uint f);
  [DllImport("user32.dll")] static extern bool GetMonitorInfo(IntPtr m, ref Screen s);
  [DllImport("user32.dll")] public static extern int GetDpiForWindow(IntPtr h);
  [DllImport("user32.dll")] static extern bool PrintWindow(IntPtr h, IntPtr d, uint f);
  public static void Aware() { SetThreadDpiAwarenessContext((IntPtr)(-4)); }
  public static Box At(IntPtr h) { Box b; GetWindowRect(h, out b); return b; }
  public static Box On(IntPtr h) { var s = new Screen(); s.Size = Marshal.SizeOf(typeof(Screen)); GetMonitorInfo(MonitorFromWindow(h, 2), ref s); return s.Whole; }
  public static void Picture(IntPtr h, string path) { var b = At(h); using (var map = new Bitmap(b.R - b.L, b.B - b.T)) { using (var g = Graphics.FromImage(map)) { var d = g.GetHdc(); PrintWindow(h, d, 2); g.ReleaseHdc(d); } map.Save(path); } }
}
'@
$p = Get-Process -Id ${pid}; $h = $p.MainWindowHandle; [Win]::Aware(); $k = [Win]::GetDpiForWindow($h) / 96
${act}
Start-Sleep -Milliseconds 700; $b = [Win]::At($h); $s = [Win]::On($h); $p.Refresh()
@{ x = $b.L; y = $b.T; w = ($b.R - $b.L) / $k; h = ($b.B - $b.T) / $k; k = $k; title = $p.MainWindowTitle; minimized = [Win]::IsIconic($h); max = [Win]::IsZoomed($h); whole = ($b.L -eq $s.L -and $b.T -eq $s.T -and $b.R -eq $s.R -and $b.B -eq $s.B) } | ConvertTo-Json -Compress`], { encoding: 'utf8', windowsHide: true }))
export const size = (w, h) => `[void][Win]::SetWindowPos($h, [IntPtr]::Zero, 0, 0, [int](${w} * $k), [int](${h} * $k), 0x16)`
export const MAXIMIZE = '[void][Win]::ShowWindow($h, 3)', RESTORE = '[void][Win]::ShowWindow($h, 9)', MINIMIZE = '[void][Win]::ShowWindow($h, 6)'
export const picture = (name) => `[Win]::Picture($h, '${join(shots, `${name}.png`).replaceAll("'", "''")}')`
