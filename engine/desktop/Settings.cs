using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using Microsoft.Win32;

/// Sign in with a ChatGPT plan, or paste a key and find out what it can do. The same form in the welcome steps and in Settings.
internal sealed class KeyForm {
    internal readonly StackPanel View=new StackPanel();
    readonly PasswordBox box=new PasswordBox();
    readonly TextBlock says=Look.Words("",13.5,"#A9AAB2");
    readonly WrapPanel which=new WrapPanel{Visibility=Visibility.Collapsed,Margin=new Thickness(0,8,0,0)};
    readonly Brain brain;bool busy;
    internal Action<Said> Good;internal Action<bool> Busy;
    static readonly string[][] Providers={new[]{"gemini","Google Gemini","https://aistudio.google.com/apikey"},new[]{"groq","Groq","https://console.groq.com/keys"},
        new[]{"openai","OpenAI","https://platform.openai.com/api-keys"},new[]{"anthropic","Anthropic","https://console.anthropic.com/settings/keys"},new[]{"openrouter","OpenRouter","https://openrouter.ai/keys"}};

    internal const string First="Glide needs one free key first, from Gemini or Groq. It listens to you and does your tasks.";
    readonly StackPanel need=new StackPanel{Margin=new Thickness(0,0,0,4)};
    /// The two free keys to choose one from, with where to get them.
    internal void Need(string needs){
        need.Children.Clear();
        for(int i=0;i<2;i++){
            bool there=!(","+needs+",").Contains(","+Providers[i][0]+",");string url=Providers[i][2];
            var row=new DockPanel{Margin=new Thickness(2,0,0,12)};
            var mark=Look.Glyph(there?"\uE73E":"\uE8D7",13,there?"#87C39D":"#B3A4F6");mark.Width=26;mark.VerticalAlignment=VerticalAlignment.Center;row.Children.Add(mark);
            FrameworkElement right;
            if(there)right=Look.Words("Connected",13,"#87C39D");
            else right=Look.Press("Get a free key",()=>{try{Process.Start(url);}catch{}});
            right.VerticalAlignment=VerticalAlignment.Center;DockPanel.SetDock(right,Dock.Right);row.Children.Add(right);
            var t=Look.Words(Providers[i][1],14.5,"#EDEDF0",true);t.VerticalAlignment=VerticalAlignment.Center;row.Children.Add(t);
            need.Children.Add(row);
        }
    }

