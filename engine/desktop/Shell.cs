using System;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Markup;
using System.Windows.Media;
using Forms=System.Windows.Forms;

[assembly:AssemblyTitle("Viola")]
[assembly:AssemblyProduct("Viola")]
[assembly:AssemblyVersion("0.1.0.0")]

/// Viola's window: the chat with its History, Glide's button, and Settings. All the work is done by the brain (Brain.cs).
internal partial class Shell {
    readonly Window window;
    readonly Brain brain;
    readonly bool preview;
    Said status=new Said();
    bool live,closing,asking;
    string page="Home";
    Forms.NotifyIcon tray;
    GlideBubble bubble;DateTime flew;

    T Find<T>(string name) where T:class{return (T)window.FindName(name);}
    Button Btn(string n){return Find<Button>(n);}
    TextBlock Text(string n){return Find<TextBlock>(n);}
    TextBox Goal{get{return Find<TextBox>("Goal");}}
    static Brush Ink(string hex){return Look.Ink(hex);}

    internal Shell(bool preview){
        this.preview=preview;
        using(var s=typeof(Shell).Assembly.GetManifestResourceStream("Shell.xaml"))window=(Window)XamlReader.Load(s);
        window.Icon=Look.Png("viola_mark_64.png");
        Find<Image>("BrandMark").Source=Look.Png("viola_mark_64.png");
        Find<Image>("HeroMark").Source=Look.Png("viola_mark_256.png");
        Find<Image>("GlideMark").Source=Look.Png("glide_64.png");
        Look.Dark(window);
        Btn("Settings").Content=Look.Glyph("\uE713",17,"#BFC0C6");
        Btn("Settings").Click+=(s,e)=>Page(page=="Settings"?"Home":"Settings");
        Btn("NewChat").Click+=(s,e)=>Fresh();
        Btn("Model").Click+=(s,e)=>Page("Settings");
        Btn("Toggle").Click+=(s,e)=>{if(live)StopGlide();else StartGlide();};
        Btn("Run").Click+=(s,e)=>Send();
        Goal.TextChanged+=(s,e)=>Text("Placeholder").Visibility=Goal.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
        Goal.GotKeyboardFocus+=(s,e)=>Find<Border>("InputCard").BorderBrush=Ink("#6A6290");
        Goal.LostKeyboardFocus+=(s,e)=>Find<Border>("InputCard").BorderBrush=Ink("#3B3D43");
        Goal.PreviewKeyDown+=(s,e)=>{if(e.Key==Key.Return&&Keyboard.Modifiers!=ModifierKeys.Shift){e.Handled=true;Send();}};
        Find<TextBox>("SearchBox").TextChanged+=(s,e)=>{
            Text("SearchHint").Visibility=Find<TextBox>("SearchBox").Text.Length==0?Visibility.Visible:Visibility.Collapsed;ShowThreads();
        };
        window.PreviewKeyDown+=(s,e)=>{
            if(e.Key==Key.N&&Keyboard.Modifiers==ModifierKeys.Control){e.Handled=true;Fresh();}
            if(e.Key==Key.Escape&&page=="Settings"){e.Handled=true;Page("Home");}
        };
        foreach(var idea in new[]{new[]{"icon_globe_24.png","Find and compare online","Find the three best rated wireless mice under 2,000 rupees and compare them"},
            new[]{"icon_folder_24.png","Tidy up a folder","Open my Downloads folder and show the largest files first"},
            new[]{"icon_sparkles_24.png","Work in an app","Open Calculator and work out 18% of 2,450"}}){
            string task=idea[2];
            var row=new StackPanel{Orientation=Orientation.Horizontal};
            row.Children.Add(Look.Picture(idea[0],18,18));var label=Look.Words(idea[1],13,"#DCDDE2");label.Margin=new Thickness(9,0,0,0);row.Children.Add(label);
            var b=Look.Press("",()=>{Goal.Text=task;Goal.CaretIndex=task.Length;Goal.Focus();});b.Content=row;b.Margin=new Thickness(4,3,4,3);
            Find<WrapPanel>("Suggestions").Children.Add(b);
        }
        Btn("Phone").Click+=(s,e)=>{if(status.Part("phone").Is("paired"))Page("Settings");else ConnectPhone();};
        Page("Home");
        if(preview){Update();return;}
        brain=new Brain(window.Dispatcher){Happened=Happened};
        brain.Reachable=async on=>{if(on){await Refresh();LoadThreads();}else{live=false;Update();}};
        window.Closing+=(s,e)=>{if(!closing){e.Cancel=true;window.Hide();TrayHint();}}; // stays ready beside the clock
        window.Closed+=(s,e)=>End();
        window.SourceInitialized+=(s,e)=>HotKey();
        Tray();Update();
        brain.Start();
    }

