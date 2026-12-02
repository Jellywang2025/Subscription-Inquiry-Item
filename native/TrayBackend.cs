using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Text;
using System.Threading.Tasks;

internal sealed class TrayBackend : IDisposable
{
    private BackendProcess child;
    private Process listener;
    internal int Port { get; private set; }
    internal int Pid { get; private set; }
    internal string Identity { get; private set; }
    internal bool HasExited { get { return listener != null && listener.HasExited; } }
    internal string Origin { get { return "http://127.0.0.1:" + Port.ToString(CultureInfo.InvariantCulture); } }

    internal async Task StartAsync(HostOptions options)
    {
        var settings = new Lazy<Dictionary<string, object>>(ReadRuntimeSettings);
        string root = FindProject(options.RepoRoot, settings);
        string python = FindPython(options.Python, root, settings);

        string arguments = "-B -E -X utf8 -m quota_dashboard --tray-backend --port "
            + options.Port.ToString(CultureInfo.InvariantCulture);
        child = new BackendProcess(python, arguments, root);
        var errors = DrainErrorsAsync(child.Errors);
        child.Input.WriteLine("start");

        var line = ReadHandoffAsync(child.Output);
        if (await Task.WhenAny(line, Task.Delay(TimeSpan.FromSeconds(12))) != line)
            throw new TimeoutException("等待 Python 服务报告启动身份超时。");
        string handoff = await line;
        if (handoff == null)
        {
            string detail = await Task.WhenAny(errors, Task.Delay(200)) == errors ? await errors : "";
            throw new InvalidOperationException("Python 服务无法启动。请检查 Python 3.12+ 和本机端口。"
                + (detail.Length == 0 ? "" : Environment.NewLine + detail));
        }

        var record = Program.Json.Deserialize<Dictionary<string, object>>(handoff);
        Port = (int)record["port"];
        Pid = (int)record["pid"];
        Identity = (string)record["identity"];
        Guid instance;
        if (Port <= 0 || Port > 65535 || (options.Port != 0 && Port != options.Port)
            || Pid <= 0 || !Guid.TryParseExact(Identity, "N", out instance))
            throw new InvalidOperationException("Python 服务报告的启动身份无效。");

        // Windows venv 启动器可能另起解释器，回执 PID 也必须属于本次启动的 Job。
        listener = Pid == child.Process.Id ? child.Process : Process.GetProcessById(Pid);
        if (!child.Owns(listener)) throw new InvalidOperationException("Python 监听进程不属于当前宿主。");
        string body = await Task.Run(() =>
        {
            var request = LocalRequest("/api/health");
            using (var response = (HttpWebResponse)request.GetResponse())
            using (var stream = new StreamReader(response.GetResponseStream()))
            {
                var buffer = new char[4096];
                int count = stream.ReadBlock(buffer, 0, buffer.Length);
                return new string(buffer, 0, count);
            }
        });
        var health = Program.Json.Deserialize<Dictionary<string, object>>(body);
        if (HasExited || !Equals(health["service"], "quota-dashboard") || !Equals(health["status"], "ok")
            || !Equals(health["port"], Port) || !Equals(health["pid"], Pid)
            || !Equals(health["identity"], Identity))
            throw new InvalidOperationException("本机端口的健康响应与托管 Python 服务身份不一致。");
    }

    private static async Task<string> ReadHandoffAsync(StreamReader reader)
    {
        try { return await reader.ReadLineAsync().ConfigureAwait(false); }
        catch (IOException) { return null; }
        catch (ObjectDisposedException) { return null; }
    }

    private static async Task<string> DrainErrorsAsync(StreamReader reader)
    {
        var prefix = new StringBuilder();
        var buffer = new char[1024];
        try
        {
            int count;
            while ((count = await reader.ReadAsync(buffer, 0, buffer.Length).ConfigureAwait(false)) != 0)
            {
                // 持续排空 HTTP 日志管道，仅保留一小段错误供启动失败诊断。
                prefix.Append(buffer, 0, Math.Min(count, 2048 - prefix.Length));
            }
        }
        catch (IOException) { }
        catch (ObjectDisposedException) { }
        return prefix.ToString().Trim();
    }

    private HttpWebRequest LocalRequest(string path)
    {
        var request = (HttpWebRequest)WebRequest.Create(Origin + path);
        request.Proxy = null;
        request.AllowAutoRedirect = false;
        request.Timeout = 2500;
        request.ReadWriteTimeout = 2500;
        return request;
    }

