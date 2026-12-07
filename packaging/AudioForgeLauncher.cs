using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class AudioForgeLauncher
{
    [STAThread]
    private static int Main(string[] args)
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string app = Path.Combine(root, "app");
        bool selfCheck = args.Length == 1 && args[0] == "--selfcheck";
        var start = new ProcessStartInfo
        {
            FileName = Path.Combine(root, "runtime", "python", selfCheck ? "python.exe" : "pythonw.exe"),
            Arguments = "\""
                + Path.Combine(app, "player-app") + "\""
                + (selfCheck ? " --selfcheck" : ""),
            WorkingDirectory = app,
            UseShellExecute = false,
            CreateNoWindow = true
        };
        start.EnvironmentVariables["PATH"] = Path.Combine(root, "runtime", "bin")
            + ";" + start.EnvironmentVariables["PATH"];
        try
        {
            using (var player = Process.Start(start))
            {
                if (!selfCheck)
                    return 0;
                player.WaitForExit();
                return player.ExitCode;
            }
        }
        catch (Exception error)
        {
            if (!selfCheck)
                MessageBox.Show(error.Message, "AudioForge Player", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
