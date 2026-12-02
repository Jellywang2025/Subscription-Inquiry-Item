using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Threading.Tasks;

internal sealed partial class TrayHost
{
    private async Task RunControlledAsync()
    {
        using (var input = Program.OpenInput())
        using (var output = Program.OpenOutput())
        {
            while (!closing)
            {
                try
                {
                    string line = await Task.Run(() => input.ReadLine());
                    if (line == null) break;
                    var request = Program.Json.Deserialize<Dictionary<string, object>>(line);
                    object reply = await DispatchCallbackAsync(request);
                    output.WriteLine(Program.Json.Serialize(reply));
                }
                catch (Exception error)
                {
                    try
                    {
                        Stop();
                        Console.Error.WriteLine(error);
                        output.WriteLine(Program.Json.Serialize(new { error = error.Message, tray_ready = false }));
                    }
                    finally { Finish(1); }
                    return;
                }
            }
        }
        if (!closing) Finish(0);
    }

    private async Task<object> DispatchCallbackAsync(Dictionary<string, object> request)
    {
        string action = (string)request["action"];
        if (action == "start")
        {
            if (started) throw new InvalidOperationException("该实例已经启动。");
            object hold;
            holdReady = request.TryGetValue("hold_ready", out hold) && Equals(hold, true);
            await StartAsync();
            return new
            {
                console_window = NativeMethods.GetConsoleWindow().ToInt64(),
                tray_registered = registered,
                tray_registrations = registrations,
                port = backend.Port,
                backend_pid = backend.Pid,
                backend_identity = backend.Identity,
                window_handle = Handle.ToInt64(),
                webview_url = webview.Source,
                tray_ready = ready && !holdReady
            };
        }
        if (!started) throw new InvalidOperationException("请先启动回调宿主。");

        switch (action)
        {
            case "release-ready":
                holdReady = false;
                RenderVisibility();
                break;
            case "left-click":
                SendTrayNotification(NativeMethods.WmLButtonDown);
                SendTrayNotification(NativeMethods.WmLButtonUp);
                break;
            case "focus-lost":
                NativeMethods.SendMessage(Handle, NativeMethods.WmActivate, IntPtr.Zero, IntPtr.Zero);
                break;
            case "escape":
                if (request.ContainsKey("source") && Equals(request["source"], "webview"))
                {
                    QueueEscape();
                    // 等 UI 消息队列处理与 AcceleratorKeyPressed 相同的收起动作。
                    var handled = new TaskCompletionSource<bool>();
                    BeginInvoke(new Action(() => handled.SetResult(true)));
                    await handled.Task;
                }
                else Escape();
                break;
            case "settings-change":
                controlledDark = Equals(request["theme"], "dark");
                controlledTransparency = (bool)request["transparency"];
                IntPtr setting = Marshal.StringToHGlobalUni("ImmersiveColorSet");
                try { NativeMethods.SendMessage(Handle, NativeMethods.WmSettingChange, IntPtr.Zero, setting); }
                finally { Marshal.FreeHGlobal(setting); }
                string appliedTheme = await themeUpdate;
                return new { webview_theme = appliedTheme, backdrop = backdrop, surface_color = surfaceColor };
            case "open-external":
                string opened = await webview.ProbeExternalAsync((string)request["url"]);
                return new { browser_url = opened, webview_url = webview.Source };
            case "navigate":
                await webview.ProbeNavigationAsync((string)request["url"]);
                return new { webview_url = webview.Source };
            case "new-window":
                return new { blocked = await webview.ProbePopupAsync((string)request["url"]) };
            case "right-click":
                Escape();
                return new { items = MenuItems, startup_checked = TrayPolicy.StartupEnabled(registryKey) };
            case "menu":
                object item;
                int index = request.TryGetValue("item", out item) ? Array.IndexOf(MenuItems, item as string) : -1;
                if (index < 0) return new { error = "未知的托盘菜单项。" };
                return await RunMenuAsync(index + 1);
            case "taskbar-created":
                NativeMethods.SendMessage(Handle, (int)taskbarCreated, IntPtr.Zero, IntPtr.Zero);
                return new { tray_registered = registered, tray_registrations = registrations };
            case "state":
                ApplyActivation();
                break;
            case "tray-content":
                return await webview.ReadTrayContentAsync();
            default:
                throw new ArgumentException("未知的回调操作：" + action);
        }
        return new { visible = Visible };
    }

    private void SendTrayNotification(int code)
    {
        int message = (NativeMethods.IconId << 16) | code;
        NativeMethods.SendMessage(Handle, NativeMethods.TrayCallback, IntPtr.Zero, new IntPtr(message));
    }
}
