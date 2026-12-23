using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;
using System.Windows.Threading;

/// The first minutes: name, key (paid or free is found out), permission, phone. The setup program shows the pages before these.
internal sealed class Welcome {
    internal const int Pages=8; // hello, how, install, name, key, permission, phone, ready
    readonly Brain brain;readonly Square square;readonly bool installed;
    Said status;string name="";bool done;
    internal Action<bool> Done;   // true: start Glide right away
    internal bool PhoneOnly;
    DispatcherTimer waiting;

    internal Welcome(Brain brain,Said status,bool installed){
        this.brain=brain;this.status=status;this.installed=installed;name=status.Text("name");
        square=new Square("Welcome to Viola",Pages);
        square.Closed=()=>{if(waiting!=null)waiting.Stop();if(!done){done=true;if(Done!=null)Done(false);}};
    }
    internal void Show(){
        square.window.Show();square.window.Activate();
        if(PhoneOnly)Phone();else if(installed)Name();else square.Go(Square.Hello(How),0);
    }
    internal void Know(Said now){status=now;if(name.Length==0)name=now.Text("name");}
    internal void Front(){square.window.Activate();}
    void Finish(bool glide){done=true;square.window.Close();if(Done!=null)Done(glide);}

    void How(){square.Go(How(Name),1);}
    static Grid How(Action next){return Square.Page("This is how you use it","",Square.Demo(),Look.Press("Next",next,true));}

    void Name(){
        var box=new TextBox{Text=name,MaxLength=40};var body=new StackPanel{Margin=new Thickness(0,26,0,0)};
        body.Children.Add(Look.Field(box,"Your name"));
        square.Go(Square.Page("What should I call you?","Only to talk to you. It stays on this PC.",body,Look.Press("Next",async()=>{
            name=box.Text.Trim();if(brain!=null)await brain.Ask(new{op="profile",name=name});Key();},true)),3);
        square.window.Dispatcher.BeginInvoke(new Action(()=>{box.Focus();box.CaretIndex=box.Text.Length;}),DispatcherPriority.Input);
    }

    /// The key everything runs on, from Gemini or Groq. There is no way around this page: without one Glide can't listen.
    void Key(){
        string needs=status.ContainsKey("needs")?status.Text("needs"):"gemini,groq"; // not known yet: both
        if(needs.Length==0){More("");return;}
        var form=new KeyForm(brain,needs,false);form.View.Margin=new Thickness(0,24,0,0);
        var next=Look.Press("Check the key",()=>form.Check(),true);
        form.Busy=b=>next.IsEnabled=!b;
        form.Good=async r=>{status["needs"]=r.Text("needs");if(r.Text("needs").Length>0){form.Sample("This key is saved for complex tasks. Now a free one from Gemini or Groq, to listen.");form.Focus();return;}await Task.Delay(900);More("");};
        square.Go(Square.Page((name.Length>0?name+", o":"O")+"ne free key","Gemini or Groq, one is enough. It listens to you, in Tamil, English and many other languages, and does your tasks. Free, no card needed.",form.View,next),4);
        square.window.Dispatcher.BeginInvoke(new Action(form.Focus),DispatcherPriority.Input);
    }

    /// Optional: something stronger for the complex tasks.
    void More(string show){
        var form=new KeyForm(brain);if(show.Length>4)form.Show(show=="key-claude");form.View.Margin=new Thickness(0,20,0,0);
        var next=Look.Press("Check the key",()=>form.Check(),true);
        form.Busy=b=>next.IsEnabled=!b;form.Good=Plan;
        var skip=Look.Press("Skip",Allow);
        form.Claude=()=>{next.Content="Next";next.Click+=(s,e)=>Allow();form.Done=true;};
        square.Go(Square.Page("You can start now","Your free key works.",form.View,next,skip),4);
    }

    /// What this key can do, in three lines.
    void Plan(Said r){
        bool plan=r.Text("state")=="plan",paid=plan||r.Text("state")=="paid";
        var body=new StackPanel{Margin=new Thickness(0,20,0,0)};
        var tag=new Border{CornerRadius=new CornerRadius(9),Background=Look.Ink(paid?"#2E2A40":"#1C2621"),BorderBrush=Look.Ink(paid?"#6A5BB0":"#2F4A3A"),BorderThickness=new Thickness(1),Padding=new Thickness(12,6,12,7),
            HorizontalAlignment=HorizontalAlignment.Left,Child=Look.Words(r.Text("name")+(plan?"  ·  Connected":paid?"  ·  Paid":"  ·  Free"),14,paid?"#C9BDFB":"#87C39D",true)};
        body.Children.Add(tag);
        var list=new List<string>(paid?new[]{"Better results in complex tasks, like Resolve and Blender.",plan?"Every step counts towards your ChatGPT plan. You set how much Viola may use in ChatGPT, Settings, Usage.":"Uses a stronger model by itself when a step is hard. You pay your provider for what you use."}
            :new[]{"Everything works: every app, every kind of task.","Easy steps go by the names on the screen, hard ones by a picture, to save your free limit."});
        list.Add("Just say it, in the language you like.");
        foreach(var t in list){
            var row=new DockPanel{Margin=new Thickness(2,14,0,0)};var i=Look.Glyph("\uE73E",12,"#87C39D");i.Width=26;i.VerticalAlignment=VerticalAlignment.Top;i.Margin=new Thickness(0,4,0,0);
            row.Children.Add(i);row.Children.Add(Look.Words(t,14,"#DCDDE2"));body.Children.Add(row);
        }
        square.Go(Square.Page(plan?"You're using your ChatGPT plan":paid?"You have paid access":"You are on the free plan","I have set Viola up for it.",body,Look.Press(plan?"Got it":"Next",Allow,true),Look.Press("Add another key",()=>More(""))),4);
    }

