using System;
using System.Drawing;
using System.Runtime.InteropServices;

internal static class NativeMethods
{
    internal const int TrayCallback = 0x8021;
    internal const int IconId = 1;
    internal const int WmActivate = 0x0006;
    internal const int WmClose = 0x0010;
    internal const int WmSettingChange = 0x001A;
    internal const int WmContextMenu = 0x007B;
    internal const int WmLButtonDown = 0x0201;
    internal const int WmLButtonUp = 0x0202;
    internal const int WmLButtonDoubleClick = 0x0203;
    internal const int WmDpiChanged = 0x02E0;
    internal const int NinSelect = 0x0400;
    internal const int NinKeySelect = 0x0401;
    internal const uint MenuReturnCommand = 0x0100;
    internal const uint MenuRightButton = 0x0002;
    internal const uint MenuChecked = 0x0008;
    internal const int DwmDarkMode = 20;
    internal const int DwmCornerPreference = 33;
    internal const int DwmSystemBackdrop = 38;
    internal const int Rounded = 2;
    internal const int Acrylic = 3;
    internal const int Solid = 1;

    internal static void EnablePerMonitorDpi()
    {
        try { if (SetProcessDpiAwarenessContext(new IntPtr(-4))) return; }
        catch (EntryPointNotFoundException) { }

        const int perMonitor = 2;
        if (SetProcessDpiAwareness(perMonitor) == 0) return;
        int current;
        if (GetProcessDpiAwareness(IntPtr.Zero, out current) == 0 && current == perMonitor) return;
        throw new InvalidOperationException("无法启用每显示器 DPI 感知。");
    }

    internal static bool LeftButtonHeld()
    {
        return GetAsyncKeyState(1) < 0;
    }

    internal static int GetBuild()
    {
        var version = new OsVersion { Size = Marshal.SizeOf(typeof(OsVersion)) };
        return RtlGetVersion(ref version) == 0 ? version.Build : 0;
    }

    internal static bool SetDwmAttribute(IntPtr hwnd, int attribute, int value)
    {
        return DwmSetWindowAttribute(hwnd, attribute, ref value, sizeof(int)) == 0;
    }

    internal static bool ExtendFrame(IntPtr hwnd, bool full)
    {
        int edge = full ? -1 : 0;
        var margins = new Margins { Left = edge, Top = edge, Right = edge, Bottom = edge };
        return DwmExtendFrameIntoClientArea(hwnd, ref margins) == 0;
    }

    internal static Rectangle GetWorkArea(Point cursor, Rectangle icon, out int dpi)
    {
        IntPtr monitor = IntPtr.Zero;
        if (!icon.IsEmpty)
            monitor = MonitorFromPoint(new Point(icon.Left + icon.Width / 2, icon.Top + icon.Height / 2), 0);
        if (monitor == IntPtr.Zero) monitor = MonitorFromPoint(cursor, 2);

        uint dpiX, dpiY;
        dpi = GetDpiForMonitor(monitor, 0, out dpiX, out dpiY) == 0 ? (int)dpiX : 96;
        var monitorInfo = new MonitorInfo { Size = Marshal.SizeOf(typeof(MonitorInfo)) };
        if (GetMonitorInfo(monitor, ref monitorInfo)) return monitorInfo.Work.ToRectangle();
        Rect work;
        if (SystemParametersInfo(48, 0, out work, 0)) return work.ToRectangle();
        throw new InvalidOperationException("无法读取显示器的工作区。");
    }

    internal static Rectangle GetIconRectangle(IntPtr hwnd)
    {
        var icon = new NotifyIconIdentifier
        {
            Size = Marshal.SizeOf(typeof(NotifyIconIdentifier)), Hwnd = hwnd, Id = IconId
        };
        Rect rect;
        return Shell_NotifyIconGetRect(ref icon, out rect) == 0 ? rect.ToRectangle() : Rectangle.Empty;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect
    {
        public int Left, Top, Right, Bottom;
        internal Rectangle ToRectangle() { return Rectangle.FromLTRB(Left, Top, Right, Bottom); }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MonitorInfo { public int Size; public Rect Monitor, Work; public int Flags; }

    [StructLayout(LayoutKind.Sequential)]
    private struct Margins { public int Left, Right, Top, Bottom; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct OsVersion
    {
        public int Size, Major, Minor, Build, Platform;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string ServicePack;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NotifyIconIdentifier { public int Size; public IntPtr Hwnd; public uint Id; public Guid Guid; }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    internal struct NotifyIconData
    {
        public int Size;
        public IntPtr Hwnd;
        public uint Id, Flags, Callback;
        public IntPtr Icon;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Tip;
        public uint State, StateMask;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 256)] public string Info;
        public uint Version;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 64)] public string InfoTitle;
        public uint InfoFlags;
        public Guid Guid;
        public IntPtr BalloonIcon;
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    internal static extern bool Shell_NotifyIconW(uint message, ref NotifyIconData data);
    [DllImport("shell32.dll")] private static extern int Shell_NotifyIconGetRect(ref NotifyIconIdentifier icon, out Rect rect);
    [DllImport("dwmapi.dll")] private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attribute, ref int value, int size);
    [DllImport("dwmapi.dll")] private static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd, ref Margins margins);
    [DllImport("ntdll.dll")] private static extern int RtlGetVersion(ref OsVersion version);
    [DllImport("user32.dll")] private static extern bool SetProcessDpiAwarenessContext(IntPtr context);
    [DllImport("shcore.dll")] private static extern int SetProcessDpiAwareness(int awareness);
    [DllImport("shcore.dll")] private static extern int GetProcessDpiAwareness(IntPtr process, out int awareness);
    [DllImport("user32.dll")] private static extern IntPtr MonitorFromPoint(Point point, uint flags);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern bool SystemParametersInfo(uint action, uint param, out Rect rect, uint flags);
    [DllImport("shcore.dll")] private static extern int GetDpiForMonitor(IntPtr monitor, int type, out uint dpiX, out uint dpiY);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] internal static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("kernel32.dll")] internal static extern IntPtr GetConsoleWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern uint RegisterWindowMessage(string name);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern IntPtr SendMessage(IntPtr hwnd, int message, IntPtr wparam, IntPtr lparam);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern bool PostMessage(IntPtr hwnd, int message, IntPtr wparam, IntPtr lparam);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern bool AppendMenu(IntPtr menu, uint flags, UIntPtr id, string text);
    [DllImport("user32.dll")] internal static extern IntPtr CreatePopupMenu();
    [DllImport("user32.dll")] internal static extern bool DestroyMenu(IntPtr menu);
    [DllImport("user32.dll")] internal static extern uint TrackPopupMenu(IntPtr menu, uint flags, int x, int y, int reserved, IntPtr hwnd, IntPtr rect);
    [DllImport("gdi32.dll")] internal static extern IntPtr CreateRoundRectRgn(int left, int top, int right, int bottom, int width, int height);
    [DllImport("gdi32.dll")] internal static extern bool DeleteObject(IntPtr handle);
    [DllImport("user32.dll")] internal static extern int SetWindowRgn(IntPtr hwnd, IntPtr region, bool redraw);
}
