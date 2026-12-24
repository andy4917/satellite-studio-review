using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;

namespace SatSonar.Desktop;

internal static partial class Program
{
    internal static readonly uint ActivateMessage = RegisterWindowMessage("SatSonar.Activate");

    [LibraryImport("user32.dll", EntryPoint = "RegisterWindowMessageW", StringMarshalling = StringMarshalling.Utf16)]
    private static partial uint RegisterWindowMessage(string name);

    [LibraryImport("user32.dll", EntryPoint = "PostMessageW")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool PostMessage(nint window, uint message, nint w, nint l);

    [STAThread]
    private static int Main(string[] args)
    {
        ApplicationConfiguration.Initialize();
        string? data = null, open = null;
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == "--data-dir" && i + 1 < args.Length) data = args[++i];
            else if (!args[i].StartsWith('-')) open = Path.GetFullPath(args[i]);
        }
        data = Path.GetFullPath(data ?? Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "SatSonar"));

        // One window per data folder. The engine also holds an exclusive lease on its workspace.
        string key = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(data.ToUpperInvariant())))[..16];
        using var single = new Mutex(true, $"Local\\SatSonar.{key}", out bool first);
        int tag = Convert.ToInt32(key[..7], 16);
        if (!first)
        {
            PostMessage(0xffff, ActivateMessage, tag, 0);
            return 0;
        }
        try
        {
            Directory.CreateDirectory(data);
            Application.Run(new MainForm(data, open, tag));
            return 0;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            MessageBox.Show($"앱 자료 폴더를 사용할 수 없습니다.\n{data}\n\n{ex.Message}", "SatSonar",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