    void Allow(){
        var body=new StackPanel{Margin=new Thickness(0,10,0,0)};
        foreach(var x in new[]{new[]{"\uE7B3","See the screen","Only while Glide is on. Pictures go to your AI provider and are not kept."},new[]{"\uE962","Use mouse and keyboard","You see every step, and you can take over at any moment."},
            new[]{"\uE720","Listen to you","Only while the bar says Listening. Touch it to type instead. Settings can turn this off."},
            new[]{"\uE72E","Stay out of private things","Password, banking and private windows are left out. It asks before it sends, deletes or buys."}}){
            var row=new DockPanel{Margin=new Thickness(2,17,0,0)};var i=Look.Glyph(x[0],17,"#B3A4F6");i.Width=36;i.VerticalAlignment=VerticalAlignment.Top;i.Margin=new Thickness(0,3,0,0);row.Children.Add(i);
            var t=new StackPanel();t.Children.Add(Look.Words(x[1],14.5,"#EDEDF0",true));var p=Look.Words(x[2],13.5,"#A9AAB2");p.Margin=new Thickness(0,2,0,0);t.Children.Add(p);row.Children.Add(t);body.Children.Add(row);
        }
        square.Go(Square.Page("May Viola use this PC?","",body,Look.Press("Allow",async()=>{if(brain!=null)await brain.Ask(new{op="consent",yes=true});Phone();},true),Look.Press("Not now",Phone)),5);
    }