    /// needs: "gemini,groq" while there is neither (null: that part isn't shown); more: also Claude, ChatGPT and paid keys.
    internal KeyForm(Brain brain,string needs=null,bool more=true){
        this.brain=brain;
        if(needs!=null){Need(needs);View.Children.Add(need);}
        var hint=Look.Words("Paste your API key",14,"#7C7E88");hint.IsHitTestVisible=false;hint.VerticalAlignment=VerticalAlignment.Center;hint.Margin=new Thickness(3,0,0,0);
        box.BorderThickness=new Thickness(0);box.Background=Brushes.Transparent;box.Foreground=Look.Ink("#EDEDF0");box.FontSize=14.5;box.VerticalContentAlignment=VerticalAlignment.Center;box.CaretBrush=Look.Ink("#EDEDF0");
        System.Windows.Automation.AutomationProperties.SetName(box,"API key");
        var g=new Grid();g.Children.Add(hint);g.Children.Add(box);
        var frame=new Border{Child=g,Height=44,CornerRadius=new CornerRadius(11),Background=Look.Ink("#24262B"),BorderBrush=Look.Ink("#3B3D43"),BorderThickness=new Thickness(1),Padding=new Thickness(12,0,12,0)};
        box.GotKeyboardFocus+=(s,e)=>frame.BorderBrush=Look.Ink("#8E80D8");box.LostKeyboardFocus+=(s,e)=>frame.BorderBrush=Look.Ink("#3B3D43");
        box.PasswordChanged+=(s,e)=>{hint.Visibility=box.Password.Length==0?Visibility.Visible:Visibility.Collapsed;which.Visibility=Visibility.Collapsed;says.Text="";};
        plans=new StackPanel();
        var why=Look.Words("For better results, connect Claude or ChatGPT",14.5,"#EDEDF0",true);why.Margin=new Thickness(0,0,0,10);plans.Children.Add(why);
        var two=new Grid();two.ColumnDefinitions.Add(new ColumnDefinition());two.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(10)});two.ColumnDefinitions.Add(new ColumnDefinition());
        claude=Look.Press("Connect Claude",()=>Choose(true));chatgpt=Look.Press("Connect ChatGPT",()=>Choose(false));
        foreach(var b in new[]{claude,chatgpt}){b.HorizontalAlignment=HorizontalAlignment.Stretch;b.Height=44;two.Children.Add(b);}
        Grid.SetColumn(chatgpt,2);plans.Children.Add(two);
        planSays=Look.Words("",13,"#A9AAB2");planSays.Margin=new Thickness(3,10,0,0);planSays.Visibility=Visibility.Collapsed;plans.Children.Add(planSays);
        go=Look.Press("",()=>{if(forClaude)AddToClaude();else SignIn();},true);go.Margin=new Thickness(0,10,0,0);go.Visibility=Visibility.Collapsed;plans.Children.Add(go);
        if(more){
            View.Children.Add(plans);
            var or=Look.Words(needs==null?"or paste a key":"or paste a key",13,"#7C7E88");or.Margin=new Thickness(3,16,0,8);View.Children.Add(or);
        }
        View.Children.Add(frame);
        says.Margin=new Thickness(3,9,0,0);View.Children.Add(says);View.Children.Add(which);
        foreach(var p in Providers){string id=p[0];var b=Look.Press(p[1],()=>Check(id));b.Margin=new Thickness(0,0,8,8);which.Children.Add(b);}
        if(more){if(needs==null)View.Children.Add(Links("Free:",0,2));View.Children.Add(Links("Paid by use:",2,5));
            if(needs==null){var own=Look.Words("Your own AI server (LM Studio, DeepSeek and others): paste its address. If it needs a key, add a space and the key.",13,"#9698A3");own.Margin=new Thickness(3,10,0,0);own.TextWrapping=TextWrapping.Wrap;View.Children.Add(own);}}
    }
    static UIElement Links(string label,int from,int to){
        var row=new WrapPanel{Margin=new Thickness(3,10,0,0)};
        var t=Look.Words(label,13,"#9698A3");t.Margin=new Thickness(0,0,6,0);row.Children.Add(t);
        for(int i=from;i<to;i++){
            string url=Providers[i][2];
            var link=new TextBlock{Text=Providers[i][1],FontSize=13,Foreground=Look.Ink("#C9BDFB"),Cursor=System.Windows.Input.Cursors.Hand,Margin=new Thickness(6,0,8,0),TextDecorations=TextDecorations.Underline,ToolTip=url};
            link.MouseLeftButtonUp+=(s,e)=>{try{Process.Start(url);}catch{}};row.Children.Add(link);
        }
        return row;
    }
    readonly StackPanel plans;readonly Button claude,chatgpt,go;readonly TextBlock planSays;bool signing,forClaude,linked;
    const string ClaudeHint="Anthropic doesn't let other apps sign in with a Claude plan, so this works the other way round: you add Viola to the Claude app and give your tasks there. Claude then uses this PC and your paired phone through Glide. What you say to Glide itself doesn't go to Claude.";
    const string ChatHint="You sign in on OpenAI's page and allow Viola to use your plan (Plus, Pro, Business). Viola never sees your password. It works in Viola, on this PC and on your phone.";
    void Choose(bool forClaude){
        if(signing)return;
        this.forClaude=forClaude;claude.Opacity=forClaude?1:.6;chatgpt.Opacity=forClaude?.6:1;
        go.Visibility=planSays.Visibility=Visibility.Visible;Rest(forClaude?linked?LinkedHint:ClaudeHint:ChatHint,"#A9AAB2");
    }
    const string LinkedHint="Claude is connected. Give it a task in the Claude app and keep Viola open. If you removed Viola there, add it again.";
    /// The Claude app has started Viola's extension, so Viola is added there.
    internal void HasClaude(){linked=true;claude.Content="Claude connected";if(forClaude&&planSays.Visibility==Visibility.Visible){Rest(LinkedHint,"#87C39D");go.Visibility=Visibility.Collapsed;}}
    internal Action Linked;
    /// The steps are on the screen: wait until the user has done them in the Claude app.
    async void WaitForClaude(){
        for(int i=0;i<400&&!linked;i++){
            await Task.Delay(1500);
            if(!View.IsLoaded)return;
            var r=await brain.Ask(new{op="status"});
            if(r.Is("claude")&&!linked){HasClaude();if(Linked!=null)Linked();}
        }
    }
    void Rest(string text,string color){go.Content=forClaude?linked?"Add it again":"Add Viola to Claude":"Continue with ChatGPT";planSays.Foreground=Look.Ink(color);planSays.Text=text;}
    async void AddToClaude(){
        if(brain==null||busy)return;
        var r=await brain.Ask(new{op="hands",@do="connect"});
        Rest(r.Text("text").Length>0?r.Text("text"):"That didn't work. Please try again.",r.Text("state")=="ok"?"#87C39D":"#F5C26B");
        if(r.Text("state")=="ok"){go.Visibility=Visibility.Collapsed;if(Claude!=null)Claude();if(!linked)WaitForClaude();} // the steps need the room; "Connect Claude" brings the button back
    }
    internal Action Claude;
    /// OpenAI's own page in the browser; Viola only waits for the answer and never sees the password.
    async void SignIn(){
        if(brain==null||busy)return;
        if(signing){signing=false;await brain.Ask(new{op="plan",@do="cancel"});Rest(ChatHint,"#A9AAB2");return;}
        signing=true;go.Content="Cancel";planSays.Foreground=Look.Ink("#A9AAB2");planSays.Text="Opening OpenAI's sign-in page in your browser…";
        var r=await brain.Ask(new{op="plan",@do="start"});
        while(signing&&r.Text("state")=="waiting"){planSays.Text=r.Text("text");await Task.Delay(700);r=await brain.Ask(new{op="plan"});}
        if(!signing)return;
        signing=false;bool ok=r.Text("state")=="ok";
        Rest(r.Text("text").Length>0?r.Text("text"):"That didn't work. Please try again.",ok?"#87C39D":"#F5C26B");
        if(ok&&Good!=null)Good(new Said{{"ok",true},{"state","plan"},{"provider","chatgpt"},{"name","ChatGPT plan"},{"text",r.Text("text")}});
    }
    /// ChatGPT is connected already: only Claude and the key are left.
    internal void HasPlan(){chatgpt.IsEnabled=false;chatgpt.Content="ChatGPT connected";}
    internal void Show(bool forClaude){Choose(forClaude);}
    internal void Focus(){box.Focus();}
    internal bool Done; // Claude was added: "Next" goes on without a key
    internal async void Check(string provider=""){
        if(busy||brain==null||Done&&box.Password.Length==0)return;
        if(box.Password.Trim().Length==0){says.Foreground=Look.Ink("#F5C26B");says.Text="Paste a key first.";return;}
        busy=true;if(Busy!=null)Busy(true);says.Foreground=Look.Ink("#A9AAB2");says.Text="Checking the key…";
        var r=await brain.Ask(new{op="check_key",key=box.Password,provider=provider,save=true});
        busy=false;if(Busy!=null)Busy(false);
        says.Foreground=Look.Ink(r.Is("ok")?"#87C39D":"#F5C26B");says.Text=r.Text("text").Length>0?r.Text("text"):r.Text("error");
        which.Visibility=r.Text("state")=="which"?Visibility.Visible:Visibility.Collapsed;
        if(r.Is("ok")){box.Clear();says.Text=r.Text("text");if(Good!=null)Good(r);}
    }
    internal void Sample(string text){says.Text=text;}
}

