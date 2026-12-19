using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Windows.Automation;
using System.Drawing;
using System.Threading.Tasks;

namespace Fanying {
    internal static class GoAnchor {
        [DllImport("user32.dll")] internal static extern bool SetProcessDpiAwarenessContext(IntPtr value);
        [DllImport("user32.dll")] internal static extern uint GetDpiForWindow(IntPtr hwnd);
        [DllImport("user32.dll")] internal static extern bool IsIconic(IntPtr hwnd);
        [DllImport("user32.dll")] internal static extern bool IsWindowVisible(IntPtr hwnd);
        [DllImport("user32.dll")] internal static extern bool IsWindow(IntPtr hwnd);
        [DllImport("user32.dll")] internal static extern bool GetClientRect(IntPtr hwnd, out Bounds rect);
        [DllImport("user32.dll")] internal static extern bool ClientToScreen(IntPtr hwnd, ref Point p);
        [StructLayout(LayoutKind.Sequential)] internal struct Bounds { public int X,Y,R,B; }
        internal static Rectangle Client(IntPtr hwnd) {
            Bounds r;
            Point pt = Point.Empty;
            if (!GetClientRect(hwnd, out r) || !ClientToScreen(hwnd, ref pt)) return Rectangle.Empty;
            return new Rectangle(pt.X,pt.Y,r.R,r.B);
        }
        internal static IntPtr FindGo() {
            foreach (Process p in Process.GetProcessesByName("dsh_go")) {
                using (p) {
                    var h = p.MainWindowHandle;
                    if (h != IntPtr.Zero && IsWindowVisible(h)) return h;
                }
            }
            return IntPtr.Zero;
        }
        internal static Rectangle Rect(AutomationElement e) {
            var b = e.Current.BoundingRectangle;
            return b.IsEmpty ? Rectangle.Empty : new Rectangle((int)b.X,(int)b.Y,(int)b.Width,(int)b.Height);
        }
        // Read only accessibility labels, never the conversation or draft text.
        internal static string Agent(string hint) {
            var m = Regex.Match(hint,@"^(?:给 |Message |Send a message to )(.{1,40}?)(?: 发消息|…|\.{3}|$)");
            if (m.Success && !Regex.IsMatch(m.Groups[1].Value, @"^(?:消息|a message)$")) return m.Groups[1].Value;
            if (Regex.IsMatch(hint,@"^(?:发送消息|输入消息|发消息|Message|Ask anything|Send a message)(?:…|\.{3})?$")) return "DSH";
            return "";
        }
        internal sealed class Seat {
            public Rectangle Bar;
            public Rectangle Parent;
            public string Name;
            public double Scale;
            public bool Inline;
            public bool Compact;
            public bool Busy;
            public bool Writable;
        }
        static AutomationElement field, pill, reset, activityMode;
        static IntPtr lastHost;
        static bool IsMode(string hint) {
            return Regex.IsMatch(hint,@"权限|跳过审批|自动批准|仅聊天|自动执行|自动编辑|只读|默认模式|完全访问|沙箱|允许编辑|Permissions?|Bypass|Full access|Auto[- ]edit|Read.only|Default mode", RegexOptions.IgnoreCase);
        }
        static bool Fits(Rectangle box, Rectangle parent, double dpi) {
            return box.Width > 125*dpi && box.Height >= 16*dpi && box.Height < 240*dpi &&
                parent.Contains(box) && box.Bottom > parent.Bottom-125*dpi;
        }
        static bool Near(Rectangle pillBox, Rectangle edit, double dpi) {
            return pillBox.Width >= 25*dpi && pillBox.Width < 235*dpi &&
                pillBox.Height >= 20*dpi && pillBox.Height <= 48*dpi &&
                Math.Abs(edit.X-pillBox.X-50*dpi) < 25*dpi &&
                pillBox.Bottom <= edit.Top && edit.Top-pillBox.Bottom < 380*dpi;
        }
        static bool BesideActivity(Rectangle b, Rectangle edit, double dpi) {
            return b.Width >= 24*dpi && b.Width <= 48*dpi && b.Height >= 22*dpi &&
                Math.Abs(b.Left-edit.Right-14*dpi)<13*dpi &&
                b.Bottom<=edit.Top && edit.Top-b.Bottom<80*dpi;
        }
        static void Discover(IntPtr host, Rectangle parent, double dpi) {
            lastHost = host;
            field = pill = reset = activityMode = null;
            var root = AutomationElement.FromHandle(host);
            var controls = root.FindAll(TreeScope.Descendants, new OrCondition(
                new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit),
                new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button)));
            var candidates = new List<AutomationElement>();
            foreach(AutomationElement e in controls) {
                var b=Rect(e);
                if (b.Y < parent.Bottom-640*dpi || b.Y > parent.Bottom || b.IsEmpty) continue;
                if (e.Current.ControlType == ControlType.Edit) {
                    if (Fits(b,parent,dpi) && (field == null || Agent(e.Current.Name) != "")) field = e;
                } else if (b.Width < 235*dpi && b.Height <= 48*dpi) candidates.Add(e);
            }
            if (field == null) return;
            var edit = Rect(field);
            foreach (var e in candidates) {
                if (Near(Rect(e),edit,dpi) && IsMode(e.Current.Name)) pill = e;
                if (BesideActivity(Rect(e),edit,dpi) && IsMode(e.Current.Name)) activityMode = e;
            }
            if (pill == null) return;
            var p=Rect(pill);
            foreach (var e in candidates) {
                var b=Rect(e);
                if (Math.Abs(b.Left-p.Right) < 3*dpi && Math.Abs(b.Top-p.Top)<3*dpi && b.Width<45*dpi) reset=e;
            }
        }
        static ValuePattern WritableField(AutomationElement input) {
            object pattern;
            if (input != null && input.Current.IsEnabled && input.TryGetCurrentPattern(ValuePattern.Pattern, out pattern)) {
                var v = (ValuePattern)pattern;
                if(!v.Current.IsReadOnly) return v;
            }
            return null;
        }
        internal static Seat Locate(IntPtr host, bool renew) {
            var parent=Client(host);
            var dpi=GetDpiForWindow(host)/96.0;
            try {
                if (renew || field == null || lastHost != host) Discover(host,parent,dpi);
                if (field == null) return null;
                var edit=Rect(field);
                if (!Fits(edit,parent,dpi)) { field=null; return null; }
                var name=Agent(field.Current.Name);
                var p=pill==null ? Rectangle.Empty : Rect(pill);
                var inline=pill!=null && Near(p,edit,dpi) && IsMode(pill.Current.Name);
                var busy=activityMode!=null && BesideActivity(Rect(activityMode),edit,dpi) && IsMode(activityMode.Current.Name);
                if (name.Length==0 && !inline && !busy) return null;
                var seat=new Seat { Parent=parent, Name=name, Scale=dpi, Inline=inline, Busy=busy, Writable=!busy && WritableField(field)!=null };
                int x,y,right;
                if (inline) {
                    int end=p.Right;
                    var z=reset==null ? Rectangle.Empty : Rect(reset);
                    if (Math.Abs(z.Left-end) < 3*dpi && Math.Abs(p.Top-z.Top)<3*dpi) end=z.Right;
                    x=end+(int)Math.Round(12*dpi);
                    right=edit.Right+(int)(47*dpi);
                    y=(int)Math.Round(p.Top+p.Height/2.0-21*dpi);
                } else {
                    // A running turn may replace the permission row. Use the side gutter or step aside.
                    x=edit.Right+(int)(60*dpi);
                    right=parent.Right-(int)(8*dpi);
                    y=edit.Bottom-(int)Math.Round(39*dpi);
                }
                int width=(int)Math.Min(Math.Floor((right-x)/dpi),376);
                if(width<42 || y < parent.Top+60*dpi) return null;
                if(width<236) {
                    // The popup still needs the full width. Clip only the small record at rest.
                    seat.Compact=true;
                    width=(int)Math.Min(Math.Floor((x-parent.Left)/dpi)+42,376);
                    x-=(int)Math.Ceiling((width-42)*dpi);
                }
                seat.Bar=new Rectangle(x,y,(int)Math.Ceiling(width*dpi),(int)Math.Ceiling(42*dpi));
                return seat;
            } catch (ElementNotAvailableException) { field=null; return null; }
        }
        // Only reached on a user click. Never simulate Enter, paste, or change a nonempty draft.
        internal static async Task<string> Draft(IntPtr host,string expected,string text) {
            var input=field;
            if (input==null || lastHost!=host || !Fits(Rect(input),Client(host),GetDpiForWindow(host)/96.0)
                || String.IsNullOrEmpty(expected) || Agent(input.Current.Name)!=expected)
                return "changed";
            var value=WritableField(input);
            if (value==null) return "unsupported";
            if (value.Current.Value==text) return "filled";
            if (input!=field || Agent(input.Current.Name)!=expected) return "changed";
            return await FillEmpty(()=>value.Current.Value, value.SetValue, text);
        }

        // A Flutter semantics update may arrive several frames after SetValue returns.
        // Never repeat the write. Stop if the user started editing the field.
        internal static async Task<string> FillEmpty(Func<string> read, Action<string> write, string text) {
            if (!String.IsNullOrEmpty(read())) return "occupied";
            write(text);
            foreach (int wait in new[]{70,120,220,380,500}) {
                await Task.Delay(wait);
                var result=read();
                if (result==text) return "filled";
                if (!String.IsNullOrEmpty(result)) return "occupied";
            }
            return "unconfirmed";
        }
    }
}
