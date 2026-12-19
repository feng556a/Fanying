using System;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Fanying {
    internal sealed class DockWindow : Form {
        const string Origin = "https://dock.invalid/";
        const string StopName = @"Local\QQM_Fanying_DSH_Go_Stop";
        static readonly string Dir = AppDomain.CurrentDomain.BaseDirectory;
        static readonly bool Bundled = File.Exists(Path.Combine(Dir,@"..\runtime\python.exe"));
        static readonly string Cache = Bundled ? Path.Combine(Environment.GetEnvironmentVariable("LOCALAPPDATA"),
            @"qqmusic-agent\desktop\dock") : Path.GetFullPath(Path.Combine(Dir,".."));
        static readonly string Root = Path.GetFullPath(Path.Combine(Dir, Bundled ? @".." :
            (File.Exists(Path.Combine(Dir,@"..\Fanying.ico")) ? @"..\..\..\..\.." : @"..\..\..")));
        static readonly string StatusFile = Path.Combine(Cache,"status.txt");
        static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
        sealed class ParentWindow : IWin32Window { public IntPtr Handle { get;set; } }
        readonly ParentWindow owner = new ParentWindow();
        readonly WebView2 web = new WebView2();
        readonly System.Windows.Forms.Timer timer = new System.Windows.Forms.Timer { Interval=300 };
        readonly EventWaitHandle stop = new EventWaitHandle(false,EventResetMode.ManualReset,StopName);
        readonly NotifyIcon tray = new NotifyIcon();
        readonly bool verify;
        readonly SemaphoreSlim sync = new SemaphoreSlim(1);
        Process bridge;
        GoAnchor.Seat seat;
        bool scanning, ready, dark, closing, captured, media, hasAgent, styled;
        int cardHeight, cardWidth, frames, renderedBar;
        [System.Runtime.InteropServices.DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr window,int cmd);
        string currentKey="", lastHost="", lastStatus="", mediaStatus="waiting";
        int draftId;
        bool writing;
        string draftText="";
        DateTime lastScan=DateTime.MinValue, nextScan=DateTime.MinValue;

        [STAThread]
        static void Main(string[] args) {
            Directory.CreateDirectory(Cache);
            if (Array.IndexOf(args,"--stop")>=0) {
                EventWaitHandle ev;
                if(EventWaitHandle.TryOpenExisting(StopName,out ev)) { using(ev) ev.Set(); }
                return;
            }
            bool first;
            using(var mutex=new Mutex(true,@"Local\QQM_Fanying_DSH_Go",out first)) {
                if(!first) return;
                GoAnchor.SetProcessDpiAwarenessContext(new IntPtr(-4));
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
                Application.ThreadException+=(s,e)=>{Fail(e.Exception);Application.ExitThread();};
                try {
                    using(var w=new DockWindow(Array.IndexOf(args,"--verify")>=0)) {
                        w.Initialize();
                        Application.Run();
                    }
                } catch(Exception e) {Fail(e);}
            }
        }
        static void Fail(Exception e) {
            File.WriteAllText(StatusFile, "error "+e.GetType().Name+" "+e.HResult+" "+e.StackTrace);
        }
        protected override bool ShowWithoutActivation { get {return true;} }
        protected override CreateParams CreateParams {
            get {var cp=base.CreateParams; cp.ExStyle|=0x80; return cp;}
        }
        DockWindow(bool verification) {
            verify=verification;
            FormBorderStyle=FormBorderStyle.None;
            ShowInTaskbar=false;
            AutoScaleMode=AutoScaleMode.None;
            StartPosition=FormStartPosition.Manual;
            Text="帆影陪听 · DSH Go";
            BackColor=Color.FromArgb(239,245,255);
            Bounds=new Rectangle(0,0,376,465);
            web.Dock=DockStyle.Fill;
            web.AllowExternalDrop=false;
            Controls.Add(web);
            Deactivate+=(s,e)=>{ if(cardHeight>0) Send(new{type="collapse"}); };
            FormClosed+=(s,e)=>Shutdown();
            tray.Icon=SystemIcons.Application;
            tray.Text="帆影陪听 · DSH Go";
            var menu=new ContextMenuStrip();
            var theme=new ToolStripMenuItem("夜色") {CheckOnClick=true};
            dark=File.Exists(Path.Combine(Cache,"night"));
            theme.Checked=dark;
            theme.Click+=(s,e)=>{
                dark=theme.Checked;
                var path=Path.Combine(Cache,"night");
                if(dark) File.WriteAllText(path,"dark"); else if(File.Exists(path)) File.Delete(path);
                Host();
            };
            menu.Items.Add(theme);
            menu.Items.Add("重新定位",null,(s,e)=>{lastScan=nextScan=DateTime.MinValue;});
            menu.Items.Add("退出帆影陪听",null,(s,e)=>Shutdown());
            tray.ContextMenuStrip=menu;
            tray.Visible=true;
            timer.Tick+=(s,e)=>Tick();
        }
        async void Initialize() {
            try {
                File.WriteAllText(StatusFile,"starting");
                var handle=Handle;
                var env=await CoreWebView2Environment.CreateAsync(null, Path.Combine(Cache,"profile"));
                await web.EnsureCoreWebView2Async(env);
                var core=web.CoreWebView2;
                core.SetVirtualHostNameToFolderMapping("dock.invalid",Path.Combine(Dir,"web"),CoreWebView2HostResourceAccessKind.Deny);
                core.Settings.AreDevToolsEnabled=false;
                core.Settings.AreDefaultContextMenusEnabled=false;
                core.Settings.IsZoomControlEnabled=false;
                core.Settings.AreBrowserAcceleratorKeysEnabled=false;
                core.Settings.IsStatusBarEnabled=false;
                core.Settings.IsPinchZoomEnabled=false;
                core.NavigationStarting+=(s,e)=>{e.Cancel=e.Uri!=Origin+"index.html";};
                core.NewWindowRequested+=(s,e)=>e.Handled=true;
                core.PermissionRequested+=(s,e)=>e.State=CoreWebView2PermissionState.Deny;
                core.WebMessageReceived+=(s,e)=>{
                    if(e.Source==Origin+"index.html") Receive(Json.DeserializeObject(e.WebMessageAsJson) as System.Collections.Generic.Dictionary<string,object>);
                };
                core.ProcessFailed+=(s,e)=>{File.WriteAllText(StatusFile,"webview "+e.ProcessFailedKind);Shutdown();};
                core.Navigate(Origin+"index.html");
                timer.Start();
            } catch(Exception e){Fail(e);Shutdown();}
        }
        void Send(object value) {
            if(ready && !closing) web.CoreWebView2.PostWebMessageAsJson(Json.Serialize(value));
        }
        void Host() {
            if (seat==null || !ready) return;
            string key=seat.Name+":"+dark+":"+seat.Scale+":"+seat.Compact+":"+seat.Busy;
            if(key==lastHost) return;
            lastHost=key;
            Send(new{type="host", name=seat.Name, dark=dark, scale=seat.Scale, compact=seat.Compact, busy=seat.Busy});
        }
        void Receive(System.Collections.Generic.Dictionary<string,object> msg) {
            if(msg==null || closing) return;
            var type=msg["type"] as string;
            if(type=="ready") {ready=true; Host(); return;}
            if(type=="layout") {
                cardHeight=Convert.ToInt32(msg["card"]);
                cardWidth=Convert.ToInt32(msg["width"]);
                renderedBar=Convert.ToInt32(msg["bar"]);
                ClipBar();
            }
            if(type=="render") {
                styled=(bool)msg["style"];
                hasAgent=(bool)msg["hasAgent"];
                media=(bool)msg["media"];
                mediaStatus=media?((bool)msg["playing"]?"playing":"paused"):"idle";
                frames++;
            }
            if(type=="music") {
                var action=(string)msg["action"];
                if(action=="now") {if(frames==0 || Visible) Music(action,"",false);return;}
                if(!Visible || seat==null || (string)msg["key"]!=currentKey) return;
                Music(action,currentKey,(bool)msg["liked"]);
            }
            if(type=="draft") {
                PrepareDraft(Convert.ToInt32(msg["id"]), (string)msg["agent"], (string)msg["key"], (string)msg["text"]);
            }
            if(type=="copyDraft" && Visible && cardHeight>0 && draftText!="" && Convert.ToInt32(msg["id"])==draftId) {
                try {
                    Clipboard.SetText(draftText);
                    Send(new{type="draftResult",id=draftId,code="copied"});
                } catch(System.Runtime.InteropServices.ExternalException) {
                    Send(new{type="draftResult",id=draftId,code="copyFailed"});
                }
            }
        }
        void DraftResult(int id, string code) {
            Send(new{type="draftResult",id=id,code=code});
            try {
                // Keep the last outcome only. Do not log the prompt, track or composer contents.
                File.WriteAllText(Path.Combine(Cache,"draft-status.txt"), DateTime.Now.ToString("s")+" "+id+" "+code);
            } catch(IOException) {}
        }
        async void PrepareDraft(int id,string agent,string key,string text) {
            if(writing) { DraftResult(id,"busy"); return; }
            if (String.IsNullOrWhiteSpace(text) || text.Length>1200 || text.IndexOfAny(new[]{'\r','\n','\0'})>=0) {
                DraftResult(id,"invalid"); return;
            }
            draftId=id;
            draftText=text;
            if(seat==null || !Visible || agent!=seat.Name || key!=currentKey) {
                DraftResult(id,"changed"); return;
            }
            if(seat.Busy || agent=="") { DraftResult(id,"manual"); return; }
            writing=true;
            DraftResult(id,"writing");
            try {
                string result=await Task.Run(()=>GoAnchor.Draft(owner.Handle,agent,text));
                if(!closing) DraftResult(id,result);
            } catch(Exception) {
                if(!closing) DraftResult(id,"unsupported");
            } finally {writing=false;}
        }
        Process StartBridge() {
            var info=new ProcessStartInfo(Path.Combine(Root, Bundled ? @"runtime\python.exe" : @".venv\Scripts\python.exe"),
                (Bundled?"-I ":"")+"-u -B -m qqm_agent.companion.dock") {
                WorkingDirectory=Root, UseShellExecute=false, CreateNoWindow=true, RedirectStandardInput=true,
                RedirectStandardOutput=true, RedirectStandardError=true, StandardOutputEncoding=Encoding.UTF8
            };
            info.EnvironmentVariables["PYTHONUTF8"]="1";
            info.EnvironmentVariables["PYTHONPATH"]=Path.Combine(Root,"src");
            var p=Process.Start(info);
            p.BeginErrorReadLine();
            return p;
        }
        async void Music(string action,string key,bool liked) {
            if (action=="now" && sync.CurrentCount==0) return;
            await sync.WaitAsync();
            try {
                if(closing) return;
                if(bridge==null || bridge.HasExited) {
                    if(bridge!=null) bridge.Dispose();
                    bridge=StartBridge();
                }
                // Send ASCII over the Windows process pipe, including JSON-escaped song keys.
                var request=Json.Serialize(new{action=action,key=key,liked=liked});
                request=System.Text.RegularExpressions.Regex.Replace(request,@"[^\u0000-\u007f]",m=>"\\u"+((int)m.Value[0]).ToString("x4"));
                await bridge.StandardInput.WriteLineAsync(request);
                var read=bridge.StandardOutput.ReadLineAsync();
                if(await Task.WhenAny(read,Task.Delay(12000))!=read) {EndBridge(); throw new TimeoutException();}
                string line=await read;
                if(closing) return;
                if(line==null) throw new IOException();
                var result=Json.DeserializeObject(line) as System.Collections.Generic.Dictionary<string,object>;
                result["snapshot"]=action=="now";
                if(result.ContainsKey("track")) {
                    var song=(System.Collections.Generic.Dictionary<string,object>)result["track"];
                    currentKey=(string)song["key"];
                } else if(action=="now") { currentKey=""; }
                Send(result);
            } catch(Exception e) {
                if(!closing) {
                    mediaStatus="bridge-"+e.GetType().Name;
                    Send(new{snapshot=action=="now",error="音乐连接暂不可用"});
                }
            } finally {sync.Release();}
        }
        void EndBridge() {
            if(bridge==null) return;
            try {
                bridge.StandardInput.Close();
                if(!bridge.WaitForExit(550)) bridge.Kill();
            } catch(InvalidOperationException) {}
            bridge.Dispose();
            bridge=null;
        }
        static void Round(GraphicsPath path,Rectangle bounds,int diameter) {
            path.AddArc(bounds.Left,bounds.Top,diameter,diameter,180,90);
            path.AddArc(bounds.Right-diameter,bounds.Top,diameter,diameter,270,90);
            path.AddArc(bounds.Right-diameter,bounds.Bottom-diameter,diameter,diameter,0,90);
            path.AddArc(bounds.Left,bounds.Bottom-diameter,diameter,diameter,90,90);
            path.CloseFigure();
        }
        void ClipBar() {
            if(seat==null) return;
            using(var path=new GraphicsPath()) {
                int bh=seat.Bar.Height;
                int bw=seat.Compact ? bh : Width;
                Round(path,new Rectangle(Width-bw,Height-bh,bw,bh),bh);
                if(cardHeight>0 && cardWidth>0) {
                    int top=Height-bh-(int)Math.Round(9*seat.Scale)-cardHeight;
                    Round(path,new Rectangle(Width-cardWidth,top,cardWidth,cardHeight),(int)(40*seat.Scale));
                }
                Region=new Region(path);
            }
        }
        async void Tick() {
            if(closing || scanning) return;
            if(stop.WaitOne(0)){Shutdown();return;}
            var h=owner.Handle==IntPtr.Zero ? GoAnchor.FindGo() : owner.Handle;
            if(h==IntPtr.Zero || !GoAnchor.IsWindow(h)) {
                var processes=Process.GetProcessesByName("dsh_go");
                foreach(var process in processes) process.Dispose();
                if(processes.Length==0) {Shutdown();return;}
                owner.Handle=IntPtr.Zero;
                HideBar("waiting for DSH Go window");return;
            }
            owner.Handle=h;
            if(GoAnchor.IsIconic(h) || !GoAnchor.IsWindowVisible(h)) {
                if(Visible) { Send(new{type="collapse"}); HideBar("DSH Go hidden"); }
                return;
            }
            if(DateTime.UtcNow<nextScan) return;
            scanning=true;
            try {
                bool renew=(DateTime.UtcNow-lastScan).TotalSeconds>25;
                if(renew) lastScan=DateTime.UtcNow;
                var found=await Task.Run(()=>GoAnchor.Locate(h,renew));
                if(closing) return;
                if(found==null || GoAnchor.IsIconic(h) || !GoAnchor.IsWindowVisible(h)) {
                    HideBar("waiting for conversation");return;
                }
                bool changed=seat==null || seat.Bar!=found.Bar || seat.Scale!=found.Scale || seat.Compact!=found.Compact;
                seat=found;
                Host();
                if(!ready || frames==0) return;
                if(changed || !Visible) {
                    var b=seat.Bar;
                    int room=Math.Min((int)Math.Round(436*seat.Scale),b.Top-seat.Parent.Top-1);
                    Bounds=new Rectangle(b.X,b.Y-room,b.Width,b.Height+room);
                    ClipBar();
                    if(!Visible) Show(owner);
                }
                string status="attached | inline="+seat.Inline+" | compact="+seat.Compact+" | busy="+seat.Busy+" | agent="+hasAgent+" | dpi="+(int)(seat.Scale*96)
                    +" | bar="+seat.Bar+" | rendered="+renderedBar+" | owner="+(GetWindow(Handle,4)==h)
                    +" | visible="+Visible+" | CSS="+styled+" | music="+mediaStatus+" | draftPattern="+seat.Writable;
                if(status!=lastStatus) { File.WriteAllText(StatusFile,status);lastStatus=status; }
                if(verify && styled && media && !captured) {
                    captured=true;
                    await Task.Delay(650);
                    if(!closing && Visible) {
                        using(var stream=File.Create(Path.Combine(Cache,"bar-check.png"))) {
                            await web.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream);
                        }
                        Send(new{type="verifyCard"});
                        await Task.Delay(450);
                        using(var stream=File.Create(Path.Combine(Cache,"card-check.png"))) {
                            await web.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream);
                        }
                        Send(new{type="collapse"});
                    }
                }
            } catch(Exception ex) {
                if(!closing) HideBar("anchor "+ex.GetType().Name);
            } finally {scanning=false;}
        }
        void HideBar(string status) {
            if(Visible) Hide();
            if(lastStatus!=status) {File.WriteAllText(StatusFile,status);lastStatus=status;}
            seat=null;
            lastHost="";
            lastScan=DateTime.MinValue;
            nextScan=DateTime.UtcNow.AddMilliseconds(1100);
        }
        void Shutdown() {
            if(closing) return;
            closing=true;
            timer.Stop();
            tray.Visible=false;
            tray.Dispose();
            EndBridge();
            stop.Dispose();
            Application.ExitThread();
        }
    }
}
