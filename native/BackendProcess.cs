using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

internal sealed class BackendProcess : IDisposable
{
    private const uint StartSuspended = 0x00000004;
    private const uint NoConsole = 0x08000000;
    private const int UseStandardHandles = 0x00000100;
    private const uint KillOnJobClose = 0x00002000;

    private readonly SafeFileHandle job;
    internal Process Process { get; private set; }
    internal StreamWriter Input { get; private set; }
    internal StreamReader Output { get; private set; }
    internal StreamReader Errors { get; private set; }

    internal static string NormalizeAbsolutePath(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || path.IndexOf('"') >= 0) return null;
        try
        {
            // C:foo 和 \foo 有根标记，但仍依赖进程工作目录。
            return Path.GetPathRoot(path).Length < 3 ? null : Path.GetFullPath(path);
        }
        catch (ArgumentException) { return null; }
        catch (NotSupportedException) { return null; }
        catch (PathTooLongException) { return null; }
    }

    internal BackendProcess(string executable, string arguments, string directory)
    {
        executable = NormalizeAbsolutePath(executable);
        if (executable == null || !File.Exists(executable))
            throw new ArgumentException("Python 解释器必须是现有文件的绝对路径。");

        job = CreateJobObject(IntPtr.Zero, null);
        try
        {
            if (job.IsInvalid) throw new Win32Exception();
            var limits = new ExtendedLimits();
            limits.Basic.Flags = KillOnJobClose;
            if (!SetInformationJobObject(job, 9, ref limits, (uint)Marshal.SizeOf(typeof(ExtendedLimits))))
                throw new Win32Exception();

            using (var input = new Pipe(true))
            using (var output = new Pipe(false))
            using (var errors = new Pipe(false))
            {
                var startup = new StartupInfo
                {
                    Size = Marshal.SizeOf(typeof(StartupInfo)),
                    Flags = UseStandardHandles,
                    Input = input.Child.DangerousGetHandle(),
                    Output = output.Child.DangerousGetHandle(),
                    Error = errors.Child.DangerousGetHandle()
                };

                var command = new StringBuilder("\"" + executable + "\" " + arguments);
                ProcessInfo info;
                if (!CreateProcessW(executable, command, IntPtr.Zero, IntPtr.Zero, true, StartSuspended | NoConsole,
                    IntPtr.Zero, directory, ref startup, out info))
                    throw new Win32Exception();

                using (var process = new SafeFileHandle(info.Process, true))
                using (var thread = new SafeFileHandle(info.Thread, true))
                {
                    // 在解释器及 venv 启动器执行前纳管，避免启动失败时遗漏子进程。
                    if (!AssignProcessToJobObject(job, process))
                    {
                        var error = new Win32Exception();
                        TerminateProcess(process, 1);
                        throw error;
                    }

                    Process = System.Diagnostics.Process.GetProcessById(info.ProcessId);
                    Input = new StreamWriter(input.TakeParent(FileAccess.Write), new UTF8Encoding(false)) { AutoFlush = true };
                    Output = new StreamReader(output.TakeParent(FileAccess.Read), Encoding.UTF8);
                    Errors = new StreamReader(errors.TakeParent(FileAccess.Read), Encoding.UTF8);
                    if (ResumeThread(thread) == uint.MaxValue) throw new Win32Exception();
                }
            }
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    internal bool Owns(Process process)
    {
        bool belongs;
        if (!IsProcessInJob(process.Handle, job, out belongs)) throw new Win32Exception();
        return belongs;
    }

    internal void Kill()
    {
        if (!TerminateJobObject(job, 1)) throw new Win32Exception();
    }

    public void Dispose()
    {
        // 即使初始化中途失败，关闭 Job 也会回收已创建的进程及其后代。
        job.Dispose();
        try
        {
            if (Input != null) Input.Dispose();
        }
        catch (IOException)
        {
            // 已退出的进程可能已关闭管道。
        }
        if (Output != null) Output.Dispose();
        if (Errors != null) Errors.Dispose();
        if (Process != null) Process.Dispose();
    }

    private sealed class Pipe : IDisposable
    {
        private SafeFileHandle parent;
        internal readonly SafeFileHandle Child;

        internal Pipe(bool parentWrites)
        {
            var security = new SecurityAttributes
            {
                Size = Marshal.SizeOf(typeof(SecurityAttributes)),
                InheritHandle = true
            };
            SafeFileHandle read, write;
            if (!CreatePipe(out read, out write, ref security, 0)) throw new Win32Exception();
            parent = parentWrites ? write : read;
            Child = parentWrites ? read : write;
            if (!SetHandleInformation(parent, 1, 0))
            {
                var error = new Win32Exception();
                Dispose();
                throw error;
            }
        }

        internal Stream TakeParent(FileAccess access)
        {
            var stream = new FileStream(parent, access);
            parent = null;
            return stream;
        }

        public void Dispose()
        {
            if (parent != null) parent.Dispose();
            Child.Dispose();
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SecurityAttributes
    {
        public int Size;
        public IntPtr SecurityDescriptor;
        [MarshalAs(UnmanagedType.Bool)] public bool InheritHandle;
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct StartupInfo
    {
        public int Size;
        public string Reserved, Desktop, Title;
        public int X, Y, Width, Height, TextWidth, TextHeight, FillAttribute, Flags;
        public short ShowWindow, ReservedSize;
        public IntPtr ReservedBytes, Input, Output, Error;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ProcessInfo { public IntPtr Process, Thread; public int ProcessId, ThreadId; }

    [StructLayout(LayoutKind.Sequential)]
    private struct BasicLimits
    {
        public long ProcessTime, JobTime;
        public uint Flags;
        public UIntPtr MinWorkingSet, MaxWorkingSet;
        public uint ActiveProcesses;
        public UIntPtr Affinity;
        public uint Priority, Scheduling;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct IoCounters { public ulong Reads, Writes, Other, ReadBytes, WrittenBytes, OtherBytes; }

    [StructLayout(LayoutKind.Sequential)]
    private struct ExtendedLimits
    {
        public BasicLimits Basic;
        public IoCounters Io;
        public UIntPtr ProcessMemory, JobMemory, PeakProcessMemory, PeakJobMemory;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateJobObject(IntPtr attributes, string name);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetInformationJobObject(SafeFileHandle job, int type, ref ExtendedLimits limits, uint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool AssignProcessToJobObject(SafeFileHandle job, SafeFileHandle process);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool TerminateJobObject(SafeFileHandle job, uint code);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool IsProcessInJob(IntPtr process, SafeFileHandle job, out bool belongs);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool CreatePipe(out SafeFileHandle read, out SafeFileHandle write, ref SecurityAttributes attributes, uint size);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool SetHandleInformation(SafeFileHandle handle, uint mask, uint flags);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
    private static extern bool CreateProcessW(string applicationName, StringBuilder command, IntPtr processAttributes, IntPtr threadAttributes,
        bool inheritHandles, uint flags, IntPtr environment, string directory, ref StartupInfo startup, out ProcessInfo info);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern uint ResumeThread(SafeFileHandle thread);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool TerminateProcess(SafeFileHandle process, uint code);
}
