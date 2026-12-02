using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

internal static class Program
{
    internal static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 65536 };
    internal const string Title = "个人订阅额度";

    [STAThread]
    private static int Main(string[] args)
    {
        // 自启回归需要按注册表原样启动无参命令，仍须通过回调模式的隔离校验。
        bool testStartup = args.Length == 0 && Environment.GetEnvironmentVariable("QUOTA_TRAY_TEST_CALLBACKS_ONLY") == "1";
        bool controlled = testStartup || Array.IndexOf(args, "--callbacks-only") >= 0
            || (args.Length > 0 && args[0] == "--self-test");
        try
        {
            if (args.Length == 2 && args[0] == "--self-test")
            {
                using (var input = OpenInput())
                using (var output = OpenOutput())
                    output.WriteLine(Json.Serialize(SelfTest(args[1], Json.DeserializeObject(input.ReadToEnd()))));
                return 0;
            }

            if (args.Length == 1 && args[0] == "--help")
            {
                MessageBox.Show("QuotaTray.exe [--repo-root 仓库绝对路径] [--python Python解释器路径] [--port 端口] [--solid]", Title);
                return 0;
            }

            var options = HostOptions.Parse(args, testStartup);
            NativeMethods.EnablePerMonitorDpi();
            Application.EnableVisualStyles();
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);

            SecurityIdentifier sid;
            using (var user = WindowsIdentity.GetCurrent()) sid = user.User;
            string scope = @"Local\QuotaDashboard.Tray." + sid.Value + options.InstanceSuffix;
            var mutexSecurity = new MutexSecurity();
            mutexSecurity.AddAccessRule(new MutexAccessRule(sid, MutexRights.FullControl, AccessControlType.Allow));
            var signalSecurity = new EventWaitHandleSecurity();
            signalSecurity.AddAccessRule(new EventWaitHandleAccessRule(
                sid, EventWaitHandleRights.FullControl, AccessControlType.Allow));
            bool primary, signalCreated;
            // 先创建激活事件，确保二次启动能在主窗口初始化期间通知它。
            using (var activation = new EventWaitHandle(false, EventResetMode.AutoReset, scope + ".Show",
                out signalCreated, signalSecurity))
            using (var mutex = new Mutex(false, scope, out primary, mutexSecurity))
            {
                if (!primary)
                {
                    activation.Set();
                    return 0;
                }
                using (var flyout = new TrayHost(options, activation))
                    return flyout.Run();
            }
        }
        catch (Exception error)
        {
            if (controlled) Console.Error.WriteLine(error);
            else MessageBox.Show(error.Message, Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    internal static StreamReader OpenInput()
    {
        return new StreamReader(Console.OpenStandardInput(), new UTF8Encoding(false, true));
    }

    internal static StreamWriter OpenOutput()
    {
        return new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true };
    }

    private static object SelfTest(string suite, object input)
    {
        var data = (Dictionary<string, object>)input;
        switch (suite)
        {
            case "visibility":
                var state = new FlyoutVisibility();
                var visible = new List<bool>();
                long now = 0;
                foreach (string action in (IEnumerable)data["events"])
                {
                    now += 10;
                    switch (action)
                    {
                        case "left-click":
                            state.MouseDown();
                            state.MouseRelease(now);
                            break;
                        case "same-click-release":
                        case "duplicate-click-notification":
                            state.MouseRelease(now);
                            break;
                        case "focus-lost-on-tray":
                        case "focus-lost":
                            state.FocusLost(action == "focus-lost-on-tray");
                            break;
                        case "escape":
                            state.Close();
                            break;
                        default:
                            throw new ArgumentException("未知的显隐事件：" + action);
                    }
                    visible.Add(state.Requested);
                }
                return new { visible = visible };
            case "layout":
                var area = (object[])data["work_area"];
                var size = (object[])data["size_dip"];
                var bounds = TrayLayout.Place(Rectangle.FromLTRB((int)area[0], (int)area[1], (int)area[2], (int)area[3]),
                    new Size((int)size[0], (int)size[1]), (int)data["dpi"]);
                return new { bounds = new[] { bounds.Left, bounds.Top, bounds.Right, bounds.Bottom } };
            case "external-links":
                var allowed = new List<bool>();
                foreach (string url in (IEnumerable)data["urls"])
                    allowed.Add(TrayPolicy.AllowsExternal((string)data["origin"], url));
                return new { allowed = allowed };
            case "startup":
                string key = TrayPolicy.StartupKey(true);
                string actionName = (string)data["action"];
                if (actionName == "toggle") TrayPolicy.ToggleStartup(key);
                else if (actionName != "read") throw new ArgumentException("未知的自启操作。");
                return new { enabled = TrayPolicy.StartupEnabled(key) };
            default:
                throw new ArgumentException("未知的自检名称：" + suite);
        }
    }
}

internal sealed class HostOptions
{
    internal int Port;
    internal string RepoRoot;
    internal string Python;
    internal bool Controlled;
    internal bool ForceSolid;
    internal string InstanceSuffix;

