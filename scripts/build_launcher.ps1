$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$srcPath = Join-Path $env:TEMP "NotcherLauncher.cs"

@'
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class NotcherLauncher
{
    [STAThread]
    private static void Main()
    {
        string baseDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        string embedPy = Path.Combine(baseDir, "python_embed", "pythonw.exe");
        string venvPy = Path.Combine(baseDir, ".venv", "Scripts", "pythonw.exe");
        string batPath = Path.Combine(baseDir, "Notcher.bat");

        string target = null;
        string args = "-m backend.main --open-app --auto-exit";
        bool useShell = false;

        if (File.Exists(embedPy))
        {
            target = embedPy;
        }
        else if (File.Exists(venvPy))
        {
            target = venvPy;
        }
        else if (File.Exists(batPath))
        {
            target = batPath;
            args = "";
            useShell = true;
        }
        else
        {
            MessageBox.Show(
                "Notcher runtime files were not found in:\n" + baseDir + "\n\nPlease extract the full Notcher folder and try again.",
                "Notcher",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
            return;
        }

        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = target,
                Arguments = args,
                WorkingDirectory = baseDir,
                UseShellExecute = useShell,
                CreateNoWindow = !useShell,
            };
            Process.Start(psi);
        }
        catch (Exception ex)
        {
            MessageBox.Show(
                "Could not launch Notcher:\n" + ex.Message,
                "Notcher",
                MessageBoxButtons.OK,
                MessageBoxIcon.Error
            );
        }
    }
}
'@ | Set-Content -Path $srcPath -Encoding UTF8

$csc = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $csc)) {
    throw "Could not find Windows .NET C# compiler at $csc"
}

$icoPath = Join-Path $root "assets\notcher.ico"
$outExe = Join-Path $root "Notcher.exe"
& $csc /nologo /target:winexe /optimize+ /win32icon:$icoPath /reference:System.Windows.Forms.dll /out:$outExe $srcPath
Remove-Item $srcPath -Force
Write-Output "Built custom-icon launcher: $outExe"
