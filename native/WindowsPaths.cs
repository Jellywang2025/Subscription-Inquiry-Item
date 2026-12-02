using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace QuotaDashboard.Native
{
    public static class WindowsPaths
    {
        private const uint ShareReadWriteDelete = 7;
        private const uint OpenExisting = 3;
        private const uint BackupSemantics = 0x02000000;
        private const uint VolumeNameDos = 0;
        private const uint VolumeNameNt = 2;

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

        public static string FindPythonOnPath(string currentDirectory, string path)
        {
            string current = NormalizeAbsolutePath(currentDirectory);
            if (current == null) return null;

            using (var currentHandle = OpenDirectory(current))
            {
                string currentName = FinalName(currentHandle, VolumeNameNt);
                if (currentName == null) return null;

                foreach (string entry in (path ?? "").Split(Path.PathSeparator))
                {
                    string directory = NormalizeAbsolutePath(entry.Trim().Trim('"'));
                    if (directory == null || SameDirectory(current, directory)
                        || !File.Exists(Path.Combine(directory, "python.exe"))) continue;

                    using (var directoryHandle = OpenDirectory(directory))
                    {
                        // NT 设备路径按物理卷比较，覆盖短路径、目录链接和不同驱动器映射。
                        string name = FinalName(directoryHandle, VolumeNameNt);
                        if (name == null || SameDirectory(currentName, name)) continue;

                        // 使用已解析的目录，避免后续打开解释器时再次遍历目录别名。
                        string resolved = DosPath(FinalName(directoryHandle, VolumeNameDos));
                        if (resolved == null) continue;
                        string python = NormalizeAbsolutePath(Path.Combine(resolved, "python.exe"));
                        if (File.Exists(python)) return python;
                    }
                }
            }
            return null;
        }

        private static bool SameDirectory(string left, string right)
        {
            return string.Equals(left.TrimEnd('\\', '/'), right.TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase);
        }

        private static SafeFileHandle OpenDirectory(string path)
        {
            return CreateFileW(path, 0, ShareReadWriteDelete, IntPtr.Zero, OpenExisting, BackupSemantics, IntPtr.Zero);
        }

        private static string FinalName(SafeFileHandle handle, uint volume)
        {
            if (handle.IsInvalid) return null;
            var buffer = new StringBuilder(260);
            while (true)
            {
                uint length = GetFinalPathNameByHandleW(handle, buffer, (uint)buffer.Capacity, volume);
                if (length == 0 || length > 32768) return null;
                if (length < buffer.Capacity) return buffer.ToString();
                buffer = new StringBuilder((int)length + 1);
            }
        }

        private static string DosPath(string path)
        {
            const string uncPrefix = @"\\?\UNC\";
            const string extendedPrefix = @"\\?\";
            if (path == null) return null;
            if (path.StartsWith(uncPrefix, StringComparison.OrdinalIgnoreCase))
                return @"\\" + path.Substring(uncPrefix.Length);
            return path.StartsWith(extendedPrefix, StringComparison.Ordinal)
                ? path.Substring(extendedPrefix.Length) : path;
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern SafeFileHandle CreateFileW(string name, uint access, uint share,
            IntPtr security, uint disposition, uint flags, IntPtr template);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
        private static extern uint GetFinalPathNameByHandleW(SafeFileHandle file, StringBuilder path, uint capacity, uint flags);
    }
}
