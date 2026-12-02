using System;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Win32;
using Timer = System.Windows.Forms.Timer;

internal sealed partial class TrayHost : Form
{
    private static readonly string[] MenuItems = { "立即刷新", "打开配置管理", "开机自动启动", "退出" };
    private static readonly Size FlyoutSize = new Size(356, 400);
    private readonly HostOptions options;
    private readonly EventWaitHandle activation;
    private readonly string registryKey;
    private readonly uint taskbarCreated = NativeMethods.RegisterWindowMessage("TaskbarCreated");
    private readonly int windowsBuild = NativeMethods.GetBuild();
    private readonly FlyoutVisibility visibility = new FlyoutVisibility();
    private readonly Stopwatch clock = Stopwatch.StartNew();
    private readonly Timer timer = new Timer { Interval = 50 };
    private readonly TrayBackend backend = new TrayBackend();
    private TrayWebView webview;
    private Task<string> themeUpdate;
    private bool registered, started, ready, holdReady, closing, useRegion, refreshWhenReady;
    private bool? controlledDark, controlledTransparency;
    private int registrations, backdrop, exitCode, dpi = 96;
    private string surfaceColor;
    private long nextRegistration;
    private Task<int> pendingRefresh;

    internal TrayHost(HostOptions options, EventWaitHandle activation)
    {
        this.options = options;
        this.activation = activation;
        if (taskbarCreated == 0) throw new InvalidOperationException("无法注册 Explorer 重启通知。");
        registryKey = TrayPolicy.StartupKey(options.Controlled);
        Text = Program.Title;
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        AutoScaleMode = AutoScaleMode.None;
        ShowInTaskbar = false;
        TopMost = true;
        ClientSize = FlyoutSize;
    }

    protected override bool ShowWithoutActivation { get { return options.Controlled; } }

    protected override CreateParams CreateParams
    {
        get
        {
            var parameters = base.CreateParams;
            parameters.ExStyle |= 0x80; // WS_EX_TOOLWINDOW
            return parameters;
        }
    }

    internal int Run()
    {
        var hwnd = Handle;
        timer.Tick += (sender, args) => OnTick();
        timer.Start();
        BeginInvoke(new Action(RunAsync));
        Application.Run();
        return exitCode;
    }

    private async void RunAsync()
    {
        try
        {
            if (options.Controlled) await RunControlledAsync();
            else await StartAsync();
        }
        catch (Exception error) { Fail(error.Message); }
    }

    private async Task StartAsync()
    {
        started = true;
        RegisterIcon();
        if (options.Controlled && !registered)
            throw new InvalidOperationException("Windows 通知区域未能注册托盘图标（v4）。");
        PositionFlyout();
        await ApplySettingsAsync();
        await backend.StartAsync(options);
        if (closing) return;

        webview = new TrayWebView(backend.Origin, QueueEscape, OpenExternal, QueueFailure);
        await webview.StartAsync(Handle, ClientRectangle, options.Controlled);
        if (closing) return;

        await ApplySettingsAsync();
        ready = true;
        RenderVisibility();
        if (refreshWhenReady) await RefreshOnceAsync();
    }

    private void OnTick()
    {
        ApplyActivation();
        if (!started) return;
        if (!registered && !options.Controlled && clock.ElapsedMilliseconds >= nextRegistration)
            RegisterIcon();
        if (backend.HasExited) Fail("托管的 Python 服务已退出。");

        visibility.SampleButton(NativeMethods.LeftButtonHeld(), clock.ElapsedMilliseconds);
    }

    private void ApplyActivation()
    {
        if (!activation.WaitOne(0)) return;
        visibility.Open();
        RenderVisibility();
    }

    private NativeMethods.NotifyIconData IconData()
    {
        var icon = new NativeMethods.NotifyIconData
        {
            Size = Marshal.SizeOf(typeof(NativeMethods.NotifyIconData)),
            Hwnd = Handle,
            Id = NativeMethods.IconId,
            Flags = 0x87, // NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP
            Callback = NativeMethods.TrayCallback,
            Icon = SystemIcons.Information.Handle,
            Tip = Program.Title,
            Info = "",
            InfoTitle = "",
            Version = 4
        };
        return icon;
    }

    private void RegisterIcon()
    {
        var icon = IconData();
        nextRegistration = clock.ElapsedMilliseconds + 2000;
        if (!NativeMethods.Shell_NotifyIconW(0, ref icon)) return;
        registered = NativeMethods.Shell_NotifyIconW(4, ref icon);
        if (registered) registrations++;
        else NativeMethods.Shell_NotifyIconW(2, ref icon);
    }

    private void UnregisterIcon()
    {
        if (!registered) return;
        var icon = IconData();
        NativeMethods.Shell_NotifyIconW(2, ref icon);
        registered = false;
    }

    private void PositionFlyout()
    {
        var work = NativeMethods.GetWorkArea(Cursor.Position, NativeMethods.GetIconRectangle(Handle), out dpi);
        Bounds = TrayLayout.Place(work, FlyoutSize, dpi);
        UpdateWindowRegion();
    }

