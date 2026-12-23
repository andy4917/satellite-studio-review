using System.ComponentModel;
using System.Diagnostics;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace Studio.MintPy;

/// <summary>
/// A private Windows job per worker. The job list is part of CreateProcessW so even a host
/// crash during launch cannot leave an unassigned interpreter. A restrictive outer job
/// may prevent nesting. In that case the launch fails with no breakaway or fallback.
/// </summary>
internal sealed class WorkerLifetime : IDisposable
{
    private readonly SafeWaitHandle _job;
    public Process Process { get; }
    public StreamReader Output { get; }
    public StreamReader Error { get; }

    public WorkerLifetime(ProcessStartInfo start)
    {
        if (!OperatingSystem.IsWindowsVersionAtLeast(10))
            throw new PlatformNotSupportedException("The isolated MintPy engine requires Windows 10 or later.");
        if (start.UseShellExecute || !start.CreateNoWindow || start.WindowStyle != ProcessWindowStyle.Hidden ||
            !start.RedirectStandardInput || !start.RedirectStandardOutput || !start.RedirectStandardError)
            throw new InvalidOperationException("The scientific engine requires a hidden process and three pipes.");

        _job = CreateJobObjectW(0, 0);
        if (_job.IsInvalid) throw new Win32Exception();
        try
        {
            const int JobObjectExtendedLimitInformation = 9;
            const uint KillOnJobClose = 0x2000;
            var limits = new ExtendedLimits { Basic = new BasicLimits { Flags = KillOnJobClose } };
            Check(SetInformationJobObject(_job, JobObjectExtendedLimitInformation, ref limits, Marshal.SizeOf<ExtendedLimits>()));

            // Only the three child ends are inherited. Closing the host's input end
            // immediately gives the non-interactive interpreter EOF.
            using var input = new AnonymousPipeServerStream(PipeDirection.Out, HandleInheritability.Inheritable);
            var output = new AnonymousPipeServerStream(PipeDirection.In, HandleInheritability.Inheritable);
            Output = new StreamReader(output, start.StandardOutputEncoding!);
            var error = new AnonymousPipeServerStream(PipeDirection.In, HandleInheritability.Inheritable);
            Error = new StreamReader(error, start.StandardErrorEncoding!);
            var startup = new StartupInfoEx
            {
                Size = Marshal.SizeOf<StartupInfoEx>(),
                Flags = 0x101, // STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW, SW_HIDE
                Input = input.ClientSafePipeHandle.DangerousGetHandle(),
                Output = output.ClientSafePipeHandle.DangerousGetHandle(),
                Error = error.ClientSafePipeHandle.DangerousGetHandle()
            };
            Process = Launch(start, startup);
            input.DisposeLocalCopyOfClientHandle();
            output.DisposeLocalCopyOfClientHandle();
            error.DisposeLocalCopyOfClientHandle();
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    public void Stop() => _job.Dispose();

    public void Dispose()
    {
        Stop();
        Process?.Dispose();
        Output?.Dispose();
        Error?.Dispose();
    }

    private Process Launch(ProcessStartInfo start, StartupInfoEx startup)
    {
        const nuint HandleList = 0x20002, JobList = 0x2000d;
        const uint ExtendedStartupInfo = 0x80000, NoWindow = 0x08000000, UnicodeEnvironment = 0x400, Suspended = 4;
        // The worker's fixed tokens, absolute executable and script are never directory names.
        // Quoting each avoids shell parsing and preserves Unicode paths containing spaces.
        var command = new StringBuilder();
        foreach (var word in start.ArgumentList.Prepend(start.FileName))
        {
            if (word.Contains('"') || word.EndsWith('\\') || word.Contains('\0'))
                throw new ArgumentException("Invalid scientific worker argument.");
            if (command.Length > 0) command.Append(' ');
            command.Append('"').Append(word).Append('"');
        }
        string environment = string.Concat(start.Environment.OrderBy(item => item.Key, StringComparer.OrdinalIgnoreCase)
            .Select(item => $"{item.Key}={item.Value}\0")) + "\0";

        nuint size = 0;
        // The first call reports the required allocation via size and intentionally returns false.
        _ = InitializeProcThreadAttributeList(0, 2, 0, ref size);
        if (size == 0) throw new Win32Exception();
        // Attribute values must remain live until DeleteProcThreadAttributeList.
        var memory = Marshal.AllocHGlobal(checked((int)size + 4 * IntPtr.Size));
        try
        {
            var handles = memory + (int)size;
            Marshal.WriteIntPtr(handles, startup.Input);
            Marshal.WriteIntPtr(handles, IntPtr.Size, startup.Output);
            Marshal.WriteIntPtr(handles, 2 * IntPtr.Size, startup.Error);
            Marshal.WriteIntPtr(handles, 3 * IntPtr.Size, _job.DangerousGetHandle());
            Check(InitializeProcThreadAttributeList(memory, 2, 0, ref size));
            try
            {
                startup.Attributes = memory;
                Check(UpdateProcThreadAttribute(memory, 0, HandleList, handles, 3 * (nuint)IntPtr.Size, 0, 0));
                Check(UpdateProcThreadAttribute(memory, 0, JobList, handles + 3 * IntPtr.Size, (nuint)IntPtr.Size, 0, 0));
                Check(CreateProcessW(start.FileName, command, 0, 0, true,
                    ExtendedStartupInfo | NoWindow | UnicodeEnvironment | Suspended,
                    environment, start.WorkingDirectory, ref startup, out var info));
                using var processHandle = new SafeProcessHandle(info.Process, ownsHandle: true);
                using var thread = new SafeWaitHandle(info.Thread, ownsHandle: true);
                // Acquire the managed process handle while the new thread is still suspended.
                // It remains valid even if Python exits as soon as it is resumed.
                var process = Process.GetProcessById(info.ProcessId);
                try
                {
                    _ = process.SafeHandle;
                    Check(ResumeThread(thread) != uint.MaxValue);
                    return process;
                }
                catch
                {
                    process.Dispose();
                    throw;
                }
            }
            finally
            {
                DeleteProcThreadAttributeList(memory);
            }
        }
        finally
        {
            Marshal.FreeHGlobal(memory);
        }
    }

    private static void Check(bool ok)
    {
        if (!ok) throw new Win32Exception();
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimits
    {
        public long ProcessTime, JobTime;
        public uint Flags;
        public nuint MinWorkingSet, MaxWorkingSet;
        public uint ActiveProcesses;
        public nuint Affinity;
        public uint Priority, Scheduling;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimits
    {
        public BasicLimits Basic;
        public ulong ReadCount, WriteCount, OtherCount, ReadBytes, WriteBytes, OtherBytes;
        public nuint ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct StartupInfoEx
    {
        public int Size;
        public nint Reserved, Desktop, Title;
        public uint X, Y, Width, Height, Columns, Rows, FillAttribute, Flags;
        public ushort ShowWindow, ReservedBytes;
        public nint ReservedBuffer, Input, Output, Error, Attributes;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInfo
    {
        public nint Process, Thread;
        public int ProcessId, ThreadId;
    }

    [DllImport("kernel32.dll", SetLastError = true, ExactSpelling = true)]
    private static extern SafeWaitHandle CreateJobObjectW(nint attributes, nint name);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(SafeWaitHandle job, int type, ref ExtendedLimits limits, int size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool InitializeProcThreadAttributeList(nint list, int count, int flags, ref nuint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool UpdateProcThreadAttribute(nint list, int flags, nuint attribute,
        nint value, nuint size, nint previous, nint returnSize);
    [DllImport("kernel32.dll")]
    private static extern void DeleteProcThreadAttributeList(nint list);
    [DllImport("kernel32.dll", SetLastError = true, ExactSpelling = true, CharSet = CharSet.Unicode)]
    private static extern bool CreateProcessW(string application, StringBuilder command, nint processAttributes,
        nint threadAttributes, bool inheritHandles, uint flags, string environment, string directory,
        ref StartupInfoEx startup, out ProcessInfo process);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint ResumeThread(SafeWaitHandle thread);
}