    // ── What the brain tells ─────────────────────────────────────────────────
    internal async Task Refresh(bool told=false){
        var s=await brain.Ask(new{op="status"});
        if(s.ContainsKey("error")||closing)return;
        bool same=told&&Same(s,status);
        status=s;live=s.Is("live");Update();
        if(page=="Settings"&&!same)Page("Settings"); // the phone often tells the same twice: what is being typed there stays
    }
    static bool Same(Said a,Said b){var j=new System.Web.Script.Serialization.JavaScriptSerializer();return j.Serialize(a)==j.Serialize(b);}
    void Happened(Said e){
        string kind=e.Text("kind");
        if(kind=="glide"){
            bool was=live;live=e.Is("on");
            if(live&&!was&&window.IsVisible&&window.WindowState!=WindowState.Minimized)StepAside();
            if(!live){if(bubble!=null)bubble.Cancel();if(was)Return();}
            Update();
        }else if(kind=="threads")LoadThreads();
        else if(kind=="phone"||kind=="claude"){var _=Refresh(true);}
        else ChatEvent(kind,e);
    }

    void Update(){
        var keys=status.Rows("keys");
        string who=status.Text("name");
        Text("Who").Text=who.Length>0?who:"You";
        bool paid=status.Text("mode")=="paid";
        Text("ModelLabel").Text=keys.Count==0?(status.Count==0?"Starting…":"Add an AI key"):keys[0].Text("state")=="plan"?"Using ChatGPT plan":keys[0].Text("name")+"  ·  "+(keys[0].Text("state")=="local"?"on this PC":paid?"Paid":"Free");
        Text("Title").Text=who.Length>0?"What can I do for you, "+who+"?":"What can I do for you?";
        Text("Hint").Text=live?"Glide is on. Type what you want here or in the bar at the top.":"Ask me anything, or tell me what to do on your screen.";
        Text("Privacy").Text=live?"Glide is on  ·  it can see your screen":"Glide is off";
        Find<System.Windows.Shapes.Ellipse>("FooterDot").Fill=Ink(live?"#87C39D":"#7C7E88");
        Text("ToggleText").Text=live?"Stop Glide":"Start Glide";
        Text("ToggleText").Foreground=Ink(live?"#C9BDFB":"#A9AAB2");
        Text("ToggleIcon").Visibility=live?Visibility.Collapsed:Visibility.Visible;
        Find<System.Windows.Shapes.Rectangle>("ToggleStop").Visibility=live?Visibility.Visible:Visibility.Collapsed;
        Btn("Toggle").ToolTip=live?"Viola stops seeing and using your screen":"Viola sees your screen and works on it until you stop";
        System.Windows.Automation.AutomationProperties.SetName(Btn("Toggle"),live?"Stop Glide":"Start Glide");
        Btn("Toggle").Background=Ink(live?"#2E2A40":"#2B2C32");Btn("Toggle").BorderBrush=Ink(live?"#6A5BB0":"#40414A");
        var phone=status.Part("phone");
        Text("DeviceLabel").Text=phone.Is("on")?"This PC and phone":"This PC";
        Btn("Phone").Visibility=(preview||phone.Is("can"))&&!phone.Is("on")?Visibility.Visible:Visibility.Collapsed;
        Text("PhoneText").Text=phone.Is("paired")?"Phone not found":"Connect a phone";
        Btn("Run").Content=asking?"…":"↑";Btn("Run").IsEnabled=!asking;
        if(tray!=null)tray.Text=live?"Viola · Glide is on":"Viola";
        Find<System.Windows.Shapes.Ellipse>("HeroHalo").Stroke=Ink(live?"#6FA889":"#34323F");
    }