internal partial class Shell {
    StackPanel Body{get{return Find<StackPanel>("ContentList");}}

    StackPanel Card(string title,string text){
        var s=new StackPanel();
        s.Children.Add(Look.Words(title,16.5,"#EDEDF0",true));
        var p=Look.Words(text,14,"#A9AAB2");p.Margin=new Thickness(0,6,0,12);s.Children.Add(p);
        Body.Children.Add(new Border{Child=s,Style=Look.Of("Card")});
        return s;
    }

    DispatcherTimer toastOver;
    /// One line at the top of the page that goes away by itself.
    void Say(string text){
        Text("ToastText").Text=text;Find<Border>("Toast").Visibility=Visibility.Visible;Look.Rise(Find<Border>("Toast"),0,-8);
        if(toastOver!=null)toastOver.Stop();
        toastOver=new DispatcherTimer{Interval=TimeSpan.FromSeconds(7)};
        toastOver.Tick+=(s,e)=>{toastOver.Stop();Find<Border>("Toast").Visibility=Visibility.Collapsed;};toastOver.Start();
    }

    void Page(string name){
        page=name;bool home=name=="Home";
        Text("Page").Text=home?(chatTitle??"New conversation"):"Settings";
        Btn("Settings").Background=Ink(home?"Transparent":"#303138");
        Find<Grid>("Workspace").Visibility=home?Visibility.Visible:Visibility.Collapsed;
        Find<ScrollViewer>("Panel").Visibility=home?Visibility.Collapsed:Visibility.Visible;
        Body.Children.Clear();
        if(home)return;

        bool paid=status.Text("mode")=="paid";
        var keys=status.Rows("keys");
        var k=Card("Your AI",status.Text("needs").Length>0?KeyForm.First:keys.Exists(x=>x.Text("state")=="plan")?"Glide is ready.":status.Text("advice").Length>0?status.Text("advice"):paid?"Glide is ready.":"Gemini and Groq do every task, within their daily free limits.");
        foreach(var one in keys){
            string id=one.Text("provider");
            var row=new DockPanel{Margin=new Thickness(0,0,0,8),LastChildFill=true};
            var off=Look.Press("Remove",async()=>{status=await brain.Ask(new{op="forget_key",provider=id});await Refresh();});DockPanel.SetDock(off,Dock.Right);
            if(one.Text("state")!="local")row.Children.Add(off);
            var line=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
            line.Children.Add(new System.Windows.Shapes.Ellipse{Width=7,Height=7,Fill=Ink("#87C39D"),Margin=new Thickness(2,0,10,0),VerticalAlignment=VerticalAlignment.Center});
            line.Children.Add(Look.Words(one.Text("name"),14.5,"#EDEDF0",true));
            var plan=Look.Words(one.Text("state")=="plan"||one.Text("state")=="own"?one.Text("who"):one.Text("state")=="paid"?"Paid":one.Text("state")=="local"?"On this PC":"Free",13,"#A9AAB2");plan.Margin=new Thickness(10,1,0,0);line.Children.Add(plan);
            if(one.Text("state")=="plan"){
                var use=new TextBlock{Text="Manage usage",FontSize=13,Foreground=Ink("#C9BDFB"),Cursor=System.Windows.Input.Cursors.Hand,Margin=new Thickness(12,1,0,0),TextDecorations=TextDecorations.Underline};
                use.MouseLeftButtonUp+=(s,e)=>{try{Process.Start("https://chatgpt.com/settings/usage");}catch{}};line.Children.Add(use);
            }
            row.Children.Add(line);k.Children.Add(row);
        }
        if(status.Is("claude")){
            var line=new StackPanel{Orientation=Orientation.Horizontal,Margin=new Thickness(0,4,0,12)};
            line.Children.Add(new System.Windows.Shapes.Ellipse{Width=7,Height=7,Fill=Ink("#87C39D"),Margin=new Thickness(2,0,10,0),VerticalAlignment=VerticalAlignment.Center});
            line.Children.Add(Look.Words("Claude",14.5,"#EDEDF0",true));
            var how=Look.Words("You give the tasks in the Claude app",13,"#A9AAB2");how.Margin=new Thickness(10,1,0,0);line.Children.Add(how);k.Children.Add(line);
        }
        bool plan2=false;foreach(var one in keys)if(one.Text("state")=="plan")plan2=true;
        if(plan2&&status.Is("claude"))Bigger(k);
        var form=new KeyForm(brain,status.Text("needs").Length>0?status.Text("needs"):null);form.View.Margin=new Thickness(0,keys.Count>0?8:0,0,0);foreach(var one in keys)if(one.Text("state")=="plan")form.HasPlan();if(status.Is("claude"))form.HasClaude();form.Linked=async()=>{await Task.Delay(1200);await Refresh();};form.Good=async r=>{await Task.Delay(1200);await Refresh();};
        k.Children.Add(form.View);
        var check=Look.Press("Check and save",()=>form.Check(),true);check.Margin=new Thickness(0,14,0,0);form.Busy=b=>check.IsEnabled=!b;k.Children.Add(check);

        bool may=status.Is("consent");
        var c=Card("Your screen",may?"Viola may see and use this screen while Glide is on. Pictures of the screen go only to your AI provider and are not kept. Password, banking and private windows are left out.":"To work for you, Viola has to see this screen and use the mouse and keyboard, only while Glide is on. Pictures of the screen go to your AI provider. Password, banking and private windows are left out.");
        c.Children.Add(Look.Press(may?"Take the permission back":"Allow",async()=>{await brain.Ask(new{op="consent",yes=!may});await Refresh();},!may));

        string hears=status.Text("hears");
        var v=Card("Your voice",hears=="key"?"While the bar says Listening, Glide hears you. This PC understands short commands by itself; the rest of what you say goes to your AI provider to be written down, and is not kept.":
            hears=="model"?"While the bar says Listening, Glide hears you. This PC writes down what you say by itself, in English; your voice doesn’t leave it. For other languages, add a free Gemini or Groq key.":
            hears=="pc"?"While the bar says Listening, Glide hears short English commands. With a free Gemini or Groq key it understands whole sentences, in Tamil and many other languages.":"This PC can’t write down speech by itself. Add a free Gemini or Groq key, and Glide can hear you.");
        var listen=new CheckBox{Content="Listen as soon as Glide starts",IsChecked=status.Is("listen"),IsEnabled=hears.Length>0||preview,Margin=new Thickness(2,2,0,0)};
        VoiceModel(v,status.Is("speech_model")); // with a key too: a free one allows only about a hundred recordings a day
        listen.Click+=async(s,e)=>{await brain.Ask(new{op="profile",listen=listen.IsChecked==true});await Refresh();};v.Children.Add(listen);

        var always=status.Rows("allowed");
        if(always.Count>0){
            var a=Card("Always allowed","Glide doesn’t ask about these any more. Sending, deleting, posting, installing and buying are still asked every time.");
            foreach(var one in always){
                string what=one.Text("key");
                var row=new DockPanel{Margin=new Thickness(0,0,0,8),LastChildFill=true};
                var off=Look.Press("Ask again",async()=>{await brain.Ask(new{op="disallow",key=what});await Refresh();});DockPanel.SetDock(off,Dock.Right);row.Children.Add(off);
                var line=Look.Words(one.Text("name"),14.5,"#EDEDF0",true);line.VerticalAlignment=VerticalAlignment.Center;row.Children.Add(line);
                a.Children.Add(row);
            }
        }

        var phone=status.Part("phone");
        if(preview||phone.Is("can")){
        var p2=Card("Your phone",phone.Is("on")?"Connected: "+phone.Text("name")+". Say “on my phone” in a task and Glide works there.":phone.Is("paired")?phone.Text("name")+" is paired and will be back when it is on the same Wi-Fi.":"Glide can work on your Android phone too. Both have to be on the same Wi-Fi.");
        p2.Children.Add(Look.Press(phone.Is("paired")?"Pair again":"Connect a phone",ConnectPhone));
        }

        var you=Card("You","What Viola calls you.");
        var called=new TextBox{Text=status.Text("name"),MaxLength=40};var field=Look.Field(called,"Your name");field.MaxWidth=320;field.HorizontalAlignment=HorizontalAlignment.Left;field.Width=320;you.Children.Add(field);
        called.LostKeyboardFocus+=async(s,e)=>{if(called.Text.Trim()!=status.Text("name")){status=await brain.Ask(new{op="profile",name=called.Text.Trim()});Update();}};
        var auto=new CheckBox{Content="Start Viola with Windows, quietly beside the clock",IsChecked=StartsWithWindows(),Margin=new Thickness(2,14,0,0)};
        auto.Click+=(s,e)=>StartWithWindows(auto.IsChecked==true);you.Children.Add(auto);

        var d=Card("Your data","Chats, History and settings are kept on this PC only. Win+Alt+V starts and stops Glide from anywhere; Esc twice always stops it.");
        d.Children.Add(Look.Press("Open the data folder",()=>{try{Process.Start("explorer.exe","\""+Brain.Data+"\"");}catch{}}));
    }