    private static string FindPython(string explicitPath, string root, Lazy<Dictionary<string, object>> settings)
    {
        string configured = explicitPath ?? Environment.GetEnvironmentVariable("QUOTA_TRAY_PYTHON");
        if (!string.IsNullOrWhiteSpace(configured))
        {
            string path = ExistingFile(configured);
            if (path != null) return path;
            throw new FileNotFoundException("--python 或 QUOTA_TRAY_PYTHON 必须指向现有 Python 解释器的绝对路径。");
        }

        string python = ExistingFile(Path.Combine(root, ".venv", "Scripts", "python.exe"));
        if (python != null) return python;
        python = ExistingFile(RuntimePath(settings.Value, "python_executable"));
        if (python != null) return python;

        string current = Environment.CurrentDirectory.TrimEnd('\\', '/');
        foreach (string entry in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator))
        {
            string directory = BackendProcess.NormalizeAbsolutePath(entry.Trim().Trim('"'));
            if (directory == null || string.Equals(directory.TrimEnd('\\', '/'), current, StringComparison.OrdinalIgnoreCase))
                continue;
            python = ExistingFile(Path.Combine(directory, "python.exe"));
            if (python != null) return python;
        }
        throw new FileNotFoundException("找不到 Python 解释器的有效绝对路径。请安装 Python 3.12+，或通过 --python 指定解释器。");
    }

    private static string ExistingFile(string path)
    {
        string absolutePath = BackendProcess.NormalizeAbsolutePath(path);
        return File.Exists(absolutePath) ? absolutePath : null;
    }

    private static string FindProject(string explicitRoot, Lazy<Dictionary<string, object>> settings)
    {
        string configuredRoot = explicitRoot ?? Environment.GetEnvironmentVariable("QUOTA_TRAY_REPO_ROOT");
        if (!string.IsNullOrWhiteSpace(configuredRoot))
        {
            string project = BackendProcess.NormalizeAbsolutePath(configuredRoot);
            if (project != null && ContainsProject(project)) return project;
            throw new DirectoryNotFoundException("指定的仓库根目录必须为绝对路径，且包含 quota_dashboard/__main__.py。");
        }

        string executableDirectory = AppDomain.CurrentDomain.BaseDirectory;
        for (var directory = new DirectoryInfo(executableDirectory); directory != null; directory = directory.Parent)
            if (ContainsProject(directory.FullName)) return directory.FullName;

        string runtimeRoot = BackendProcess.NormalizeAbsolutePath(RuntimePath(settings.Value, "repo_root"));
        if (runtimeRoot != null && ContainsProject(runtimeRoot)) return runtimeRoot;

        string current = Environment.CurrentDirectory;
        if (ContainsProject(current)) return current;

        throw new DirectoryNotFoundException("找不到 quota_dashboard。请重新构建以生成有效的 QuotaTray.runtime.json。");
    }

    private static bool ContainsProject(string root)
    {
        return File.Exists(Path.Combine(root, "quota_dashboard", "__main__.py"));
    }

    private static Dictionary<string, object> ReadRuntimeSettings()
    {
        string config = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "QuotaTray.runtime.json");
        try { return Program.Json.Deserialize<Dictionary<string, object>>(File.ReadAllText(config)); }
        catch (IOException) { return null; }
        catch (UnauthorizedAccessException) { return null; }
        catch (ArgumentException) { return null; }
        catch (InvalidOperationException) { return null; }
    }

    private static string RuntimePath(Dictionary<string, object> settings, string key)
    {
        object value;
        return settings != null && settings.TryGetValue(key, out value) ? value as string : null;
    }

    public void Dispose()
    {
        if (child == null) return;
        try
        {
            // 管道关闭通知后端先停 HTTP 再停止调度，超时才终止拥有的进程。
            child.Input.Close();
        }
        catch (IOException)
        {
            // 启动失败或后端自行退出后，管道可能已经断开。
        }

        try
        {
            if (child.Process.WaitForExit(6500)) return;
            child.Kill();
            if (!child.Process.WaitForExit(1500)) throw new TimeoutException("托管 Python 进程未能退出。");
        }
        finally
        {
            if (listener != null && listener != child.Process) listener.Dispose();
            child.Dispose();
            listener = null;
            child = null;
        }
    }
}