    Welcome pairing;
    /// The code for the Viola app on the phone, in its own small window.
    internal void ConnectPhone(){
        if(preview)return;
        if(pairing!=null){pairing.Front();return;}
        pairing=new Welcome(brain,status,false){PhoneOnly=true};
        pairing.Done=async g=>{pairing=null;await Refresh();};
        pairing.Show();
    }

    // ── Glide ────────────────────────────────────────────────────────────────
    /// At once: the bubble leaves the button for the top of the screen, the window steps aside, the brain starts Glide.
    internal async void StartGlide(){
        if(preview||live)return;
        if(status.Count>0&&status.Text("needs").Length>0){Show();Page("Settings");Say(KeyForm.First);return;}
        if(status.Count>0&&!status.Is("consent")){Show();Page("Settings");Say("Allow Viola to see and use this screen first.");return;}
        Fly();
        var r=await brain.Ask(new{op="glide"});
        string error=r.Text("error"),said=r.Text("text");
        if(error.Length==0&&r.Is("ok"))return;
        if(bubble!=null)bubble.Cancel();
        await Refresh();Return();
        if(error=="key"||error=="consent"){Page("Settings");Say(error=="key"?KeyForm.First:"Allow Viola to see and use this screen first.");}
        else Say(error.Length>0?error:said);
    }
    async void StopGlide(){await brain.Ask(new{op="stop"});await Refresh();}
    void Fly(){
        var from=new Point(0,0);double size=36,scale=1;bool seen=window.IsVisible&&window.WindowState!=WindowState.Minimized;
        var mark=Find<Image>("GlideMark");
        if(seen){
            from=mark.PointToScreen(new Point(mark.ActualWidth/2,mark.ActualHeight/2));
            var source=PresentationSource.FromVisual(window);if(source!=null)scale=source.CompositionTarget.TransformToDevice.M11;
        }else{
            var p=Forms.Cursor.Position;from=new Point(p.X,p.Y);
            using(var g=System.Drawing.Graphics.FromHwnd(IntPtr.Zero))scale=g.DpiX/96.0;
        }
        flew=DateTime.UtcNow;
        bubble=GlideBubble.Fly(from,size,scale,Look.Calm);
        if(seen)window.WindowState=WindowState.Minimized;
    }
    void StepAside(){if((DateTime.UtcNow-flew).TotalSeconds>5)Fly();else window.WindowState=WindowState.Minimized;} // a task from the chat started it
    void Return(){if(window.IsVisible&&window.WindowState==WindowState.Minimized){window.WindowState=WindowState.Normal;}}

    // ── Window, tray, hot key ────────────────────────────────────────────────
    internal void Show(){window.Show();if(window.WindowState==WindowState.Minimized)window.WindowState=WindowState.Normal;window.Activate();}
    static System.Drawing.Icon Icon(string name){using(var s=typeof(Shell).Assembly.GetManifestResourceStream(name))return new System.Drawing.Icon(s);}
    void Tray(){
        tray=new Forms.NotifyIcon{Icon=Icon("viola_tray_idle.ico"),Text="Viola",Visible=true};
        var menu=new Forms.ContextMenu();
        menu.MenuItems.Add("Open Viola",(s,e)=>Show());
        var glide=menu.MenuItems.Add("Start Glide",(s,e)=>{if(live)StopGlide();else StartGlide();});
        menu.MenuItems.Add("Connect a phone",(s,e)=>ConnectPhone());
        menu.MenuItems.Add("-");menu.MenuItems.Add("Quit Viola",(s,e)=>Quit());
        menu.Popup+=(s,e)=>glide.Text=live?"Stop Glide":"Start Glide";
        tray.ContextMenu=menu;tray.MouseClick+=(s,e)=>{if(e.Button==Forms.MouseButtons.Left)Show();};
    }
    void TrayHint(){
        var once=System.IO.Path.Combine(Brain.Data,"tray.hint");
        if(File.Exists(once))return;
        try{File.WriteAllText(once,"");}catch{}
        tray.ShowBalloonTip(4000,"Viola stays ready","It is beside the clock. Right-click it to quit.",Forms.ToolTipIcon.None);
    }
    [DllImport("user32.dll")]static extern bool RegisterHotKey(IntPtr h,int id,uint mods,uint key);
    void HotKey(){
        var h=new WindowInteropHelper(window).Handle;
        HwndSource.FromHwnd(h).AddHook((IntPtr hwnd,int msg,IntPtr w,IntPtr l,ref bool done)=>{
            if(msg==0x0312&&w.ToInt32()==71){done=true;if(live)StopGlide();else StartGlide();}
            return IntPtr.Zero;
        });
        hotKey=RegisterHotKey(h,71,0x0001|0x0008|0x4000,0x56); // Win+Alt+V; another program may have it already
    }
    bool hotKey;
    internal void Quit(){closing=true;window.Close();}
    void End(){
        closing=true;
        if(tray!=null){tray.Visible=false;tray.Dispose();}
        brain.End();Application.Current.Shutdown();
    }

