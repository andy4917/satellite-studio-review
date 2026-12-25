using System.Diagnostics;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace SatSonar.Desktop;

internal sealed partial class MainForm : Form
{
    private const string Origin = "https://satsonar.app/";
    private const string Ground = "https://tiles.maps.eox.at/";
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);

    private readonly AppFiles _files;
    private readonly int _tag;
    private readonly WebView2 _view = new() { Dock = DockStyle.Fill };
    private readonly JsonObject _window;
    private readonly string? _theme;
    private string? _exports;
    private bool _ground;
    private string? _pendingOpen;
    private EngineProcess? _engine;
    private int _epoch;
    private bool _pageReady, _exiting, _full;
    private TaskCompletionSource? _heard;
    private FormWindowState _before;
    private Rectangle _placed;

    [LibraryImport("dwmapi.dll")]
    private static partial int DwmSetWindowAttribute(nint window, int attribute, ref int value, int size);

    private const int SwRestore = 9, WpfRestoreToMaximized = 2, WmDisplayChange = 0x7E;

    [StructLayout(LayoutKind.Sequential)]
    private struct WindowPlacement { public int Length, Flags, Show, MinX, MinY, MaxX, MaxY, Left, Top, Right, Bottom; }

    [LibraryImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool ShowWindow(nint window, int command);

    [LibraryImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool GetWindowPlacement(nint window, ref WindowPlacement placement);

    // A minimised window still knows whether it comes back maximised. WindowState does not say.
    private bool Maximised()
    {
        if (WindowState != FormWindowState.Minimized) return WindowState == FormWindowState.Maximized;
        var placement = new WindowPlacement { Length = Marshal.SizeOf<WindowPlacement>() };
        return GetWindowPlacement(Handle, ref placement) && (placement.Flags & WpfRestoreToMaximized) != 0;
    }

    public MainForm(string data, string? open, int tag)
    {
        (_files, _pendingOpen, _tag) = (new AppFiles(data), open, tag);
        Text = "SatSonar";
        Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!);
        AutoScaleMode = AutoScaleMode.Dpi;
        Controls.Add(_view);

        double scale = DeviceDpi / 96.0;
        MinimumSize = new Size((int)(760 * scale), (int)(560 * scale));
        var settings = _files.LoadSettings();
        _theme = settings["theme"] is JsonValue theme && theme.TryGetValue(out string? chosen) && chosen is "light" or "dark" ? chosen : null;
        // The page repeats these once it runs. Until then the title bar must not flash in the other theme.
        bool dark = _theme is null ? Dark() : _theme == "dark";
        HandleCreated += (_, _) => Decorate(dark, dark ? "#0a0a0a" : "#fafafa", dark ? "#f5f5f5" : "#0a0a0a");
        _window = settings["window"] as JsonObject ?? [];
        _exports = settings["exports"]?.GetValue<string>();
        _ground = Grounded(settings);
        Place(scale);
        Load += async (_, _) => await InitialiseAsync();
    }

    private static bool Dark() =>
        Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            "AppsUseLightTheme", 1) is 0;

    private void Place(double scale)
    {
        int Read(string name) => _window[name]?.GetValue<int>() ?? 0;
        var saved = new Rectangle(Read("x"), Read("y"), Read("width"), Read("height"));
        if (saved.Width >= MinimumSize.Width && saved.Height >= MinimumSize.Height &&
            Screen.AllScreens.Any(s => Rectangle.Intersect(s.WorkingArea, saved) is { Width: > 200, Height: > 100 }))
        {
            StartPosition = FormStartPosition.Manual;
            Bounds = saved;
        }
        else
        {
            StartPosition = FormStartPosition.CenterScreen;
            var area = Screen.PrimaryScreen!.WorkingArea;
            Size = new Size(Math.Min((int)(1440 * scale), area.Width * 94 / 100), Math.Min((int)(900 * scale), area.Height * 94 / 100));
        }
        if (_window["maximized"]?.GetValue<bool>() == true) WindowState = FormWindowState.Maximized;
    }

    private async Task InitialiseAsync()
    {
        try
        {
            var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(_files.Data, "webview"),
                new CoreWebView2EnvironmentOptions { AreBrowserExtensionsEnabled = false });
            await _view.EnsureCoreWebView2Async(environment);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            MessageBox.Show(this, "화면을 표시하려면 Microsoft Edge WebView2 런타임이 필요합니다.\nWindows 11에는 기본으로 들어 있습니다. 런타임을 설치하거나 복구한 뒤 다시 실행하세요.",
                "SatSonar", MessageBoxButtons.OK, MessageBoxIcon.Error);
            _exiting = true;
            Close();
            return;
        }
        var core = _view.CoreWebView2;
        core.Settings.AreDefaultContextMenusEnabled = false;
        core.Settings.AreBrowserAcceleratorKeysEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsGeneralAutofillEnabled = false;
        core.Settings.IsPasswordAutosaveEnabled = false;
        core.Settings.IsSwipeNavigationEnabled = false;
        core.Settings.AreDevToolsEnabled = Environment.GetEnvironmentVariable("SATSONAR_DEVTOOLS") == "1";
        core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
        core.WebResourceRequested += Serve;
        core.NavigationStarting += (_, e) => e.Cancel = !e.Uri.StartsWith(Origin, StringComparison.Ordinal);
        core.NewWindowRequested += (_, e) => e.Handled = true;
        core.PermissionRequested += (_, e) =>
            e.State = e.PermissionKind == CoreWebView2PermissionKind.ClipboardRead ? CoreWebView2PermissionState.Deny : e.State;
        core.WebMessageReceived += Receive;
        bool reduced = false;
        void UpdateMemory(object? sender, EventArgs args)
        {
            bool minimize = WindowState == FormWindowState.Minimized;
            if (minimize == reduced || _exiting || _view.IsDisposed) return;
            try
            {
                core.MemoryUsageTargetLevel = minimize
                    ? CoreWebView2MemoryUsageTargetLevel.Low : CoreWebView2MemoryUsageTargetLevel.Normal;
                reduced = minimize;
            }
            catch (NotImplementedException)
            {
                Resize -= UpdateMemory;
                Activated -= UpdateMemory;
            }
            catch (COMException error)
            {
                Trace.TraceWarning("webview_memory_target_failed 0x{0:X8}", error.HResult);
            }
        }
        Resize += UpdateMemory;
        Activated += UpdateMemory;
        UpdateMemory(this, EventArgs.Empty);
        core.ProcessFailed += (_, e) =>
        {
            if (e.ProcessFailedKind is CoreWebView2ProcessFailedKind.RenderProcessExited) core.Reload();
        };
        core.Navigate(Origin + "index.html" + (_theme is null ? "" : "#" + _theme));
    }

    /// <summary>The background map is the only thing the page may fetch, and only after the user turned it on.</summary>
    private static bool Grounded(JsonNode settings) => settings["ground"] is JsonValue on && on.TryGetValue(out bool allowed) && allowed;

    private void Serve(object? sender, CoreWebView2WebResourceRequestedEventArgs e)
    {
        if (_ground && e.Request.Method == "GET" && e.Request.Uri.StartsWith(Ground, StringComparison.Ordinal)) return;
        var environment = _view.CoreWebView2.Environment;
        var uri = new Uri(e.Request.Uri);
        var stream = uri.GetLeftPart(UriPartial.Authority) + "/" == Origin
            ? Assembly.GetExecutingAssembly().GetManifestResourceStream("ui" + uri.AbsolutePath) : null;
        if (stream is null)
        {
            e.Response = environment.CreateWebResourceResponse(null, 404, "Not Found", "");
            return;
        }
        string type = Path.GetExtension(uri.AbsolutePath) switch
        {
            ".html" => "text/html; charset=utf-8",
            ".js" => "text/javascript; charset=utf-8",
            ".css" => "text/css; charset=utf-8",
            ".woff2" => "font/woff2",
            ".svg" => "image/svg+xml",
            _ => "application/octet-stream"
        };
        e.Response = environment.CreateWebResourceResponse(stream, 200, "OK",
            $"Content-Type: {type}\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff");
    }

    private void Post(string message)
    {
        if (IsDisposed || !IsHandleCreated) return;
        BeginInvoke(() =>
        {
            if (_view.CoreWebView2 is { } core && _pageReady) core.PostWebMessageAsString(message);
        });
    }

    private void Emit(string name, object payload) =>
        Post("J" + JsonSerializer.Serialize(new { @event = name, data = payload }, Json));

    private async void Receive(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        string text;
        try { text = e.TryGetWebMessageAsString(); }
        catch (ArgumentException) { return; }
        if (text.StartsWith('L'))
        {
            // "L{epoch}\t{line}". A request meant for a previous engine is dropped here.
            int split = text.IndexOf('\t');
            if (split > 0 && int.TryParse(text.AsSpan(1, split - 1), out int epoch) && epoch == _epoch) _engine?.Send(text[(split + 1)..]);
            return;
        }
        if (text == "drop")
        {
            var paths = e.AdditionalObjects.OfType<CoreWebView2File>().Select(f => f.Path).Where(p => p.Length > 0).ToArray();
            if (paths.Length > 0) Emit("drop", new { paths });
            return;
        }
        int id = 0;
        try
        {
            var call = JsonNode.Parse(text)!.AsObject();
            id = call["id"]!.GetValue<int>();
            var result = await Invoke(call["name"]!.GetValue<string>(), call["args"] as JsonObject ?? []);
            Post("J" + JsonSerializer.Serialize(new { id, ok = true, result }, Json));
        }
        catch (Exception ex)
        {
            string code = ex switch
            {
                FileNotFoundException or DirectoryNotFoundException => "not_found",
                UnauthorizedAccessException => "permission_denied",
                InvalidDataException => "copy_mismatch",
                IOException => "io_error",
                _ => "host_error"
            };
            Post("J" + JsonSerializer.Serialize(new { id, ok = false, error = new { code, message = ex.Message } }, Json));
        }
    }

    private async Task<object?> Invoke(string name, JsonObject args)
    {
        string Text(string key) => args[key]?.GetValue<string>() ?? "";
        switch (name)
        {
            case "app.ready":
                _pageReady = true;
                var open = _pendingOpen;
                _pendingOpen = null;
                return new
                {
                    version = Application.ProductVersion.Split('+')[0],
                    data = _files.Data,
                    defaultWorkspace = _files.DefaultWorkspace,
                    engine = AppFiles.Engine(),
                    examples = AppFiles.HasExamples(),
                    contract = await Task.Run(AppFiles.ContractDigest),
                    webview = _view.CoreWebView2.Environment.BrowserVersionString,
                    settings = _files.LoadSettings(),
                    full = _full,
                    open
                };
            case "settings.save":
                var saved = (JsonObject)args.DeepClone();
                saved["window"] = _window.DeepClone();
                saved["exports"] = _exports;
                _ground = Grounded(saved);
                _files.SaveSettings(saved);
                return null;
            case "engine.start":
                await StopEngine(TimeSpan.FromSeconds(10));
                return StartEngine(args);
            case "engine.stop":
                await StopEngine(TimeSpan.FromSeconds(10));
                return null;
            case "dialog.open": return OpenDialog(args);
            case "file.save": return await SaveCopy(Text("source"), Text("suggested"), Text("sha256"));
            case "file.reveal":
                string target = Path.GetFullPath(Text("path"));
                if (!File.Exists(target) && !Directory.Exists(target)) throw new FileNotFoundException(target);
                using (Process.Start(new ProcessStartInfo("explorer.exe", $"/select,\"{target}\"") { UseShellExecute = false })) { }
                return null;
            case "examples.prepare": return await Task.Run(_files.PrepareExamples);
            case "window.style":
                Decorate(args["dark"]!.GetValue<bool>(), Text("caption"), Text("ink"));
                return null;
            case "window.full":
                Fill(args["on"]!.GetValue<bool>());
                return null;
            case "window.title":
                this.Text = Text("title");
                return null;
            case "app.closing":
                _heard?.TrySetResult();
                return null;
            case "app.exit":
                BeginInvoke(ExitAsync);
                return null;
            default: throw new NotSupportedException($"Unknown host call: {name}");
        }
    }

    private object StartEngine(JsonObject args)
    {
        string? path = AppFiles.Engine();
        if (path is null) return new { state = "missing", epoch = _epoch };
        string workspace = args["workspace"]?.GetValue<string>() is { Length: > 0 } chosen ? chosen : _files.DefaultWorkspace;
        int epoch = ++_epoch;
        try
        {
            var engine = EngineProcess.Start(new(path, workspace, args["offline"]?.GetValue<bool>() ?? true,
                args["python"]?.GetValue<string>(), args["timeoutSeconds"]?.GetValue<int>()));
            engine.Line += Post;
            engine.Exited += (code, detail) => Emit("engine.exit", new { epoch, code, detail });
            _engine = engine;
            engine.Begin($"L{epoch}\t");
            return new { state = "started", epoch, workspace, pid = engine.Id };
        }
        catch (Exception ex) when (ex is System.ComponentModel.Win32Exception or InvalidOperationException or IOException)
        {
            return new { state = "blocked", epoch, detail = ex.Message };
        }
    }

    private async Task StopEngine(TimeSpan patience)
    {
        if (_engine is not { } engine) return;
        _engine = null;
        _epoch++;
        await engine.StopAsync(patience);
        await engine.DisposeAsync();
    }

    private string[]? OpenDialog(JsonObject args)
    {
        string title = args["title"]?.GetValue<string>() ?? "";
        if (args["folder"]?.GetValue<bool>() == true)
        {
            using var folder = new FolderBrowserDialog { Description = title, UseDescriptionForTitle = true };
            return folder.ShowDialog(this) == DialogResult.OK ? [folder.SelectedPath] : null;
        }
        using var dialog = new OpenFileDialog
        {
            Title = title,
            Multiselect = args["multiple"]?.GetValue<bool>() == true,
            Filter = args["filter"]?.GetValue<string>() ?? "모든 파일|*.*",
            CheckFileExists = true
        };
        return dialog.ShowDialog(this) == DialogResult.OK ? dialog.FileNames : null;
    }

    private async Task<string?> SaveCopy(string source, string suggested, string sha256)
    {
        string kind = Path.GetExtension(suggested);
        using var dialog = new SaveFileDialog
        {
            FileName = suggested,
            Filter = $"{kind.TrimStart('.').ToUpperInvariant()} 파일|*{kind}|모든 파일|*.*",
            DefaultExt = kind.TrimStart('.'),
            OverwritePrompt = true,
            // Left alone, Windows suggests the folder last used to open a file, which is where the source data lives.
            InitialDirectory = Directory.Exists(_exports) ? _exports : Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments)
        };
        if (dialog.ShowDialog(this) != DialogResult.OK) return null;
        string target = dialog.FileName;
        _exports = Path.GetDirectoryName(target);
        await Task.Run(() => AppFiles.SaveCopy(source, target, sha256));
        return target;
    }

    private void Fill(bool on)
    {
        if (on == _full) return;
        SuspendLayout();
        try
        {
            if (on)
            {
                (_before, _placed) = (WindowState, WindowState == FormWindowState.Normal ? Bounds : RestoreBounds);
                _full = true;
                FormBorderStyle = FormBorderStyle.None;
                WindowState = FormWindowState.Normal;
                Cover();
                return;
            }
            _full = false;
            FormBorderStyle = FormBorderStyle.Sizable;
            Bounds = _placed;
            WindowState = _before;
        }
        finally { ResumeLayout(); }
    }

    private void Cover()
    {
        if (_full && WindowState == FormWindowState.Normal) Bounds = Screen.FromControl(this).Bounds;
    }

    protected override void OnDpiChanged(DpiChangedEventArgs e)
    {
        base.OnDpiChanged(e);
        Cover();
    }

    private void Decorate(bool dark, string caption, string ink)
    {
        static int Colour(string hex) => ColorTranslator.ToWin32(ColorTranslator.FromHtml(hex));
        int mode = dark ? 1 : 0, background = Colour(caption), text = Colour(ink);
        _ = DwmSetWindowAttribute(Handle, 20, ref mode, sizeof(int));
        _ = DwmSetWindowAttribute(Handle, 35, ref background, sizeof(int));
        _ = DwmSetWindowAttribute(Handle, 36, ref text, sizeof(int));
        _view.DefaultBackgroundColor = BackColor = ColorTranslator.FromHtml(caption);
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        base.OnFormClosing(e);
        if (_exiting) return;
        // A bare WM_CLOSE (taskkill, automation) arrives as TaskManagerClosing and must not drop running work silently.
        var asked = e.CloseReason is CloseReason.UserClosing or CloseReason.TaskManagerClosing;
        if (asked && _pageReady && _engine is not null)
        {
            e.Cancel = true;
            AskPage();
            return;
        }
        e.Cancel = asked;
        if (e.Cancel) ExitAsync();
        else Remember();
    }

    // A page that is stuck or gone cannot answer. The window then asks by itself, so it can always be closed.
    private async void AskPage()
    {
        if (_heard is { Task.IsCompleted: false }) return;
        var heard = _heard = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        Emit("closing", new { });
        if (await Task.WhenAny(heard.Task, Task.Delay(TimeSpan.FromSeconds(3))) == heard.Task || _exiting) return;
        var close = new TaskDialogButton("닫기");
        var page = new TaskDialogPage
        {
            Caption = "SatSonar",
            Heading = "화면이 응답하지 않습니다",
            Text = "닫으면 작업이 취소됩니다. 저장한 지도는 그대로 있습니다.",
            Buttons = { new TaskDialogButton("기다리기"), close },
            AllowCancel = true
        };
        _ = heard.Task.ContinueWith(_ => { if (IsHandleCreated) BeginInvoke(() => page.BoundDialog?.Close()); }, TaskScheduler.Default);
        bool leave = TaskDialog.ShowDialog(this, page) == close;
        heard.TrySetResult();
        if (leave) ExitAsync();
    }

    private void Remember()
    {
        var bounds = _full ? _placed : WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
        (_window["x"], _window["y"], _window["width"], _window["height"]) = (bounds.X, bounds.Y, bounds.Width, bounds.Height);
        _window["maximized"] = _full ? _before == FormWindowState.Maximized : Maximised();
        try
        {
            var settings = _files.LoadSettings();
            settings["window"] = _window.DeepClone();
            settings["exports"] = _exports;
            _files.SaveSettings(settings);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
    }

    private async void ExitAsync()
    {
        if (_exiting) return;
        _exiting = true;
        Remember();
        Hide();
        await StopEngine(TimeSpan.FromSeconds(10));
        Close();
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == Program.ActivateMessage && Program.ActivateMessage != 0 && m.WParam == _tag)
        {
            if (WindowState == FormWindowState.Minimized) ShowWindow(Handle, SwRestore);
            Activate();
        }
        base.WndProc(ref m);
        if (m.Msg == WmDisplayChange) Cover();
    }
}
