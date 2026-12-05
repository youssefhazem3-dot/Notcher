$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$wvDir = Join-Path $root "webview2"
$coreDll = Join-Path $wvDir "Microsoft.Web.WebView2.Core.dll"
$wfDll = Join-Path $wvDir "Microsoft.Web.WebView2.WinForms.dll"

if (-not (Test-Path $coreDll) -or -not (Test-Path $wfDll)) {
    Write-Output "Downloading Microsoft.Web.WebView2 NuGet wrapper DLLs..."
    $tmp = Join-Path $env:TEMP "wv2_pkg"
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $tmp, $wvDir | Out-Null
    $nupkg = Join-Path $tmp "wv2.zip"
    curl.exe -L --fail --silent --show-error -o $nupkg "https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/1.0.2903.40"
    Expand-Archive -Path $nupkg -DestinationPath $tmp -Force
    Copy-Item "$tmp\lib\net462\Microsoft.Web.WebView2.Core.dll" $wvDir -Force
    Copy-Item "$tmp\lib\net462\Microsoft.Web.WebView2.WinForms.dll" $wvDir -Force
    Copy-Item "$tmp\runtimes\win-x64\native\WebView2Loader.dll" $wvDir -Force
    Remove-Item $tmp -Recurse -Force
}

$srcPath = Join-Path $env:TEMP "NotcherDesktopHost.cs"
@'
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class NativeWin32
{
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern bool SetDllDirectory(string lpPathName);

    [DllImport("dwmapi.dll")]
    public static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    [DllImport("user32.dll")]
    public static extern bool SetProcessDPIAware();

    public static void EnableDarkTitleBar(IntPtr hwnd)
    {
        try
        {
            int useDark = 1;
            // DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win11 / Win10 20H1+), fallback 19
            if (DwmSetWindowAttribute(hwnd, 20, ref useDark, sizeof(int)) != 0)
            {
                DwmSetWindowAttribute(hwnd, 19, ref useDark, sizeof(int));
            }
        }
        catch { }
    }
}

internal sealed class NotcherForm : Form
{
    private readonly string _baseDir;
    private readonly int _port;
    private readonly Process _serverProc;
    private readonly WebView2 _webView;
    private readonly Label _loadingLabel;

    public NotcherForm(string baseDir, int port, Process serverProc)
    {
        _baseDir = baseDir;
        _port = port;
        _serverProc = serverProc;

        Text = "Notcher — Novel Video Studio";
        Width = 1380;
        Height = 860;
        MinimumSize = new Size(1060, 680);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(14, 14, 16);

        try
        {
            string icoPath = Path.Combine(baseDir, "assets", "notcher.ico");
            if (File.Exists(icoPath))
            {
                Icon = new Icon(icoPath);
            }
            else
            {
                Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            }
        }
        catch { }

        _loadingLabel = new Label
        {
            Text = "Starting Notcher Studio...",
            ForeColor = Color.FromArgb(245, 158, 11),
            BackColor = Color.FromArgb(14, 14, 16),
            Font = new Font("Segoe UI", 12f, FontStyle.Bold),
            Dock = DockStyle.Fill,
            TextAlign = ContentAlignment.MiddleCenter
        };
        Controls.Add(_loadingLabel);

        _webView = new WebView2
        {
            Dock = DockStyle.Fill,
            Visible = false,
            DefaultBackgroundColor = Color.FromArgb(14, 14, 16)
        };
        Controls.Add(_webView);

        HandleCreated += (s, e) => NativeWin32.EnableDarkTitleBar(Handle);
        Shown += async (s, e) => await InitAsync();
        FormClosed += (s, e) => StopServer();
    }

    private async Task InitAsync()
    {
        try
        {
            string userData = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Notcher",
                "WebView2Profile"
            );
            Directory.CreateDirectory(userData);

            var envTask = CoreWebView2Environment.CreateAsync(null, userData);
            var serverReadyTask = WaitForServerAsync(_port, 25000);

            var env = await envTask;
            await _webView.EnsureCoreWebView2Async(env);

            _webView.CoreWebView2.Settings.AreDevToolsEnabled = false;
            _webView.CoreWebView2.Settings.IsStatusBarEnabled = false;
            _webView.CoreWebView2.Settings.IsZoomControlEnabled = false;
            _webView.CoreWebView2.Settings.AreDefaultContextMenusEnabled = true;

            bool ready = await serverReadyTask;
            if (!ready)
            {
                MessageBox.Show(
                    "Notcher's local backend took too long to start. Check notcher.log in the Notcher folder.",
                    "Notcher",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                Close();
                return;
            }

            _webView.Source = new Uri("http://127.0.0.1:" + _port + "/");
            _webView.Visible = true;
            _loadingLabel.Visible = false;
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Could not initialize Notcher window:\n" + ex.Message,
                "Notcher",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            Close();
        }
    }