    internal static HostOptions Parse(string[] args, bool testStartup)
    {
        var options = new HostOptions { InstanceSuffix = "", Controlled = testStartup };
        for (int index = 0; index < args.Length; index++)
        {
            switch (args[index])
            {
                case "--port":
                    int port;
                    if (++index == args.Length || !int.TryParse(args[index], NumberStyles.None,
                        CultureInfo.InvariantCulture, out port) || port > 65535)
                        throw new ArgumentException("端口必须在 0 至 65535 之间。");
                    options.Port = port;
                    break;
                case "--repo-root":
                    if (++index == args.Length || string.IsNullOrWhiteSpace(args[index]))
                        throw new ArgumentException("请提供仓库根目录的绝对路径。");
                    options.RepoRoot = args[index];
                    break;
                case "--python":
                    if (++index == args.Length || string.IsNullOrWhiteSpace(args[index]))
                        throw new ArgumentException("请提供 Python 解释器路径。");
                    options.Python = args[index];
                    break;
                case "--callbacks-only":
                    options.Controlled = true;
                    break;
                case "--solid":
                    options.ForceSolid = true;
                    break;
                default:
                    throw new ArgumentException("无法识别的参数：" + args[index]);
            }
        }

        if (options.Controlled)
        {
            Guid id;
            if (!Guid.TryParseExact(Environment.GetEnvironmentVariable("QUOTA_TRAY_TEST_INSTANCE"), "N", out id))
                throw new ArgumentException("回调模式需要独立的测试实例标识。");
            options.InstanceSuffix = ".Test." + id.ToString("N");
        }
        return options;
    }
}

internal static class TrayPolicy
{
    internal static string SettingsUrl(string origin)
    {
        return origin + "/?view=settings";
    }

    internal static bool AllowsExternal(string origin, string url)
    {
        return url == SettingsUrl(origin)
            || url == "https://one.google.com/ai/activity"
            || url == "https://gemini.google.com/";
    }

    internal static string StartupKey(bool controlled)
    {
        if (!controlled) return @"Software\Microsoft\Windows\CurrentVersion\Run";

        // 受控入口只能写入专用命名空间下的单层 UUID 子键。
        const string prefix = @"Software\QuotaDashboardTest\";
        string key = Environment.GetEnvironmentVariable("QUOTA_TRAY_TEST_REGISTRY_KEY") ?? "";
        Guid id;
        if (!key.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)
            || !Guid.TryParseExact(key.Substring(prefix.Length), "N", out id))
            throw new ArgumentException("回调模式需要独立的开机自启测试键。");
        return prefix + id.ToString("N");
    }

    private static string StartupCommand
    {
        get { return "\"" + Application.ExecutablePath + "\""; }
    }

    internal static bool StartupEnabled(string keyPath)
    {
        using (var key = Registry.CurrentUser.OpenSubKey(keyPath))
            return key != null && string.Equals(key.GetValue("QuotaDashboard") as string, StartupCommand,
                StringComparison.OrdinalIgnoreCase);
    }

    internal static void ToggleStartup(string keyPath)
    {
        bool enabled = StartupEnabled(keyPath);
        using (var key = Registry.CurrentUser.CreateSubKey(keyPath))
        {
            if (enabled) key.DeleteValue("QuotaDashboard", false);
            else key.SetValue("QuotaDashboard", StartupCommand, RegistryValueKind.String);
        }
    }
}

internal sealed class FlyoutVisibility
{
    private const int DuplicateClickWindow = 250;
    private bool dismissOnRelease;
    private long mouseReleasedAt = -DuplicateClickWindow;
    private long? suppressedReleaseAt;

    internal bool Requested { get; private set; }

    internal void Open() { Requested = true; }
    internal void Close() { Requested = false; }
    internal void Toggle() { Requested = !Requested; }

    internal void FocusLost(bool pressedOnIcon)
    {
        dismissOnRelease = pressedOnIcon;
        suppressedReleaseAt = null;
        Close();
    }

    internal void MouseDown()
    {
        if (suppressedReleaseAt.HasValue) dismissOnRelease = false;
        suppressedReleaseAt = null;
        mouseReleasedAt = -DuplicateClickWindow;
    }

    internal void MouseRelease(long now)
    {
        // Shell 可能同时发出 WM_LBUTTONUP 和 NIN_SELECT，且顺序可变。
        if (!dismissOnRelease && now - mouseReleasedAt < DuplicateClickWindow) return;
        mouseReleasedAt = now;
        if (!dismissOnRelease) Toggle();
        dismissOnRelease = false;
        suppressedReleaseAt = null;
    }

    internal void SampleButton(bool pressed, long now)
    {
        if (!dismissOnRelease || pressed) return;
        if (!suppressedReleaseAt.HasValue) suppressedReleaseAt = now;
        else if (now - suppressedReleaseAt.Value >= DuplicateClickWindow) dismissOnRelease = false;
    }
}

internal static class TrayLayout
{
    internal static Rectangle Place(Rectangle work, Size sizeDip, int dpi)
    {
        int margin = 12 * dpi / 96;
        int horizontalMargin = Math.Min(margin, (work.Width - 1) / 2);
        int verticalMargin = Math.Min(margin, (work.Height - 1) / 2);
        int width = Math.Min(sizeDip.Width * dpi / 96, work.Width - 2 * horizontalMargin);
        int height = Math.Min(sizeDip.Height * dpi / 96, work.Height - 2 * verticalMargin);
        return new Rectangle(work.Right - horizontalMargin - width, work.Bottom - verticalMargin - height,
            width, height);
    }
}