    const string RunKey=@"Software\Microsoft\Windows\CurrentVersion\Run";
    // ChatGPT and Claude are both connected: which of them gets the bigger tasks. Quick ones always go to Gemini or Groq.
    void Bigger(Panel card){
        bool claude=status.Text("big")=="claude";
        var head=Look.Words("For bigger tasks, use",14.5,"#EDEDF0",true);head.Margin=new Thickness(2,4,0,8);card.Children.Add(head);
        var two=new StackPanel{Orientation=Orientation.Horizontal};
        foreach(string one in new[]{"chatgpt","claude"}){
            string pick=one;bool on=claude==(pick=="claude");
            var b=Look.Press(pick=="claude"?"Claude":"ChatGPT",async()=>{if(on)return;await brain.Ask(new{op="profile",big=pick});await Refresh();},on);
            b.MinWidth=110;b.Margin=new Thickness(0,0,8,0);two.Children.Add(b);
        }
        card.Children.Add(two);
        var says=Look.Words(claude?"You give bigger tasks in the Claude app, and Claude works on this PC through Viola. What you tell Glide itself is done by Gemini or Groq, not ChatGPT.":"Glide gives bigger tasks to ChatGPT by itself. Quick ones go to Gemini or Groq.",13,"#A9AAB2");
        says.Margin=new Thickness(2,8,0,12);card.Children.Add(says);
    }