    private void RenderVisibility()
    {
        if (!ready || holdReady || closing || !visibility.Requested)
        {
            if (Visible) Hide();
            if (webview != null) webview.Show(false);
            return;
        }

        if (!Visible)
        {
            PositionFlyout();
            webview.Show(true);
            Show();
        }
        if (!options.Controlled)
        {
            NativeMethods.SetForegroundWindow(Handle);
            webview.Focus();
        }
    }

    private void Escape()
    {
        visibility.Close();
        RenderVisibility();
    }

    private void QueueEscape()
    {
        if (!closing) BeginInvoke(new Action(Escape));
    }

    protected override bool ProcessCmdKey(ref Message message, Keys keyData)
    {
        if (keyData != Keys.Escape) return base.ProcessCmdKey(ref message, keyData);
        Escape();
        return true;
    }

    protected override void OnResize(EventArgs args)
    {
        base.OnResize(args);
        if (webview != null) webview.Resize(ClientRectangle);
        if (useRegion) UpdateWindowRegion();
    }

    private void UpdateWindowRegion()
    {
        if (!IsHandleCreated) return;
        if (!useRegion)
        {
            NativeMethods.SetWindowRgn(Handle, IntPtr.Zero, Visible);
            return;
        }
        int diameter = 24 * dpi / 96;
        var region = NativeMethods.CreateRoundRectRgn(0, 0, Width + 1, Height + 1, diameter, diameter);
        if (region != IntPtr.Zero && NativeMethods.SetWindowRgn(Handle, region, Visible) == 0)
            NativeMethods.DeleteObject(region);
    }