    async void Phone(){
        if(brain!=null&&!PhoneOnly&&!status.Part("phone").Is("can")){Ready();return;} // this copy has no phone part
        var body=new Grid{Margin=new Thickness(0,16,0,0)};
        body.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(250)});body.ColumnDefinitions.Add(new ColumnDefinition());
        var code=new Border{Width=238,Height=238,CornerRadius=new CornerRadius(12),Background=Brushes.White,HorizontalAlignment=HorizontalAlignment.Left,VerticalAlignment=VerticalAlignment.Top};
        body.Children.Add(code);
        var steps=new StackPanel{Margin=new Thickness(14,0,0,0)};Grid.SetColumn(steps,1);body.Children.Add(steps);
        var says=Look.Words("",13.5,"#F5C26B");says.Margin=new Thickness(0,12,0,0);
        int n=0;
        var get=Look.Press("Get the phone app",App);get.HorizontalAlignment=HorizontalAlignment.Left;get.Margin=new Thickness(22,8,0,0);
        foreach(var t in new[]{"Open the Viola app on your Android phone and press Scan the code.","Point it at this code. Both must be on the same Wi-Fi.","If Windows asks about the network, press Allow."}){
            var row=new DockPanel{Margin=new Thickness(0,n==0?2:13,0,0)};var i=Look.Words((++n)+"",14,"#B3A4F6",true);i.Width=22;row.Children.Add(i);row.Children.Add(Look.Words(t,14,"#DCDDE2"));steps.Children.Add(row);
            if(n==1)steps.Children.Add(get);
        }
        steps.Children.Add(says);
        Action on=PhoneOnly?new Action(()=>Finish(false)):Ready;
        var later=Look.Press(PhoneOnly?"Close":"Do this later",on);
        square.Go(Square.Page("Connect your phone","So Glide can work there too.",body,null,later),6);
        if(brain==null){code.Child=Code(Sample());return;}
        var r=await brain.Ask(new{op="phone",todo="pair"});
        if(r.Text("error").Length>0){code.Visibility=Visibility.Collapsed;says.Text=r.Text("error");return;}
        code.Child=Code(r.Text("qr").Split('/'));
        if(waiting!=null)waiting.Stop();
        waiting=new DispatcherTimer{Interval=TimeSpan.FromSeconds(1.5)};
        waiting.Tick+=async(s,e)=>{
            var p=await brain.Ask(new{op="phone"});
            if(!p.Is("on")||!waiting.IsEnabled)return;
            waiting.Stop();says.Foreground=Look.Ink("#87C39D");says.Text="Connected: "+p.Text("name");await Task.Delay(1100);if(!done)on();
        };
        waiting.Start();
    }
    /// The app itself, straight from this PC: the phone's camera opens the address in the code.
    async void App(){
        if(waiting!=null)waiting.Stop();
        var body=new Grid{Margin=new Thickness(0,16,0,0)};
        body.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(250)});body.ColumnDefinitions.Add(new ColumnDefinition());
        var code=new Border{Width=238,Height=238,CornerRadius=new CornerRadius(12),Background=Brushes.White,HorizontalAlignment=HorizontalAlignment.Left,VerticalAlignment=VerticalAlignment.Top};
        body.Children.Add(code);
        var steps=new StackPanel{Margin=new Thickness(14,0,0,0)};Grid.SetColumn(steps,1);body.Children.Add(steps);
        int n=0;
        foreach(var t in new[]{"Point your phone's camera at this code and open the link. Both must be on the same Wi-Fi.","Download Viola and open the file. Your phone asks if you trust it: it comes from this PC.","Allow the install, then press Next here."}){
            var row=new DockPanel{Margin=new Thickness(0,n==0?2:13,0,0)};var i=Look.Words((++n)+"",14,"#B3A4F6",true);i.Width=22;row.Children.Add(i);row.Children.Add(Look.Words(t,14,"#DCDDE2"));steps.Children.Add(row);
        }
        var says=Look.Words("",13,"#9698A3");says.Margin=new Thickness(22,12,0,0);steps.Children.Add(says);
        Action next=async()=>{if(brain!=null)await brain.Ask(new{op="phone",todo="app_done"});Phone();};
        square.Go(Square.Page("Get the phone app","For Android phones.",body,Look.Press("Next",next,true),Look.Press("Back",next)),6);
        if(brain==null){code.Child=Code(Sample());says.Text="or type: 192.168.1.20:50123/viola.apk";return;}
        var r=await brain.Ask(new{op="phone",todo="app"});
        if(r.Text("error").Length>0){code.Visibility=Visibility.Collapsed;says.Foreground=Look.Ink("#F5C26B");says.Text=r.Text("error");return;}
        code.Child=Code(r.Text("qr").Split('/'));says.Text="or type: "+r.Text("text").Replace("http://","");
    }
    static string[] Sample(){var r=new Random(7);var s=new string[53];for(int y=0;y<53;y++){var c=new char[53];for(int x=0;x<53;x++)c[x]=r.Next(2)==0?'0':'1';s[y]=new string(c);}return s;}
    /// The code as sharp squares: rows of 0 and 1 from the brain.
    static UIElement Code(string[] rows){
        var g=new GeometryGroup{FillRule=FillRule.Nonzero};
        for(int y=0;y<rows.Length;y++)for(int x=0;x<rows[y].Length;x++)if(rows[y][x]=='1'){int from=x;while(x+1<rows[y].Length&&rows[y][x+1]=='1')x++;g.Children.Add(new RectangleGeometry(new Rect(from,y,x-from+1.02,1.02)));} // neighbours in one piece: far fewer to draw
        g.Freeze();
        return new Path{Data=g,Fill=Look.Ink("#18191C"),Stretch=Stretch.Uniform,Margin=new Thickness(13)};
    }

    void Ready(){
        if(waiting!=null)waiting.Stop();
        if(brain!=null){var _=brain.Ask(new{op="profile",setup=true});}
        var body=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
        var m=Look.Picture("glide_64.png",92,92);m.Margin=new Thickness(0,0,0,16);body.Children.Add(m);
        var t=Look.Words("Press Start Glide and say what you want. To type it instead, touch the bar at the top.",15,"#DCDDE2");t.TextAlignment=TextAlignment.Center;t.LineHeight=22;t.Margin=new Thickness(20,0,20,0);body.Children.Add(t);
        var k=Look.Words("Win + Alt + V starts it from anywhere.  Esc twice stops it.",13,"#9698A3");k.TextAlignment=TextAlignment.Center;k.Margin=new Thickness(0,12,0,0);body.Children.Add(k);
        square.Go(Square.Page(name.Length>0?"All set, "+name:"All set","",body,Look.Press("Start Glide",()=>Finish(true),true),Look.Press("Open Viola",()=>Finish(false))),7);
    }

    internal void Preview(string what,string path){
        if(what=="hello")square.Go(Square.Hello(()=>{}),0);else if(what=="how")square.Go(How(()=>{}),1);else if(what=="name")Name();else if(what=="key")Key();else if(what=="more"||what=="key-claude"||what=="key-chatgpt")More(what);
        else if(what=="free"||what=="paid")Plan(new Said{{"state",what},{"provider",what=="paid"?"openai":"gemini"},{"name",what=="paid"?"OpenAI":"Google Gemini"}});else if(what=="allow")Allow();else if(what=="phone")Phone();else if(what=="app")App();else Ready();
        Look.Save((FrameworkElement)square.window.Content,path,(int)Square.Side,(int)Square.Side);
    }
}