    // The speech model for whole sentences: fetched once, when the user asks for it.
    void VoiceModel(Panel card,bool there){
        var says=Look.Words(there?"NVIDIA’s Parakeet v3 speech model (CC BY 4.0) is on this PC. It writes down your English by itself, quickly and without a limit; your key is only used for Tamil and for what stays unclear. Removing it frees 700 MB.":"Recommended: a speech model on this PC, NVIDIA’s Parakeet v3 (CC BY 4.0), free, a 690 MB download. It writes down English in a fraction of a second, without a key and without a limit. A free Groq key allows only about a hundred recordings a day per model. Tamil still needs a Gemini or Groq key.",13,"#A9AAB2");
        says.Margin=new Thickness(2,0,0,10);card.Children.Add(says);
        Button go=null;bool busy=false;
        Func<Task> watch=async()=>{
            busy=true;go.Content="Stop";
            while(true){
                var s=await brain.Ask(new{op="voice"});
                if(s.Is("there")){await Refresh();return;}
                if(!s.Is("busy")){busy=false;go.Content="Download it";says.Text=s.Text("text").Length>0?s.Text("text"):"Nothing was kept. You can start again at any time.";return;}
                says.Text="Downloading: "+(int)(s.Number("part")*100)+" % of "+s.Number("mb")+" MB. You can go on using Viola.";
                await Task.Delay(700);
            }
        };
        go=Look.Press(there?"Remove it":"Download it",async()=>{
            if(there||busy){await brain.Ask(new{op="voice",todo="remove"});if(there)await Refresh();return;}
            await brain.Ask(new{op="voice",todo="get"});await watch();
        });
        go.HorizontalAlignment=HorizontalAlignment.Left;go.Margin=new Thickness(0,0,0,14);card.Children.Add(go);
        if(!there&&!preview){var _=Resume(watch);}
    }
    async Task Resume(Func<Task> watch){var s=await brain.Ask(new{op="voice"});if(s.Is("busy"))await watch();}

