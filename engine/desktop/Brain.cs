using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Threading;

/// What the brain answered: a dictionary with safe reads.
internal sealed class Said:Dictionary<string,object>{
    internal string Text(string k){object v;return TryGetValue(k,out v)&&v!=null?Convert.ToString(v):"";}
    internal bool Is(string k){object v;return TryGetValue(k,out v)&&v is bool&&(bool)v;}
    internal double Number(string k){object v;return TryGetValue(k,out v)&&v!=null?Convert.ToDouble(v,System.Globalization.CultureInfo.InvariantCulture):0;}
    internal List<Said> Rows(string k){
        var rows=new List<Said>();object v;
        if(TryGetValue(k,out v)&&v is IEnumerable)foreach(var x in (IEnumerable)v){var d=x as Dictionary<string,object>;if(d!=null)rows.Add(From(d));}
        return rows;
    }
    internal Said Part(string k){object v;return TryGetValue(k,out v)&&v is Dictionary<string,object>?From((Dictionary<string,object>)v):new Said();}
    internal static Said From(Dictionary<string,object> d){var s=new Said();foreach(var p in d)s[p.Key]=p.Value;return s;}
}

/// The brain (agent/viola_local.py) next to this window: starts it, asks it, and hears what happens. Only this PC, only this
/// Windows user: a loopback port and a secret from link.json. It ends when this program ends.
internal sealed class Brain {
    internal static readonly string Tag=Environment.GetEnvironmentVariable("VIOLA_TAG")??"ViolaApp";
    internal static readonly string Data=Environment.GetEnvironmentVariable("VIOLA_DATA")??Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ViolaApp");
    static readonly string Here=AppDomain.CurrentDomain.BaseDirectory;
    static readonly HttpClient http=new HttpClient(new HttpClientHandler{UseProxy=false}){Timeout=TimeSpan.FromSeconds(60)};
    readonly JavaScriptSerializer json=new JavaScriptSerializer{MaxJsonLength=20000000};
    readonly Dispatcher ui;
    internal Action<Said> Happened;       // on the window's thread
    internal Action<bool> Reachable;      // the same
    Process proc;
    volatile bool over;
    string address,secret;
    DateTime started;

    internal Brain(Dispatcher ui){this.ui=ui;}

    static string Agent(){
        foreach(var p in new[]{Environment.GetEnvironmentVariable("VIOLA_AGENT"),Path.Combine(Here,"agent"),Path.Combine(Here,"..","agent"),Path.Combine(Here,"..","..","agent")})
            if(!String.IsNullOrEmpty(p)&&File.Exists(Path.Combine(p,"viola_local.py")))return Path.GetFullPath(p);
        throw new FileNotFoundException("The agent folder is missing. Please run the setup again.");
    }
    static string Python(){
        foreach(var p in new[]{Path.Combine(Here,"python","pythonw.exe"),Environment.GetEnvironmentVariable("VIOLA_PYTHON")})
            if(!String.IsNullOrEmpty(p)&&File.Exists(p))return p;
        throw new FileNotFoundException("Python is missing. Please run the setup again, or set VIOLA_PYTHON to pythonw.exe (3.10 or newer).");
    }
    bool Link(){
        try{
            var d=json.Deserialize<Dictionary<string,object>>(File.ReadAllText(Path.Combine(Data,"link.json")));
            address="http://127.0.0.1:"+d["port"]+"/";secret=Convert.ToString(d["secret"]);
            Process.GetProcessById(Convert.ToInt32(d["pid"])).Dispose(); // a file left by a crash points at nothing
            return true;
        }catch{address=null;return false;}
    }
    void Launch(){
        if(proc!=null){try{if(!proc.HasExited)return;}catch{}}
        if((DateTime.UtcNow-started).TotalSeconds<3)return; // it just ended: not again and again
        started=DateTime.UtcNow;
        var agent=Agent();
        var info=new ProcessStartInfo(Python(),"-X utf8 viola_local.py"){WorkingDirectory=agent,UseShellExecute=false,CreateNoWindow=true};
        info.EnvironmentVariables["VIOLA_PARENT"]=Process.GetCurrentProcess().Id.ToString();
        info.EnvironmentVariables["VIOLA_DATA"]=Data;info.EnvironmentVariables["VIOLA_TAG"]=Tag;info.EnvironmentVariables["VIOLA_LOG"]="file";
        if(File.Exists(Path.Combine(Here,"viola.exe")))info.EnvironmentVariables["VIOLA_ENGINE"]=Path.Combine(Here,"viola.exe");
        info.EnvironmentVariables["PYTHONPYCACHEPREFIX"]=Path.Combine(Data,"cache"); // compiled files: a quick start, and the program folder stays as installed
        info.EnvironmentVariables.Remove("PYTHONHOME");info.EnvironmentVariables.Remove("PYTHONPATH");
        proc=Process.Start(info);
    }

