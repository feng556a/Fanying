// SPDX-License-Identifier: GPL-3.0-or-later
// Per-directory, offline installation. Never writes over a previous build or to the registry.
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Windows.Forms;

class Setup {
    const string AppName = "帆影音乐";
    static string Install(string target) {
        target = Path.GetFullPath(target);
        if (Directory.Exists(target) || File.Exists(target)) throw new IOException("目标目录已存在，请另选位置。");
        string stage = target + ".install-" + Guid.NewGuid().ToString("N");
        Directory.CreateDirectory(stage);
        using(var stream=Assembly.GetExecutingAssembly().GetManifestResourceStream("portable.zip"))
        using(var archive=new ZipArchive(stream,ZipArchiveMode.Read)) {
            foreach(var entry in archive.Entries) {
                if (entry.FullName.Contains(":")) throw new InvalidDataException();
                string path=Path.GetFullPath(Path.Combine(stage,entry.FullName));
                if (!path.StartsWith(stage+Path.DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException();
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path);
            }
        }
        if(!File.Exists(Path.Combine(stage,"Fanying.exe"))) throw new InvalidDataException();
        Directory.Move(stage,target);
        return Path.Combine(target,"Fanying.exe");
    }

    [STAThread]
    static int Main(string[] args) {
        bool automatic=args.Length==2 && args[0]=="--extract";
        Application.EnableVisualStyles();
        try {
            if(automatic) {Install(args[1]); return 0;}
            string version=Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
            using(var dialog=new FolderBrowserDialog {
                Description="选择安装位置。将新建 Fanying-"+version+" 子目录，旧版文件与听歌记忆会保留。",
                SelectedPath=AppDomain.CurrentDomain.BaseDirectory}) {
                if(dialog.ShowDialog()!=DialogResult.OK) return 0;
                string dest=Path.Combine(dialog.SelectedPath,"Fanying-"+version);
                int n=1;
                while(Directory.Exists(dest)) dest=Path.Combine(dialog.SelectedPath,"Fanying-"+version+"-"+(++n));
                var executable=Install(dest);
                if (MessageBox.Show("已安装到 "+dest+"\n\n是否在桌面创建帆影音乐快捷方式？",
                    AppName,MessageBoxButtons.YesNo)==DialogResult.Yes) {
                    dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
                    var link=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), AppName+".lnk");
                    if (File.Exists(link)) link=Path.ChangeExtension(link,version+".lnk");
                    if (!File.Exists(link)) {
                        dynamic item=shell.CreateShortcut(link);
                        item.TargetPath=executable;
                        item.WorkingDirectory=dest;
                        item.Save();
                    }
                }
                if(MessageBox.Show("安装完成。现在打开帆影音乐吗？",AppName,MessageBoxButtons.YesNo)==DialogResult.Yes)
                    Process.Start(executable);
            }
            return 0;
        } catch(Exception ex) {
            if(!automatic) MessageBox.Show("未能完成安装，请检查可用空间和目录权限。\n"+ex.Message,AppName,
                MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }
}
