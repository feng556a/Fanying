// SPDX-License-Identifier: GPL-3.0-or-later
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Fanying {
    internal static class Program {
        internal static readonly string Home = AppDomain.CurrentDomain.BaseDirectory;
        internal static readonly string App = Path.Combine(Home, "app");
        internal static string User, Proof;
        internal static bool Residency;
        [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern bool SetDllDirectory(string directory);

        [STAThread]
        static int Main(string[] args) {
            var verify = Array.IndexOf(args, "--verify") >= 0;
            Residency = verify && Array.IndexOf(args, "--residency") >= 0;
            if (verify) {
                Proof = Path.Combine(Path.GetTempPath(), "Fanying-check-" + Guid.NewGuid().ToString("N"));
                Directory.CreateDirectory(Proof);
                Environment.SetEnvironmentVariable("LOCALAPPDATA", Proof);
                Environment.SetEnvironmentVariable("QQM_CACHE_DIR", Path.Combine(Proof, "cache"));
            }
            User = Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"), "qqmusic-agent", "desktop");
            var prefix = @"Local\Fanying-" + WindowsIdentity.GetCurrent().User.Value +
                (Residency ? "-QA-long" : verify ? "-QA" : "");
            bool first;
            using (var gate = new Mutex(true, prefix, out first))
            using (var wake = new EventWaitHandle(false, EventResetMode.AutoReset, prefix + "-activate")) {
                if (!first) { wake.Set(); return 0; }
                if (verify && Array.IndexOf(args, "--wake-only") >= 0) return 2;
                try {
                    Directory.CreateDirectory(User);
                    SetDllDirectory(App);
                    AppDomain.CurrentDomain.AssemblyResolve += (s,e) => {
                        string name = new AssemblyName(e.Name).Name;
                        if (name != "Microsoft.Web.WebView2.Core" && name != "Microsoft.Web.WebView2.WinForms") return null;
                        return Assembly.LoadFrom(Path.Combine(App, name + ".dll"));
                    };
                    try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) {}
                    Application.EnableVisualStyles();
                    Application.SetCompatibleTextRenderingDefault(false);
                    Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
                    return Run(wake, verify || Array.IndexOf(args, "--demo") >= 0 ? "demo" :
                        Array.IndexOf(args, "--local") >= 0 ? "local" : null);
                } catch (Exception ex) {
                    Failure(ex);
                    return 1;
                }
            }
        }

        static int Run(EventWaitHandle wake, string engine) {
            using (var window = new MusicWindow(wake, engine)) {
                Application.Run(window);
                return window.Result;
            }
        }

        internal static void Failure(Exception error) {
            var message = "帆影音乐暂时无法启动。请确认已完整解压程序，且系统已安装 Microsoft Edge WebView2 运行时。\n\n" +
                "诊断代码  " + error.GetType().Name + "  " + error.HResult;
            if (Proof != null) {
                Console.Error.WriteLine(error.GetType().Name+" "+error.HResult+"\n"+error.StackTrace);
            } else {
                MessageBox.Show(message, "帆影音乐", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }
    }

    internal sealed class MusicWindow : Form {
        readonly WebView2 web = new WebView2();
        readonly NotifyIcon tray = new NotifyIcon();
        readonly JavaScriptSerializer json = new JavaScriptSerializer();
        readonly System.Windows.Forms.Timer activate = new System.Windows.Forms.Timer { Interval = 200 };
        readonly bool check = Program.Proof != null;
        readonly SemaphoreSlim lifecycle = new SemaphoreSlim(1, 1);
        readonly string closeFlag = Path.Combine(Program.User, "exit-on-close");
        readonly string engineFile = Path.Combine(Program.User, "..", "config.json");
        readonly Label loading = new Label { Text="帆影音乐   /   正在准备音乐库…", Dock=DockStyle.Fill,
            TextAlign=ContentAlignment.MiddleCenter, ForeColor=Color.White, BackColor=Color.FromArgb(20,50,54) };
        Process child, dock;
        string page, engine;
        Rectangle fullBounds;
        bool mini, closing, switching, verifying, notified, maximized, pipeBusy;
        ToolStripMenuItem closeItem;
        public int Result {get; private set;}

        [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr window);

        int Px(int value) {
            try { return (int)Math.Round(value * Math.Max(96U, GetDpiForWindow(Handle)) / 96.0); }
            catch (EntryPointNotFoundException) { return value; }
        }
        protected override bool ShowWithoutActivation {get {return check;}}

        public MusicWindow(EventWaitHandle wake, string start) {
            engine = start ?? "qqmusic";
            if(start==null && File.Exists(engineFile)) {
                try {
                    var preferences=json.Deserialize<Dictionary<string,object>>(File.ReadAllText(engineFile));
                    object saved;
                    if(preferences!=null && preferences.TryGetValue("default_engine", out saved) && (saved as string)=="local")
                        engine="local";
                } catch(ArgumentException) {} catch(InvalidOperationException) {}
            }
            Text = "帆影音乐";
            Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            AutoScaleMode = AutoScaleMode.None;
            StartPosition = FormStartPosition.CenterScreen;
            if (check) { Opacity=0; ShowInTaskbar=false; }
            var screen = Screen.FromHandle(Handle).WorkingArea;
            Size = new Size(Math.Min(screen.Width, Px(1270)), Math.Min(screen.Height,Px(830)));
            MinimumSize = new Size(Math.Min(screen.Width,Px(570)), Math.Min(screen.Height,Px(480)));
            web.AllowExternalDrop=false;
            web.Dock=DockStyle.Fill;
            Controls.Add(web);
            Controls.Add(loading);
            loading.BringToFront();
            activate.Tick += (s,e) => {if (wake.WaitOne(0)) Restore();};
            activate.Start();
            tray.Icon = Icon;
            tray.Text = Text;
            tray.DoubleClick += (s,e) => Restore();
            var menu = new ContextMenuStrip();
            menu.Items.Add("显示主窗口", null, (s,e)=>Restore());
            menu.Items.Add("迷你播放条", null, (s,e)=>SetMode(true));
            menu.Items.Add(new ToolStripSeparator());
            foreach (var name in new[]{"播放 / 暂停","上一首","下一首","暂停听歌记录"}) {
                var op = name=="播放 / 暂停"?"toggle":name=="上一首"?"prev":name=="下一首"?"next":"record-off";
                menu.Items.Add(name, null, async (s,e)=>await Command(new {op=op}, op=="record-off"));
            }
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("DSH Go 陪听栏",null,(s,e)=>ToggleDock());
            closeItem = new ToolStripMenuItem("关窗时完全退出") {CheckOnClick=true, Checked=File.Exists(closeFlag)};
            closeItem.CheckedChanged += (s,e) => {
                if (closeItem.Checked) File.WriteAllText(closeFlag,"1");
                else File.Delete(closeFlag);
            };
            menu.Items.Add(closeItem);
            menu.Items.Add("完全退出", null, (s,e)=>ExitApp());
            tray.ContextMenuStrip=menu;
            tray.Visible=!check;
            Shown += async (s,e) => await Initialize();
            FormClosing += (s,e) => {
                if (!closing && e.CloseReason == CloseReason.UserClosing && !closeItem.Checked) {
                    e.Cancel=true; HideToTray();
                }
            };
            FormClosed += (s,e)=>Shutdown();
        }

        void Tip(string text) {
            if (!check) tray.ShowBalloonTip(2500, "帆影音乐", text, ToolTipIcon.Info);
        }

        void HideToTray() {
            Hide();
            if (!notified) { Tip("已收至托盘。双击图标恢复，右键可完全退出。"); notified=true; }
        }

        void Restore() {
            SetMode(false);
            if (WindowState==FormWindowState.Minimized) WindowState=FormWindowState.Normal;
            Show();
            Activate();
        }

        void SetMode(bool compact) {
            if (mini!=compact) {
                if (compact) {
                    maximized=WindowState==FormWindowState.Maximized;
                    WindowState=FormWindowState.Normal;
                    fullBounds=Bounds;
                    MinimumSize=Size.Empty;
                    FormBorderStyle=FormBorderStyle.FixedToolWindow;
                    ClientSize=new Size(Px(460), Px(100));
                    TopMost=true;
                    var work=Screen.FromControl(this).WorkingArea;
                    Location=new Point(work.Right-Width-Px(16),work.Bottom-Height-Px(16));
                } else {
                    TopMost=false;
                    FormBorderStyle=FormBorderStyle.Sizable;
                    MinimumSize=new Size(Px(570), Px(480));
                    Bounds=fullBounds;
                    if (maximized) WindowState=FormWindowState.Maximized;
                }
                mini=compact;
            }
            if (!Visible && !closing) Show();
            SendMode();
        }

        void SendMode() {
            if(web.CoreWebView2!=null && !closing)
                web.CoreWebView2.PostWebMessageAsJson(json.Serialize(new {type="mode",mini=mini}));
        }

        void ExitApp() { closing=true; Close(); }

        async Task Initialize() {
            try {
                var env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(Program.User,"WebView"));
                await web.EnsureCoreWebView2Async(env);
                var core = web.CoreWebView2;
                core.Settings.AreDevToolsEnabled=false;
                core.Settings.AreDefaultContextMenusEnabled=false;
                core.Settings.IsStatusBarEnabled=false;
                core.Settings.IsZoomControlEnabled=false;
                core.Settings.AreBrowserAcceleratorKeysEnabled=false;
                core.NavigationStarting += (s,e)=>e.Cancel=!Allowed(e.Uri);
                core.NewWindowRequested += (s,e)=>{
                    e.Handled=true;
                    Uri u;
                    if (e.IsUserInitiated && engine=="qqmusic" && Uri.TryCreate(e.Uri,UriKind.Absolute,out u) &&
                        u.Scheme=="https" && u.Host=="y.qq.com" && u.UserInfo=="" && u.IsDefaultPort)
                        Process.Start(new ProcessStartInfo(u.AbsoluteUri) {UseShellExecute=true});
                };
                core.DownloadStarting += (s,e)=>e.Cancel=true;
                core.PermissionRequested += (s,e)=>e.State=CoreWebView2PermissionState.Deny;
                core.WebMessageReceived += async (s,e)=>{
                    if (!Allowed(e.Source)) return;
                    try { await Receive(json.DeserializeObject(e.WebMessageAsJson) as Dictionary<string,object>); }
                    catch(Exception ex) { Fail(ex); }
                };
                core.NavigationCompleted += async (s,e)=>{
                    if (!e.IsSuccess || closing || !Allowed(core.Source)) return;
                    loading.Hide();
                    SendMode();
                    if (check && !verifying) {
                        verifying=true;
                        try { await Verify(); } catch(Exception ex) { Fail(ex); }
                    }
                };
                core.ProcessFailed += (s,e)=>{ if (!closing && e.ProcessFailedKind==CoreWebView2ProcessFailedKind.BrowserProcessExited) Fail(new ApplicationException()); };
                await Switch(engine);
            } catch(Exception ex) { Fail(ex); }
        }

        bool Allowed(string url) {
            return page!=null && url!=null && url.Split('#')[0]==page;
        }

        void Fail(Exception ex) {
            if (closing) return;
            Result=1;
            Program.Failure(ex);
            ExitApp();
        }

        async Task Receive(Dictionary<string,object> msg) {
            if (msg==null || closing || !msg.ContainsKey("action")) return;
            string action=msg["action"] as string;
            if (action=="ready") { SendMode(); return; }
            if (switching || pipeBusy) return;
            if (action=="mini") SetMode(true);
            else if (action=="restore") Restore();
            else if (action=="tray") HideToTray();
            else if (action=="exit") ExitApp();
            else if (action=="dock") ToggleDock();
            else if (action=="switch" && msg.ContainsKey("engine")) {
                var next=msg["engine"] as string;
                if (next!=engine && (next=="demo" || next=="local" || next=="qqmusic")) await Switch(next);
            } else if (action=="folder" && engine=="local" && !check) {
                using (var pick = new FolderBrowserDialog {Description="选择本地音乐文件夹（MP3 / WAV）",ShowNewFolderButton=false}) {
                    if (pick.ShowDialog(this)==DialogResult.OK) {
                        loading.Text="正在整理本地曲库…";
                        loading.Show(); loading.BringToFront();
                        try { await Command(new {op="folder",path=pick.SelectedPath}, true); }
                        finally { loading.Hide(); }
                    }
                }
            }
        }

        void ToggleDock() {
            if (check) return;
            if (engine!="qqmusic") { Tip("DSH Go 陪听栏仅连接 QQ 音乐。"); return; }
            var file=Path.Combine(Program.App,@"dock\Fanying.Go.exe");
            if(!File.Exists(file)) { Tip("此版本未安装 DSH Go 适配器。"); return; }
            if (dock!=null && !dock.HasExited) { StopDock(); return; }
            if (Process.GetProcessesByName("dsh_go").Length==0) { Tip("请先打开 DSH Go 的对话窗口。"); return; }
            if (mini) Restore();
            dock=Process.Start(new ProcessStartInfo(file){WorkingDirectory=Path.GetDirectoryName(file),UseShellExecute=false});
        }

        void StopDock() {
            if(dock==null) return;
            if(!dock.HasExited) {
                EventWaitHandle stop;
                if(EventWaitHandle.TryOpenExisting(@"Local\QQM_Fanying_DSH_Go_Stop",out stop)) {using(stop) stop.Set();}
            }
            dock.Dispose();
            dock=null;
        }

        async Task Switch(string next) {
            if (switching || closing || pipeBusy) return;
            switching=true;
            await lifecycle.WaitAsync();
            try {
                loading.Text="帆影音乐   /   正在切换音乐引擎…";
                loading.BringToFront(); loading.Show();
                page=null;
                StopDock();
                var previous=child;
                child=null;
                await Task.Run(()=>Stop(previous));
                if (closing) return;
                bool remember=next!=engine && next!="demo" && !check;
                engine=next;
                string python=Path.Combine(Program.App,@"runtime\python.exe");
                bool bundled=File.Exists(python);
                var source=Path.GetFullPath(Path.Combine(Program.Home,@"..\..\.."));
                if (!bundled) python=Path.Combine(source,@".venv\Scripts\python.exe");
                var info=new ProcessStartInfo(python,(bundled?"-I -X utf8 ":"-s ")+"-B -u -m qqm_agent.companion.desktop_host --engine "+next+(remember?" --remember":"")) {
                    UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=Program.Home,
                    RedirectStandardInput=true, RedirectStandardOutput=true, RedirectStandardError=true,
                    StandardOutputEncoding=Encoding.UTF8
                };
                info.EnvironmentVariables.Remove("PYTHONHOME");
                info.EnvironmentVariables["PYTHONUTF8"]="1";
                info.EnvironmentVariables["PYTHONPATH"]=bundled?"":Path.Combine(source,"src");
                var worker=Process.Start(info);
                child=worker;
                worker.BeginErrorReadLine();
                var ready=await Read(worker,60000);
                if (closing) return;
                var uri=new Uri((string)ready["url"]);
                if (uri.Scheme!="http" || uri.Host!="127.0.0.1" || uri.AbsolutePath!="/" ||
                    uri.Query!="?desktop=1" || uri.Fragment.Length<32 || (string)ready["engine"]!=next)
                    throw new InvalidDataException();
                page=uri.GetLeftPart(UriPartial.Query);
                tray.Text="帆影音乐 · " + (engine=="local"?"本地音乐":engine=="demo"?"离线演示":"QQ 音乐");
                worker.Exited += (s,e)=>{
                    if (!closing && IsHandleCreated) BeginInvoke((Action)(()=>{
                        if(child==worker && !closing) {
                            loading.Text="本地服务已退出，正在重新连接…";
                            loading.Show(); loading.BringToFront();
                            if (check) Fail(new EndOfStreamException());
                            else if(MessageBox.Show(this,"本地服务意外退出。要重新连接吗？","帆影音乐",MessageBoxButtons.RetryCancel)==DialogResult.Retry)
                                Restart();
                            else ExitApp();
                        }
                    }));
                };
                worker.EnableRaisingEvents=true;
                web.CoreWebView2.Navigate(uri.AbsoluteUri);
            } finally { switching=false; lifecycle.Release(); }
        }

        async void Restart() {
            try { await Switch(engine); } catch(Exception ex) { Fail(ex); }
        }

        async Task<Dictionary<string,object>> Read(Process process,int timeout) {
            var task=process.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(task,Task.Delay(timeout))!=task) throw new TimeoutException();
            var line=await task;
            if (line==null) throw new EndOfStreamException();
            return json.Deserialize<Dictionary<string,object>>(line);
        }

        async Task Command(object command,bool reload) {
            if (pipeBusy || switching || closing || child==null) return;
            pipeBusy=true;
            try {
                var line=System.Text.RegularExpressions.Regex.Replace(json.Serialize(command),@"[^\u0000-\u007F]",
                    m=>@"\u"+((int)m.Value[0]).ToString("x4"));
                child.StandardInput.WriteLine(line);
                var reply=await Read(child,120000);
                if(!(bool)reply["ok"]) Tip((string)reply["message"]);
                else {
                    if(reply.ContainsKey("count"))
                        Tip("找到 "+reply["count"]+" 首本地歌曲"+((bool)reply["truncated"]?"，已达 10000 首上限":""));
                    if(reload) web.CoreWebView2.PostWebMessageAsJson("{\"type\":\"reload\"}");
                }
            } catch(Exception ex) {
                if (!closing) Fail(ex);
            } finally { pipeBusy=false; }
        }

        static void Stop(Process process) {
            if(process==null) return;
            try {
                if (!process.HasExited) {
                    process.StandardInput.Close();
                    if (!process.WaitForExit(4500)) { process.Kill(); process.WaitForExit(1000); }
                }
            } catch(InvalidOperationException) {} finally { process.Dispose(); }
        }

        void Shutdown() {
            closing=true;
            activate.Dispose();
            tray.Visible=false;
            tray.Dispose();
            StopDock();
            var worker=child;
            child=null;
            var pid=web.CoreWebView2==null ? 0 : (int)web.CoreWebView2.BrowserProcessId;
            web.Dispose();
            Stop(worker);
            // WebView2 releases its profile asynchronously. Never kill a browser owned by another app.
            if (check && pid!=0) {
                try {
                    using (var browser=Process.GetProcessById(pid)) browser.WaitForExit(12000);
                } catch (ArgumentException) {}
            }
        }

        async Task Until(string expression) {
            for (int n=0;n<160;n++) {
                if((await web.CoreWebView2.ExecuteScriptAsync(expression))=="true") return;
                await Task.Delay(100);
            }
            throw new TimeoutException();
        }

        async Task Verify() {
            // An isolated WebView, temporary profile and silent engines only. No live host or account.
            Console.Error.WriteLine("checking demo");
            await Until("!!document.querySelector('#demoBanner:not([hidden])') && document.body.innerText.includes('末班渡轮')");
            Console.Error.WriteLine("checking compact mode");
            await web.CoreWebView2.ExecuteScriptAsync("window.chrome.webview.postMessage({action:'mini'})");
            await Until("innerWidth<550 && document.documentElement.dataset.mini==='true'");
            if(!mini) throw new InvalidOperationException();
            SetMode(false);
            HideToTray();
            if (Visible) throw new InvalidOperationException();
            if (Program.Residency) await Task.Delay(305000);
            Console.Error.WriteLine("checking single-instance activation");
            var args="--verify --wake-only"+(Program.Residency ? " --residency" : "");
            using(var duplicate=Process.Start(new ProcessStartInfo(Application.ExecutablePath,args) {
                UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=Program.Home})) {
                if(!await Task.Run(()=>duplicate.WaitForExit(6000)) || duplicate.ExitCode!=0)
                    throw new InvalidOperationException();
            }
            for (int i=0; i<50 && !Visible; i++) await Task.Delay(100);
            if (!Visible || mini || child.HasExited) throw new InvalidOperationException();
            await web.CoreWebView2.ExecuteScriptAsync("document.querySelector('#offer').click()");
            await Until("data.choices.some(c=>c.offered && c.title==='末班渡轮')");
            Console.Error.WriteLine("checking local library");
            await Switch("local");
            await Until("typeof data !== 'undefined' && !!data && data.desktop && data.engine==='local'");
            Console.Error.WriteLine("checking return to demo");
            await Switch("demo");
            await Until("!!document.querySelector('#demoBanner:not([hidden])') && document.body.innerText.includes('末班渡轮')");
            Console.Error.WriteLine("PASS desktop, compact, tray, single-instance wake, local, demo");
            ExitApp();
        }
    }
}