    private static async Task<bool> WaitForServerAsync(int port, int timeoutMs)
    {
        var sw = Stopwatch.StartNew();
        while (sw.ElapsedMilliseconds < timeoutMs)
        {
            try
            {
                using (var client = new TcpClient())
                {
                    var connectTask = client.ConnectAsync("127.0.0.1", port);
                    if (await Task.WhenAny(connectTask, Task.Delay(250)) == connectTask && client.Connected)
                    {
                        return true;
                    }
                }
            }
            catch { }
            await Task.Delay(120);
        }
        return false;
    }

    private void StopServer()
    {
        try
        {
            if (_serverProc != null && !_serverProc.HasExited)
            {
                _serverProc.Kill();
            }
        }
        catch { }
    }
}

internal static class NotcherApp
{
    private static string _wvDir;

    [STAThread]
    private static void Main()
    {
        NativeWin32.SetProcessDPIAware();
        NativeWin32.SetCurrentProcessExplicitAppUserModelID("Notcher.Studio.Desktop");

        string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        _wvDir = Path.Combine(baseDir, "webview2");
        if (Directory.Exists(_wvDir))
        {
            NativeWin32.SetDllDirectory(_wvDir);
        }

        AppDomain.CurrentDomain.AssemblyResolve += (sender, args) =>
        {
            string name = new AssemblyName(args.Name).Name + ".dll";
            string candidate = Path.Combine(_wvDir, name);
            return File.Exists(candidate) ? Assembly.LoadFrom(candidate) : null;
        };

        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);

        string embedPy = Path.Combine(baseDir, "python_embed", "pythonw.exe");
        string venvPy = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
        string batPath = Path.Combine(baseDir, "Notcher.bat");

        string pythonExe = null;
        if (File.Exists(embedPy)) pythonExe = embedPy;
        else if (File.Exists(venvPy)) pythonExe = venvPy;

        if (pythonExe == null)
        {
            if (File.Exists(batPath))
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = batPath,
                    WorkingDirectory = baseDir,
                    UseShellExecute = true
                });
                return;
            }
            MessageBox.Show(
                "Notcher Python runtime not found in:\n" + baseDir,
                "Notcher",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return;
        }

        int port = FindFreePort(8765);
        Process serverProc = Process.Start(new ProcessStartInfo
        {
            FileName = pythonExe,
            Arguments = "-m backend.main --port " + port,
            WorkingDirectory = baseDir,
            UseShellExecute = false,
            CreateNoWindow = true
        });

        RunHostWindow(baseDir, port, serverProc);
    }

    // Separate method so WebView2 types resolve AFTER AssemblyResolve is hooked
    private static void RunHostWindow(string baseDir, int port, Process serverProc)
    {
        using (var form = new NotcherForm(baseDir, port, serverProc))
        {
            Application.Run(form);
        }
    }

    private static int FindFreePort(int preferred)
    {
        for (int p = preferred; p < preferred + 30; p++)
        {
            try
            {
                var l = new TcpListener(IPAddress.Loopback, p);
                l.Start();
                l.Stop();
                return p;
            }
            catch { }
        }
        var any = new TcpListener(IPAddress.Loopback, 0);
        any.Start();
        int free = ((IPEndPoint)any.LocalEndpoint).Port;
        any.Stop();
        return free;
    }
}
'@ | Set-Content -Path $srcPath -Encoding UTF8

$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$icoPath = Join-Path $root "assets\notcher.ico"
$outExe = Join-Path $root "Notcher.exe"

& $csc /nologo /target:winexe /platform:x64 /optimize+ `
    /win32icon:$icoPath `
    /reference:System.dll `
    /reference:System.Drawing.dll `
    /reference:System.Windows.Forms.dll `
    /reference:$coreDll `
    /reference:$wfDll `
    /out:$outExe `
    $srcPath

Remove-Item $srcPath -Force
Write-Output "Built native WebView2 desktop host: $outExe ($((Get-Item $outExe).Length) bytes)"