    /// Is the brain there? If not, starts it. Reads files and starts a program, so never on the window's thread.
    readonly object gate=new object();
    bool Up(){lock(gate){if(address!=null||Link())return true;Launch();return false;}}

    async Task<Said> Post(object what,int seconds){
        if(address==null&&!Link())throw new IOException("Viola is still starting.");
        using(var m=new HttpRequestMessage(HttpMethod.Post,address))
        using(var limit=new CancellationTokenSource(seconds*1000)){
            m.Headers.Add("X-Viola",secret);m.Content=new StringContent(json.Serialize(what),Encoding.UTF8,"application/json");
            using(var r=await http.SendAsync(m,limit.Token).ConfigureAwait(false)){
                var text=await r.Content.ReadAsStringAsync().ConfigureAwait(false);
                if((int)r.StatusCode==403){address=null;throw new IOException("Viola was restarted.");}
                return Said.From(json.Deserialize<Dictionary<string,object>>(text));
            }
        }
    }
    /// One request. Waits while the brain is starting; an error comes back as {"error": "..."}, never as an exception.
    internal async Task<Said> Ask(object what,int seconds=40){
        var end=DateTime.UtcNow.AddSeconds(15);string why="";
        while(!over){
            bool sent=false;
            try{
                if(address!=null||await Task.Run(new Func<bool>(Up))){sent=true;return await Post(what,seconds);}
                why="Viola didn’t start.";
            }catch(HttpRequestException){address=null;why="Viola didn’t answer.";} // not running any more: nothing was done
            catch(Exception ex){if(sent)return new Said{{"error",ex is TaskCanceledException?"That took too long.":ex.Message}};why=ex.Message;}
            if(DateTime.UtcNow>end)break;
            await Task.Delay(40);
        }
        return new Said{{"error",why}};
    }

    /// Starts the brain and keeps listening to it.
    internal void Start(){
        var t=new Thread(()=>{
            double last=-1;bool up=false;int failed=0;
            while(!over){
                try{
                    if(!Up()){Thread.Sleep(30);if(++failed>300&&up){up=false;Tell(()=>{if(Reachable!=null)Reachable(false);});}continue;}
                    var r=last<0?Post(new{op="events",after=0,wait=0},10).Result:Post(new{op="events",after=(long)last,wait=25},40).Result;
                    failed=0;
                    if(!up){up=true;Tell(()=>{if(Reachable!=null)Reachable(true);});}
                    if(last>=0)foreach(var e in r.Rows("events")){var x=e;Tell(()=>{if(Happened!=null)Happened(x);});}
                    last=r.Number("n");
                }catch(Exception ex){
                    address=null;last=-1;
                    if(failed++==0)Log("events: "+(ex.InnerException??ex).Message);
                    if(up){up=false;Tell(()=>{if(Reachable!=null)Reachable(false);});}
                    Thread.Sleep(200);
                }
            }
        }){IsBackground=true,Name="viola-events"};
        t.Start();
    }
    void Tell(Action a){if(!over)ui.BeginInvoke(a);}
    internal void End(){
        over=true;
        try{if(address!=null||Link())Post(new{op="quit"},2).Wait(1500);}catch{}
    }
    internal static void Log(string text){
        try{Directory.CreateDirectory(Data);File.AppendAllText(Path.Combine(Data,"window.log"),DateTime.Now.ToString("MM-dd HH:mm:ss")+" "+text+"\r\n");}catch{}
    }
}
