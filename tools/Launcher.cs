using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;

internal static class Launcher {
    [STAThread]
    static int Main(string[] args) {
        try {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string app = Path.Combine(root, "app");
            bool check = args.Length == 1 && args[0] == "--self-test";
            var info = new ProcessStartInfo(Path.Combine(root, "runtime", "pythonw.exe"),
                "-E -s -B -X utf8 " + (check ? "selfcheck.py" : "start.pyw"));
            info.WorkingDirectory = app;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            info.EnvironmentVariables.Remove("TCL_LIBRARY");
            info.EnvironmentVariables.Remove("TK_LIBRARY");
            info.EnvironmentVariables["PATH"] = Path.Combine(root, "runtime") + ";" +
                Environment.SystemDirectory + ";" + Environment.GetEnvironmentVariable("SystemRoot");
            using (var p = Process.Start(info)) {
                p.WaitForExit();
                if (p.ExitCode != 0 && !check)
                    MessageBox.Show("程序未正常结束。请完整解压发行包，检查运行组件。","VideoScribe");
                return p.ExitCode;
            }
        } catch (Exception) {
            if (args.Length == 0) MessageBox.Show("未找到运行时。请将整个 ZIP 解压到本机再打开。","VideoScribe");
            return 2;
        }
    }
}