    // ── Start ────────────────────────────────────────────────────────────────
    static bool Signal(string name){
        EventWaitHandle e;
        if(!EventWaitHandle.TryOpenExisting(@"Local\"+Brain.Tag+name,out e))return false;
        using(e)e.Set();
        return true;
    }
    [STAThread]public static int Main(string[] args){
        string first=args.Length>0?args[0]:"";
        AppDomain.CurrentDomain.UnhandledException+=(s,e)=>Brain.Log("crash: "+e.ExceptionObject);
        if(first=="--preview"){
            try{Look.Still=true;Look.Load();new Shell(true).Preview(args);return 0;}
            catch(Exception ex){File.WriteAllText(args[1]+".error",ex.ToString());return 1;}
        }
        if(first=="--quit"){Signal("Quit");return 0;}
        if(first=="--ears")return Ears.Listen();
        bool mine;
        using(var gate=new Mutex(true,@"Local\"+Brain.Tag+"Window",out mine)){
            if(!mine){Signal(first=="--glide"?"Glide":"Open");return 0;}
            using(var open=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\"+Brain.Tag+"Open"))
            using(var glide=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\"+Brain.Tag+"Glide"))
            using(var quit=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\"+Brain.Tag+"Quit")){
                try{
                    Look.Load();
                    var app=Application.Current;app.ShutdownMode=ShutdownMode.OnExplicitShutdown;
                    app.DispatcherUnhandledException+=(s,e)=>{Brain.Log("error: "+e.Exception);e.Handled=true;};
                    var shell=new Shell(false);
                    Action<EventWaitHandle,Action> on=(h,a)=>ThreadPool.RegisterWaitForSingleObject(h,(s,t)=>app.Dispatcher.BeginInvoke(a),null,Timeout.Infinite,false);
                    on(open,()=>shell.Front());on(glide,()=>{if(!shell.live)shell.StartGlide();});on(quit,()=>shell.Quit());
                    app.Dispatcher.BeginInvoke(new Action(()=>shell.Begin(first,args)));
                    return app.Run();
                }catch(Exception ex){Brain.Log("start: "+ex);MessageBox.Show(ex.Message,"Viola");return 1;}
            }
        }
    }
    Welcome welcome;
    void Front(){if(welcome!=null)welcome.Front();else Show();}
    void Greet(string known,bool installed){
        welcome=new Welcome(brain,status,installed);
        welcome.Done=async glide=>{welcome=null;await Refresh();try{if(status.Is("setup"))File.WriteAllText(known,"");}catch{}Show();if(glide){await Task.Delay(300);StartGlide();}};
        welcome.Show();
    }
    async void Begin(string how,string[] args){
        new WindowInteropHelper(window).EnsureHandle(); // the hot key works before the window was ever shown
        if(how=="--quiet")return; // started with Windows: only beside the clock
        string known=System.IO.Path.Combine(Brain.Data,"set.up"); // set up before: the window opens at once, the brain comes a moment later
        if(how==""&&File.Exists(known))Show();
        if(how=="--welcome")Greet(known,true); // straight from the setup program: the first page is there while the brain starts
        await Refresh();
        if(status.Is("setup"))try{File.WriteAllText(known,"");}catch{}
        if(status.Count==0){Show();Say("Viola’s brain didn’t start. "+(await brain.Ask(new{op="status"})).Text("error"));return;}
        if(welcome!=null){welcome.Know(status);return;}
        if(!status.Is("setup")){Greet(known,false);return;}
        if(how=="--glide")StartGlide();else if(!window.IsVisible)Show();
    }
}