    static bool StartsWithWindows(){try{using(var r=Registry.CurrentUser.OpenSubKey(RunKey))return r!=null&&r.GetValue(Brain.Tag)!=null;}catch{return false;}}
    static void StartWithWindows(bool on){
        try{using(var r=Registry.CurrentUser.CreateSubKey(RunKey)){
            if(on)r.SetValue(Brain.Tag,"\""+Process.GetCurrentProcess().MainModule.FileName+"\" --quiet");else r.DeleteValue(Brain.Tag,false);}}catch(Exception ex){Brain.Log("autostart: "+ex.Message);}
    }

    // ── Pictures of every page without showing a window: --preview out.png state [width height] ──────────────
    void Preview(string[] a){
        string what=a.Length>2?a[2]:"home";int w=a.Length>3?int.Parse(a[3]):1180,h=a.Length>4?int.Parse(a[4]):740;
        if(what.StartsWith("welcome-")){new Welcome(null,new Said{{"name","Asha"}},false).Preview(what.Substring(8),a[1]);return;}
        status=new Said{{"name","Asha"},{"mode","free"},{"needs",what=="settings-new"?"gemini,groq":what=="settings-one"?"groq":""},{"hears",what=="settings-model"?"model":"pc"},{"listen",true},{"consent",what!="settings-new"},{"claude",what=="settings-claude"||what.StartsWith("settings-both")},{"big",what=="settings-both-claude"?"claude":"chatgpt"}};
        if(what!="settings-new")status["allowed"]=new object[]{new Dictionary<string,object>{{"key","work in terminal"},{"name","Work in terminal"}},new Dictionary<string,object>{{"key","press export in resolve"},{"name","Press export in resolve"}}};
        if(what!="settings-new")status["keys"]=new object[]{new Dictionary<string,object>{{"provider","gemini"},{"name","Google Gemini"},{"state","free"}},new Dictionary<string,object>{{"provider","groq"},{"name","Groq"},{"state","free"}}};
        if(what.StartsWith("settings-both"))status["keys"]=new object[]{new Dictionary<string,object>{{"provider","chatgpt"},{"name","ChatGPT plan"},{"state","plan"},{"who","Plus"}},new Dictionary<string,object>{{"provider","groq"},{"name","Groq"},{"state","free"}}};
        rows=new List<ChatRow>{new ChatRow{id="1",title="Trim the campaign video",kind="glide",when=DateTime.Now},new ChatRow{id="2",title="Compare three wireless mice",kind="glide",when=DateTime.Now},
            new ChatRow{id="3",title="Plan the weekly posts",kind="",when=DateTime.Now.AddDays(-2)}};
        live=what=="live";Update();ShowThreads();
        if(what.StartsWith("settings"))Page("Settings");
        if(what=="chat"||what=="working"){
            currentChat="1";ShowThreads();AddUser("Put a title on the timeline and call it Summer");
            var r=AddViola();
            if(what=="working"){r.status.Text="Working on your screen";AddStep(r,"Switching to Resolve","running");AddStep(r,"Tapping Titles","running");AddStep(r,"Dragging Text+","running");}
            else{foreach(var s in new[]{"Switching to Resolve","Tapping Titles","Dragging Text+","Typing Summer"})AddStep(r,s,"done");Finish(r,"The title Summer is on the timeline, at the start.",false,true);}
        }
        Look.Save((FrameworkElement)window.Content,a[1],w,h);
    }
}
