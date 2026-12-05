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
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class NativeWin32
{
    public const int WM_GETMINMAXINFO = 0x0024;
    public const int WM_NCCALCSIZE = 0x0083;
    public const int WM_NCHITTEST = 0x0084;
    public const int WM_NCLBUTTONDOWN = 0x00A1;
    public const int SM_CXFRAME = 32;
    public const int SM_CYFRAME = 33;
    public const int SM_CXPADDEDBORDER = 92;
    public const int HTCAPTION = 2;
    public const int HTLEFT = 10;
    public const int HTRIGHT = 11;
    public const int HTTOP = 12;
    public const int HTTOPLEFT = 13;
    public const int HTTOPRIGHT = 14;
    public const int HTBOTTOM = 15;
    public const int HTBOTTOMLEFT = 16;
    public const int HTBOTTOMRIGHT = 17;

    [StructLayout(LayoutKind.Sequential)]
    public struct POINT
    {
        public int X, Y;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct MINMAXINFO
    {
        public POINT ptReserved;
        public POINT ptMaxSize;
        public POINT ptMaxPosition;
        public POINT ptMinTrackSize;
        public POINT ptMaxTrackSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct MARGINS
    {
        public int Left, Right, Top, Bottom;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct RECT
    {
        public int Left, Top, Right, Bottom;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct NCCALCSIZE_PARAMS
    {
        public RECT rgrc0;
        public RECT rgrc1;
        public RECT rgrc2;
        public IntPtr lppos;
    }

    [DllImport("shell32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern bool SetDllDirectory(string lpPathName);

    [DllImport("dwmapi.dll")]
    public static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    [DllImport("dwmapi.dll")]
    public static extern int DwmExtendFrameIntoClientArea(IntPtr hwnd, ref MARGINS margins);

    [DllImport("user32.dll")]
    public static extern bool SetProcessDPIAware();

    [DllImport("user32.dll")]
    public static extern int GetSystemMetrics(int nIndex);

    [DllImport("user32.dll")]
    public static extern bool ReleaseCapture();

    [DllImport("user32.dll")]
    public static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);

    public static void ApplyWin11Chrome(IntPtr hwnd)
    {
        try
        {
            int useDark = 1;
            DwmSetWindowAttribute(hwnd, 20, ref useDark, sizeof(int));
            // DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
            int round = 2;
            DwmSetWindowAttribute(hwnd, 33, ref round, sizeof(int));
            // DWMWA_BORDER_COLOR = 34 (COLORREF 0x00BBGGRR -> #32323A crisp subtle rim)
            int borderColor = 0x003A3232;
            DwmSetWindowAttribute(hwnd, 34, ref borderColor, sizeof(int));
            // Extend 1px top sheet so Win11 draws native soft drop shadow + outer border cleanly
            var margins = new MARGINS { Left = 0, Right = 0, Top = 1, Bottom = 0 };
            DwmExtendFrameIntoClientArea(hwnd, ref margins);
        }
        catch { }
    }
}

internal sealed class NotcherForm : Form
{
    private readonly int _port;
    private readonly Process _serverProc;
    private readonly WebView2 _webView;
    private readonly Label _loadingLabel;
    private const int RESIZE_BORDER = 7;

    public NotcherForm(string baseDir, int port, Process serverProc)
    {
        _port = port;
        _serverProc = serverProc;

        Text = "Notcher";
        Width = 1380;
        Height = 860;
        MinimumSize = new Size(860, 560);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(14, 14, 16);
        FormBorderStyle = FormBorderStyle.Sizable;
        Padding = new Padding(0, 4, 0, 0);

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
            Text = "Starting Notcher...",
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

        HandleCreated += (s, e) => NativeWin32.ApplyWin11Chrome(Handle);
        Shown += async (s, e) => await InitAsync();
        SizeChanged += (s, e) => NotifyWindowState();
        FormClosed += (s, e) => StopServer();
    }

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == NativeWin32.WM_GETMINMAXINFO)
        {
            base.WndProc(ref m);
            var mmi = (NativeWin32.MINMAXINFO)Marshal.PtrToStructure(m.LParam, typeof(NativeWin32.MINMAXINFO));
            Screen scr = Screen.FromHandle(Handle);
            Rectangle wa = scr.WorkingArea;
            Rectangle mon = scr.Bounds;
            mmi.ptMaxPosition.X = Math.Abs(wa.Left - mon.Left);
            mmi.ptMaxPosition.Y = Math.Abs(wa.Top - mon.Top);
            mmi.ptMaxSize.X = wa.Width;
            mmi.ptMaxSize.Y = wa.Height;
            Marshal.StructureToPtr(mmi, m.LParam, true);
            m.Result = IntPtr.Zero;
            return;
        }

        if (m.Msg == NativeWin32.WM_NCCALCSIZE && m.WParam != IntPtr.Zero)
        {
            var nccsp = (NativeWin32.NCCALCSIZE_PARAMS)Marshal.PtrToStructure(
                m.LParam,
                typeof(NativeWin32.NCCALCSIZE_PARAMS)
            );
            if (WindowState == FormWindowState.Maximized)
            {
                Rectangle wa = Screen.FromHandle(Handle).WorkingArea;
                nccsp.rgrc0.Left = wa.Left;
                nccsp.rgrc0.Top = wa.Top;
                nccsp.rgrc0.Right = wa.Right;
                nccsp.rgrc0.Bottom = wa.Bottom;
            }
            else
            {
                // Preserve Win11 native invisible Left/Right/Bottom resize frame so nothing gets clipped!
                int pad = NativeWin32.GetSystemMetrics(NativeWin32.SM_CXPADDEDBORDER);
                int bx = NativeWin32.GetSystemMetrics(NativeWin32.SM_CXFRAME) + pad;
                int by = NativeWin32.GetSystemMetrics(NativeWin32.SM_CYFRAME) + pad;
                nccsp.rgrc0.Left += bx;
                nccsp.rgrc0.Right -= bx;
                nccsp.rgrc0.Bottom -= by;
                // Keep Top at 0 (removes OS caption bar cleanly; 4px top Padding handles top-edge resize)
            }
            Marshal.StructureToPtr(nccsp, m.LParam, false);
            m.Result = IntPtr.Zero;
            return;
        }

        if (m.Msg == NativeWin32.WM_NCHITTEST && WindowState == FormWindowState.Normal)
        {
            long lp = m.LParam.ToInt64();
            int screenX = (short)(lp & 0xFFFF);
            int screenY = (short)((lp >> 16) & 0xFFFF);
            Point pt = PointToClient(new Point(screenX, screenY));
            bool left = pt.X <= RESIZE_BORDER;
            bool right = pt.X >= ClientSize.Width - RESIZE_BORDER;
            bool top = pt.Y <= RESIZE_BORDER;
            bool bottom = pt.Y >= ClientSize.Height - RESIZE_BORDER;

            if (top && left) { m.Result = (IntPtr)NativeWin32.HTTOPLEFT; return; }
            if (top && right) { m.Result = (IntPtr)NativeWin32.HTTOPRIGHT; return; }
            if (bottom && left) { m.Result = (IntPtr)NativeWin32.HTBOTTOMLEFT; return; }
            if (bottom && right) { m.Result = (IntPtr)NativeWin32.HTBOTTOMRIGHT; return; }
            if (top) { m.Result = (IntPtr)NativeWin32.HTTOP; return; }
        }

        base.WndProc(ref m);
    }

    private void NotifyWindowState()
    {
        Padding = WindowState == FormWindowState.Maximized
            ? Padding.Empty
            : new Padding(0, 4, 0, 0);
        try
        {
            if (_webView.CoreWebView2 != null)
            {
                string state = WindowState == FormWindowState.Maximized ? "maximized" : "normal";
                _webView.CoreWebView2.PostWebMessageAsString("window:" + state);
            }
        }
        catch { }
    }

    private void HandleWebMessage(object sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        string msg = e.TryGetWebMessageAsString();
        if (msg == "window:minimize")
        {
            WindowState = FormWindowState.Minimized;
        }
        else if (msg == "window:maximize")
        {
            WindowState = WindowState == FormWindowState.Maximized
                ? FormWindowState.Normal
                : FormWindowState.Maximized;
            NotifyWindowState();
        }
        else if (msg == "window:close")
        {
            Close();
        }
        else if (msg == "window:drag")
        {
            NativeWin32.ReleaseCapture();
            NativeWin32.SendMessage(Handle, NativeWin32.WM_NCLBUTTONDOWN, (IntPtr)NativeWin32.HTCAPTION, IntPtr.Zero);
        }
        else if (msg == "window:state")
        {
            NotifyWindowState();
        }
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
            _webView.CoreWebView2.WebMessageReceived += HandleWebMessage;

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
            NotifyWindowState();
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
Write-Output "Built frameless native WebView2 host: $outExe ($((Get-Item $outExe).Length) bytes)"
