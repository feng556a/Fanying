using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;

class Cli {
    // Windows command line escaping, including empty strings and trailing backslashes.
    static string Quote(string s) {
        var result=new StringBuilder("\"");
        int n=0;
        foreach (char c in s) {
            if (c=='\\') { n++; continue; }
            result.Append('\\',c=='"'?2*n+1:n);
            result.Append(c);
            n=0;
        }
        result.Append('\\',n*2);
        return result.Append('"').ToString();
    }
    static int Main(string[] args) {
        string python=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,@"runtime\python.exe");
        var start=new ProcessStartInfo(python,"-I -X utf8 -B -m qqm_agent "+string.Join(" ",args.Select(Quote)));
        start.UseShellExecute=false;
        using(var p=Process.Start(start)) {p.WaitForExit(); return p.ExitCode;}
    }
}
