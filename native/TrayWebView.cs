using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using Microsoft.Web.WebView2.Core;

internal sealed class TrayWebView : IDisposable
{
    private CoreWebView2Controller controller;
    private readonly string url;
    private readonly Action escape;
    private readonly Func<string, string> openExternal;
    private readonly Action<string> failed;
    private readonly TaskCompletionSource<bool> ready = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
    private TaskCompletionSource<string> externalReply;
    private TaskCompletionSource<bool> navigationReply;
    private TaskCompletionSource<bool> popupReply;
    private TaskCompletionSource<int> refreshReply;
    private string refreshId;
    private bool disposed;

    internal TrayWebView(string origin, Action escape, Func<string, string> openExternal, Action<string> failed)
    {
        url = origin + "/tray";
        this.escape = escape;
        this.openExternal = openExternal;
        this.failed = failed;
    }

    internal string Source { get { return controller == null ? null : controller.CoreWebView2.Source; } }

    private CoreWebView2 ActiveView
    {
        get
        {
            if (controller == null) throw new InvalidOperationException("WebView2 控制器尚未就绪。");
            return controller.CoreWebView2;
        }
    }

    internal async Task StartAsync(IntPtr hwnd, Rectangle bounds, bool controlled)
    {
        string profile = Environment.GetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER");
        if (string.IsNullOrWhiteSpace(profile))
        {
            if (controlled) throw new ArgumentException("回调模式需要独立的 WebView2 数据目录。");
            profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "QuotaDashboard", "WebView2");
        }
        var environment = await CoreWebView2Environment.CreateAsync(null, profile,
            new CoreWebView2EnvironmentOptions("--no-proxy-server"));
        if (disposed) return;
        const string minimumRuntime = "137.0.3296.44";
        if (CoreWebView2Environment.CompareBrowserVersions(environment.BrowserVersionString, minimumRuntime) < 0)
            throw new InvalidOperationException("需要 WebView2 Evergreen Runtime " + minimumRuntime + " 或更新版本。");
        var options = environment.CreateCoreWebView2ControllerOptions();
        options.DefaultBackgroundColor = Color.Transparent;
        var created = await environment.CreateCoreWebView2ControllerAsync(hwnd, options);
        if (disposed)
        {
            created.Close();
            return;
        }

