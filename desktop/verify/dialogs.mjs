// Windows의 실제 열기, 저장, 폴더 창을 다룬다. 우리가 띄운 앱의 창만 찾아 창 메시지로 이름을 적고 단추를 누른다.
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'

const script = String.raw`
$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type @'
using System; using System.Collections.Generic; using System.Runtime.InteropServices; using System.Text;
public static class Win {
  public delegate bool Each(IntPtr h, IntPtr p);
  [DllImport("user32.dll")] static extern bool EnumWindows(Each e, IntPtr p);
  [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h, Each e, IntPtr p);
  [DllImport("user32.dll")] static extern int GetWindowThreadProcessId(IntPtr h, out int id);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr h, StringBuilder t, int n);
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr h, StringBuilder t, int n);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr h, int id);
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern int GetDlgCtrlID(IntPtr h);
  [DllImport("user32.dll", CharSet = CharSet.Unicode, EntryPoint = "SendMessageW")] static extern IntPtr Read(IntPtr h, int m, IntPtr w, StringBuilder t);
  [DllImport("user32.dll")] static extern IntPtr SendMessageW(IntPtr h, int m, IntPtr w, IntPtr l);
  // 글자를 바꾸기만 하면 저장 창은 제안한 이름을 그대로 쓴다. 모두 고른 뒤 한 글자씩 눌러 적는다.
  public static void Type(IntPtr h, string text) { SendMessageW(h, 0x00B1, IntPtr.Zero, (IntPtr)(-1)); foreach (char c in text) SendMessageW(h, 0x0102, (IntPtr)c, (IntPtr)1); }
  public static string Written(IntPtr h) { var t = new StringBuilder(2000); Read(h, 0x000D, (IntPtr)2000, t); return t.ToString(); }
  [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern IntPtr SendMessage(IntPtr h, int m, IntPtr w, string l);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, int m, IntPtr w, IntPtr l);
  public static string Class(IntPtr h) { var t = new StringBuilder(99); GetClassName(h, t, 99); return t.ToString(); }
  public static string Text(IntPtr h) { var t = new StringBuilder(999); GetWindowText(h, t, 999); return t.ToString(); }
  public static List<IntPtr> Dialogs(int pid) { var all = new List<IntPtr>(); EnumWindows((h, p) => { int id; GetWindowThreadProcessId(h, out id); if (id == pid && IsWindowVisible(h) && Class(h) == "#32770") all.Add(h); return true; }, IntPtr.Zero); return all; }
  public static List<IntPtr> Edits(IntPtr d) { var all = new List<IntPtr>(); EnumChildWindows(d, (h, p) => { if (IsWindowVisible(h) && Class(h) == "Edit") all.Add(h); return true; }, IntPtr.Zero); return all; }
}
'@
$target = [int]$env:SATSONAR_DIALOG_PID; $name = $env:SATSONAR_DIALOG_NAME
for ($i = 0; $i -lt 100; $i++) { $list = [Win]::Dialogs($target); if ($list.Count) { break }; Start-Sleep -Milliseconds 100 }
if (!$list.Count) { throw '열린 창이 없습니다.' }
$dialog = $list[0]; $title = [Win]::Text($dialog)
if ($name) {
  # 이름 칸은 창의 종류마다 번호가 정해져 있다. 1148은 열기, 1001은 저장, 1152는 폴더다. 검색 칸과 주소 칸은 쓰지 않는다.
  for ($i = 0; $i -lt 60; $i++) { $edits = @([Win]::Edits($dialog) | Where-Object { @(1001, 1148, 1152) -contains [Win]::GetDlgCtrlID($_) -or @(1001, 1148, 1152) -contains [Win]::GetDlgCtrlID([Win]::GetParent([Win]::GetParent($_))) }); if ($edits.Count -eq 1) { break }; Start-Sleep -Milliseconds 100 }
  Start-Sleep -Milliseconds 300
  $done = $false
  if ($edits.Count -eq 1) { [Win]::Type($edits[0], $name); Start-Sleep -Milliseconds 200; $done = [Win]::Written($edits[0]) -ceq $name }
  # 이름이 그대로 적히지 않았는데 확인을 누르면 엉뚱한 폴더에 저장된다. 그때는 취소하고 실패로 끝낸다.
  if (!$done) { $all = [Win]::Edits($dialog) | ForEach-Object { "$([Win]::GetDlgCtrlID($_))=$([Win]::Written($_))" }; [void][Win]::PostMessage([Win]::GetDlgItem($dialog, 2), 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero); throw "이름을 적지 못해 취소했습니다. $($all -join ' / ')" }
  Start-Sleep -Milliseconds 200
  [void][Win]::PostMessage([Win]::GetDlgItem($dialog, 1), 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero)
} else { Start-Sleep -Milliseconds 300; [void][Win]::PostMessage([Win]::GetDlgItem($dialog, 2), 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero) }
for ($i = 0; $i -lt 100 -and [Win]::IsWindow($dialog); $i++) { Start-Sleep -Milliseconds 100 }
if ([Win]::IsWindow($dialog)) { throw '창이 닫히지 않았습니다.' }
Write-Output $title
`
const press = String.raw`
$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.Encoding]::UTF8; Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -Name W -Namespace S -MemberDefinition '[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);'
$A = [Windows.Automation.AutomationElement]; $T = [Windows.Automation.TreeScope]; $is = { param($what, $value) New-Object Windows.Automation.PropertyCondition($what, $value) }
$own = & $is $A::ProcessIdProperty ([int]$env:SATSONAR_DIALOG_PID); $kind = & $is $A::ClassNameProperty '#32770'; $which = New-Object Windows.Automation.AndCondition($own, $kind)
for ($i = 0; $i -lt [int]$env:SATSONAR_DIALOG_WAIT * 10; $i++) { $box = $A::RootElement.FindFirst($T::Descendants, $which); if ($box) { break }; Start-Sleep -Milliseconds 100 }
if (!$box) { Write-Output '[]'; exit }
Start-Sleep -Milliseconds 400; $all = @($box.FindAll($T::Descendants, [Windows.Automation.Condition]::TrueCondition)); $says = @($all | ForEach-Object { $_.Current.Name } | Where-Object { $_ })
$name = $env:SATSONAR_DIALOG_NAME
# 단추를 누르는 신호(TDM_CLICK_BUTTON)를 그 물음 창에만 보낸다. 번호는 단추의 이름으로 찾는다.
if ($name) { $button = $all | Where-Object { $_.Current.Name -ceq $name -and $_.Current.AutomationId -match '^CommandButton_\d+$' } | Select-Object -First 1; if (!$button) { throw "단추가 없습니다. $($says -join ' / ')" }; [void][S.W]::PostMessage([IntPtr]$box.Current.NativeWindowHandle, 0x0466, [IntPtr][int]($button.Current.AutomationId -replace '\D'), [IntPtr]::Zero) }
ConvertTo-Json -Compress -InputObject $says
`
const run = async (script, env) => (await promisify(execFile)('powershell', ['-NoProfile', '-EncodedCommand', Buffer.from(script, 'utf16le').toString('base64')], { env: { ...process.env, ...env }, encoding: 'utf8' })).stdout.trim()
/** 앱이 스스로 띄운 물음에 적힌 글을 돌려주고, 이름을 주면 그 단추를 누른다. 정한 시간 안에 뜨지 않으면 빈 목록이다. */
export const asked = async (pid, name = '', seconds = 10) => JSON.parse(await run(press, { SATSONAR_DIALOG_PID: String(pid), SATSONAR_DIALOG_NAME: name, SATSONAR_DIALOG_WAIT: String(seconds) }))
/** 앱이 연 Windows 창에 답한다. 이름을 주지 않으면 취소를 누른다. 창의 제목을 돌려준다. */
export const answer = (pid, name = null) => run(script, { SATSONAR_DIALOG_PID: String(pid), SATSONAR_DIALOG_NAME: name ?? '' })