    private Task<string> ApplySettingsAsync()
    {
        const string personalize = @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";
        bool dark = controlledDark ?? Equals(Registry.GetValue(@"HKEY_CURRENT_USER\" + personalize, "AppsUseLightTheme", 1), 0);
        bool transparency = controlledTransparency
            ?? !Equals(Registry.GetValue(@"HKEY_CURRENT_USER\" + personalize, "EnableTransparency", 1), 0);
        NativeMethods.SetDwmAttribute(Handle, NativeMethods.DwmDarkMode, dark ? 1 : 0);
        bool acrylic = windowsBuild >= 22621 && transparency && !options.ForceSolid
            && NativeMethods.SetDwmAttribute(Handle, NativeMethods.DwmSystemBackdrop, NativeMethods.Acrylic)
            && NativeMethods.ExtendFrame(Handle, true);

        if (!acrylic)
        {
            if (windowsBuild >= 22621)
                NativeMethods.SetDwmAttribute(Handle, NativeMethods.DwmSystemBackdrop, NativeMethods.Solid);
            NativeMethods.ExtendFrame(Handle, false);
        }
        backdrop = acrylic ? NativeMethods.Acrylic : NativeMethods.Solid;
        useRegion = windowsBuild < 22000
            || !NativeMethods.SetDwmAttribute(Handle, NativeMethods.DwmCornerPreference, NativeMethods.Rounded);
        UpdateWindowRegion();

        surfaceColor = dark ? "#1e2329" : "#f3f6fa";
        BackColor = acrylic ? Color.Black : ColorTranslator.FromHtml(surfaceColor);
        string theme = dark ? "dark" : "light";
        return webview == null ? Task.FromResult<string>(null) : webview.ApplyThemeAsync(theme, acrylic);
    }

    protected override void WndProc(ref Message message)
    {
        if (closing)
        {
            base.WndProc(ref message);
            return;
        }

        if (message.Msg == NativeMethods.TrayCallback)
        {
            if (((message.LParam.ToInt64() >> 16) & 0xFFFF) == NativeMethods.IconId)
                OnTrayNotification(message);
            return;
        }
        if (message.Msg == NativeMethods.WmClose)
        {
            Finish(0);
            return;
        }
        if (message.Msg == NativeMethods.WmActivate && (message.WParam.ToInt64() & 0xFFFF) == 0 && Visible)
        {
            bool onTray = NativeMethods.LeftButtonHeld()
                && NativeMethods.GetIconRectangle(Handle).Contains(Cursor.Position);
            visibility.FocusLost(onTray);
            RenderVisibility();
        }
        if (message.Msg == NativeMethods.WmSettingChange && started)
        {
            string setting = Marshal.PtrToStringUni(message.LParam);
            if (string.IsNullOrEmpty(setting) || setting == "ImmersiveColorSet")
            {
                themeUpdate = ApplySettingsAsync();
                if (!options.Controlled) ObserveThemeAsync(themeUpdate);
            }
        }
        if (message.Msg == taskbarCreated && started)
        {
            UnregisterIcon();
            RegisterIcon();
        }
        if (message.Msg == NativeMethods.WmDpiChanged && Visible) BeginInvoke(new Action(PositionFlyout));
        base.WndProc(ref message);
    }

    private void OnTrayNotification(Message message)
    {
        switch ((int)(message.LParam.ToInt64() & 0xFFFF))
        {
            case NativeMethods.WmLButtonDown:
            case NativeMethods.WmLButtonDoubleClick:
                visibility.MouseDown();
                return;
            case NativeMethods.WmLButtonUp:
            case NativeMethods.NinSelect:
                visibility.MouseRelease(clock.ElapsedMilliseconds);
                break;
            case NativeMethods.NinKeySelect:
                visibility.Toggle();
                break;
            case NativeMethods.WmContextMenu:
                long anchor = message.WParam.ToInt64();
                var point = new Point((short)anchor, (short)(anchor >> 16));
                if (point == new Point(-1, -1)) point = Cursor.Position;
                BeginInvoke(new Action(() => ShowMenuAsync(point)));
                return;
            default:
                return;
        }
        RenderVisibility();
    }

    private async void ObserveThemeAsync(Task<string> update)
    {
        try { await update; }
        catch (Exception error) { if (!closing) Fail(error.Message); }
    }

    private string OpenExternal(string url)
    {
        if (closing || webview == null || !TrayPolicy.AllowsExternal(backend.Origin, url)) return null;
        if (!options.Controlled)
        {
            try
            {
                using (Process.Start(new ProcessStartInfo(url) { UseShellExecute = true })) { }
            }
            catch (Exception error)
            {
                BeginInvoke(new Action(() => ShowError(error.Message)));
                return null;
            }
        }
        return url;
    }

    private async void ShowMenuAsync(Point point)
    {
        if (closing) return;
        Escape();
        try
        {
            uint command = ShowNativeMenu(point);
            if (command == 0)
            {
                var icon = IconData();
                NativeMethods.Shell_NotifyIconW(3, ref icon);
            }
            else await RunMenuAsync((int)command);
        }
        catch (Exception error) { if (!closing) ShowError(error.Message); }
    }

    private uint ShowNativeMenu(Point point)
    {
        var menu = NativeMethods.CreatePopupMenu();
        if (menu == IntPtr.Zero) throw new InvalidOperationException("无法创建托盘菜单。");
        try
        {
            bool startupChecked = TrayPolicy.StartupEnabled(registryKey);
            for (int index = 0; index < MenuItems.Length; index++)
            {
                uint flags = index == 2 && startupChecked ? NativeMethods.MenuChecked : 0;
                if (!NativeMethods.AppendMenu(menu, flags, new UIntPtr((uint)(index + 1)), MenuItems[index]))
                    throw new InvalidOperationException("无法添加托盘菜单项。");
            }
            NativeMethods.SetForegroundWindow(Handle);
            return NativeMethods.TrackPopupMenu(menu, NativeMethods.MenuReturnCommand | NativeMethods.MenuRightButton,
                point.X, point.Y, 0, Handle, IntPtr.Zero);
        }
        finally
        {
            NativeMethods.PostMessage(Handle, 0, IntPtr.Zero, IntPtr.Zero);
            NativeMethods.DestroyMenu(menu);
        }
    }

    private async Task<object> RunMenuAsync(int command)
    {
        switch (command)
        {
            case 1:
                visibility.Open();
                RenderVisibility();
                // 初始化期间的点击等待后端和页面就绪，由 StartAsync 接力执行。
                if (!ready) { refreshWhenReady = true; return null; }
                return new { refresh_status = await RefreshOnceAsync() };
            case 2:
                if (webview == null) { ShowError("本机服务仍在启动，请稍后打开配置管理。"); return null; }
                return new { browser_url = OpenExternal(TrayPolicy.SettingsUrl(backend.Origin)) };
            case 3:
                TrayPolicy.ToggleStartup(registryKey);
                return new { startup_checked = TrayPolicy.StartupEnabled(registryKey) };
            case 4:
                Finish(0);
                return new { tray_registered = registered, webview_closed = webview == null };
            default:
                throw new ArgumentException("未知的托盘菜单项。");
        }
    }

    private Task<int> RefreshOnceAsync()
    {
        if (pendingRefresh == null) pendingRefresh = RefreshAndRenderAsync();
        return pendingRefresh;
    }

    private async Task<int> RefreshAndRenderAsync()
    {
        try
        {
            int status = await backend.RefreshAsync();
            if (!closing)
            {
                await webview.ReloadCacheAsync();
                if (status != 200 && !options.Controlled) ShowError("刷新请求失败：" + status);
            }
            return status;
        }
        finally { pendingRefresh = null; }
    }

    private void ShowError(string message)
    {
        if (options.Controlled) Console.Error.WriteLine(message);
        else MessageBox.Show(message, Program.Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
    }

    private void QueueFailure(string message)
    {
        if (!closing) BeginInvoke(new Action(() => Fail(message)));
    }

    private void Fail(string message)
    {
        if (closing) return;
        try
        {
            Stop();
            ShowError(message);
        }
        finally { Finish(1); }
    }

    private void Finish(int code)
    {
        try { Stop(); }
        finally
        {
            exitCode = code;
            Application.ExitThread();
        }
    }

    private void Stop()
    {
        if (closing) return;
        closing = true;
        timer.Stop();
        try
        {
            Hide();
            UnregisterIcon();
            if (webview != null)
            {
                webview.Dispose();
                webview = null;
            }
        }
        finally { backend.Dispose(); }
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            try { Stop(); }
            finally { timer.Dispose(); }
        }
        base.Dispose(disposing);
    }
}