        controller = created;
        controller.DefaultBackgroundColor = Color.Transparent;
        controller.Bounds = bounds;
        controller.IsVisible = false;
        var view = controller.CoreWebView2;
        view.Settings.AreDevToolsEnabled = false;
        view.Settings.AreDefaultContextMenusEnabled = false;
        view.Settings.AreBrowserAcceleratorKeysEnabled = false;
        view.Settings.AreHostObjectsAllowed = false;
        view.Settings.IsStatusBarEnabled = false;
        view.Settings.IsZoomControlEnabled = false;
        view.Settings.IsBuiltInErrorPageEnabled = false;
        view.NavigationStarting += NavigationStarting;
        view.FrameNavigationStarting += (sender, args) => args.Cancel = true;
        view.NewWindowRequested += NewWindowRequested;
        view.PermissionRequested += (sender, args) => args.State = CoreWebView2PermissionState.Deny;
        view.DownloadStarting += (sender, args) => { args.Handled = true; args.Cancel = true; };
        view.WebMessageReceived += OnMessage;
        view.NavigationCompleted += NavigationCompleted;
        view.ProcessFailed += (sender, args) => ReportFailure("WebView2 进程异常：" + args.ProcessFailedKind);
        controller.AcceleratorKeyPressed += OnAccelerator;
        view.Navigate(url);
        await WithTimeout(ready.Task, "等待托盘页面首帧就绪超时。", 16);
    }

    private void NavigationStarting(object sender, CoreWebView2NavigationStartingEventArgs args)
    {
        args.Cancel = args.Uri != url || args.IsRedirected;
        if (navigationReply != null) navigationReply.TrySetResult(args.Cancel);
    }

    private void NewWindowRequested(object sender, CoreWebView2NewWindowRequestedEventArgs args)
    {
        args.Handled = true;
        if (popupReply != null) popupReply.TrySetResult(args.Handled);
    }

    private void NavigationCompleted(object sender, CoreWebView2NavigationCompletedEventArgs args)
    {
        if (args.IsSuccess || args.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
        ReportFailure("无法加载托盘页面：" + args.WebErrorStatus);
    }

    private void ReportFailure(string message)
    {
        if (!ready.TrySetException(new InvalidOperationException(message))) failed(message);
    }

    private void OnAccelerator(object sender, CoreWebView2AcceleratorKeyPressedEventArgs args)
    {
        if (args.VirtualKey != 27) return;
        args.Handled = true;
        if (args.KeyEventKind == CoreWebView2KeyEventKind.KeyDown) escape();
    }

    private void OnMessage(object sender, CoreWebView2WebMessageReceivedEventArgs args)
    {
        if (args.Source != url) return;
        Dictionary<string, object> message;
        try { message = Program.Json.Deserialize<Dictionary<string, object>>(args.WebMessageAsJson); }
        catch (ArgumentException) { return; }
        catch (InvalidOperationException) { return; }

        object action, target;
        if (message == null || !message.TryGetValue("type", out action)) return;
        if (Equals(action, "ready")) ready.TrySetResult(true);
        object id, status;
        if (Equals(action, "refresh-complete") && refreshReply != null
            && message.TryGetValue("id", out id) && Equals(id, refreshId)
            && message.TryGetValue("status", out status) && status is int)
            refreshReply.TrySetResult((int)status);
        if (Equals(action, "openExternal") && message.TryGetValue("url", out target))
        {
            string opened = openExternal(target as string);
            if (externalReply != null) externalReply.TrySetResult(opened);
        }
    }

    internal async Task<string> ApplyThemeAsync(string theme, bool acrylic)
    {
        if (controller == null || ready.Task.Status != TaskStatus.RanToCompletion) return null;
        string script = "document.documentElement.dataset.theme = " + Program.Json.Serialize(theme)
            + "; document.documentElement.dataset.backdrop = '" + (acrylic ? "acrylic" : "solid")
            + "'; document.documentElement.dataset.theme";
        return Program.Json.Deserialize<string>(await controller.CoreWebView2.ExecuteScriptAsync(script));
    }

    internal void Resize(Rectangle bounds)
    {
        if (controller != null) controller.Bounds = bounds;
    }

    internal void Show(bool visible)
    {
        if (controller != null) controller.IsVisible = visible;
    }

    internal void Focus()
    {
        if (controller != null) controller.MoveFocus(CoreWebView2MoveFocusReason.Programmatic);
    }

    internal Task ReloadCacheAsync()
    {
        return ActiveView.ExecuteScriptAsync("void reloadCache(true);");
    }

    internal async Task<int> RefreshAsync()
    {
        if (refreshReply != null) return await refreshReply.Task;
        var reply = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
        refreshReply = reply;
        refreshId = Guid.NewGuid().ToString("N");
        try
        {
            try
            {
                ActiveView.PostWebMessageAsJson(Program.Json.Serialize(new { type = "refresh", id = refreshId }));
                return await WithTimeout(reply.Task, "WebView2 未回报刷新结果。", 45);
            }
            catch (Exception error) { Debug.WriteLine(error); }

            if (!disposed)
            {
                try
                {
                    await WithTimeout(ActiveView.ExecuteScriptAsync("showRefreshFailure();"), "无法显示页内刷新提示。", 2);
                }
                catch (Exception noticeError) { Debug.WriteLine(noticeError); }
            }
            return 0;
        }
        finally
        {
            // 失败或关闭时也释放同时等待本次刷新的菜单调用方。
            reply.TrySetResult(0);
            refreshReply = null;
            refreshId = null;
        }
    }

    internal async Task<object> ReadTrayContentAsync()
    {
        const string script = "({ cards: document.getElementById('cards').innerText, "
            + "notice: document.getElementById('refresh-notice').innerText, "
            + "noticeVisible: !document.getElementById('refresh-notice').hidden, documentStart: performance.timeOrigin, "
            + "refreshRequests: performance.getEntriesByName(location.origin + '/api/refresh', 'resource').length })";
        return Program.Json.DeserializeObject(await ActiveView.ExecuteScriptAsync(script))
            ?? new { error = "托盘页面内容尚未就绪。" };
    }

    internal async Task<string> ProbeExternalAsync(string target)
    {
        externalReply = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            string message = Program.Json.Serialize(new { type = "openExternal", url = target });
            await ActiveView.ExecuteScriptAsync("window.chrome.webview.postMessage(" + message + ")");
            return await WithTimeout(externalReply.Task, "WebView2 未收到外链回调。", 5);
        }
        finally { externalReply = null; }
    }

    internal async Task ProbeNavigationAsync(string target)
    {
        navigationReply = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            ActiveView.Navigate(target);
            await WithTimeout(navigationReply.Task, "WebView2 未收到导航回调。", 5);
        }
        finally { navigationReply = null; }
    }

    internal async Task<bool> ProbePopupAsync(string target)
    {
        popupReply = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        try
        {
            await ActiveView.ExecuteScriptAsync("window.open(" + Program.Json.Serialize(target) + ")");
            return await WithTimeout(popupReply.Task, "WebView2 未收到弹窗回调。", 5);
        }
        finally { popupReply = null; }
    }

    private static async Task<T> WithTimeout<T>(Task<T> task, string message, int seconds)
    {
        if (await Task.WhenAny(task, Task.Delay(TimeSpan.FromSeconds(seconds))) != task)
            throw new TimeoutException(message);
        return await task;
    }

    public void Dispose()
    {
        disposed = true;
        ready.TrySetCanceled();
        if (externalReply != null) externalReply.TrySetCanceled();
        if (navigationReply != null) navigationReply.TrySetCanceled();
        if (popupReply != null) popupReply.TrySetCanceled();
        if (refreshReply != null) refreshReply.TrySetResult(0);
        if (controller == null) return;
        controller.Close();
        controller = null;
    }
}
