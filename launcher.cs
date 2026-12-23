using System;
using System.IO;
using System.Diagnostics;
using System.Windows.Forms;
class Launcher {
    [STAThread] static void Main(string[] args) {
        string folder=AppDomain.CurrentDomain.BaseDirectory;
        string exe=Path.Combine(folder,@"runtime\pythonw.exe");
        try {
            if (!File.Exists(exe) || !File.Exists(Path.Combine(folder,"app.py")))
                throw new Exception("请先完整解压整个软件目录，再启动。");
            var psi = new ProcessStartInfo(exe, "-I -B -X utf8 app.py" +
                (args.Length==1 && args[0]=="--no-browser" ? " --no-browser" : ""));
            psi.WorkingDirectory=folder;
            psi.UseShellExecute=false;
            psi.CreateNoWindow=true;
            using (Process p = Process.Start(psi)) {
                if (p.WaitForExit(4500) && p.ExitCode != 0)
                    throw new Exception("启动失败，请用 console.cmd 查看详细原因。");
            }
        } catch(Exception e) {MessageBox.Show(e.Message,"黄河地貌实验室");}
    }
}
