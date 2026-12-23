using System;
using System.Linq;
using System.Diagnostics;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;

/// The conversation: what was asked, the steps Glide takes while it takes them, and the answer. Every chat and every Glide
/// session is kept in History (the list on the left).
internal partial class Shell {
    string currentChat,chatTitle,sent;   // sent: my own newest message, so its echo isn't shown twice
    Reply open;                          // the answer that is still being worked on
    sealed class ChatRow{public string id,title,kind;public DateTime when;}
    List<ChatRow> rows=new List<ChatRow>();

    void Fresh(){
        currentChat=null;chatTitle=null;if(open!=null)Quiet(open);open=null;asking=false;
        ChatList.Children.Clear();ShowConversation(false);Page("Home");ShowThreads();Update();Goal.Clear();Goal.Focus();
    }

    async void Send(){
        string text=Goal.Text.Trim();
        if(text.Length==0||asking||preview)return;
        if(status.Rows("keys").Count==0){await Refresh();if(status.Rows("keys").Count==0){Page("Settings");Say(KeyForm.First);return;}}
        asking=true;sent=text;Goal.Clear();AddUser(text);open=AddViola();Update();
        var r=await brain.Ask(new{op="say",text=text,thread=currentChat??""});
        if(closing)return;
        string error=r.Text("error");
        if(error.Length>0){if(open!=null)Finish(open,error,true);open=null;asking=false;Update();return;}
        currentChat=r.Text("thread");
    }

    void ChatEvent(string kind,Said e){
        string thread=e.Text("thread"),text=e.Text("text");
        if(currentChat==null&&thread.Length>0&&(asking||page=="Home"&&ChatList.Children.Count==0&&live))currentChat=thread; // the session that just began
        if(thread!=currentChat){if(kind=="message")LoadThreads();return;}
        if(kind=="status"){if(open!=null)open.status.Text=text;}
        else if(kind=="step"){
            if(open==null)open=AddViola();
            open.status.Text="Working on your screen";AddStep(open,text,"running");ScrollChat();
        }else if(kind=="message"){
            if(e.Text("who")=="you"){
                if(text==sent){sent=null;return;}
                AddUser(text);open=AddViola();
            }else{
                var r=open??AddViola();open=null;asking=false;
                ShowSteps(r,e.Rows("steps"));Finish(r,text,false);Update();
            }
            LoadThreads();
        }
    }

    void AddStep(Reply r,string label,string state){
        if(r.steps.Children.Count>0){ // the one before is done
            var before=(StackPanel)r.steps.Children[r.steps.Children.Count-1];
            var d=(Ellipse)before.Children[0];d.BeginAnimation(UIElement.OpacityProperty,null);d.Fill=Ink("#87C39D");
            var w=(TextBlock)before.Children[1];w.Foreground=Ink("#A9AAB2");w.FontWeight=FontWeights.Normal;
        }
        r.count++;
        var row=new StackPanel{Orientation=Orientation.Horizontal,Margin=new Thickness(0,3,0,3)};
        var dot=new Ellipse{Width=9,Height=9,Margin=new Thickness(-5.25,0,10,0),VerticalAlignment=VerticalAlignment.Center,
            Fill=Ink(state=="done"?"#87C39D":state=="failed"?"#F28B9A":"#B3A4F6"),Stroke=Ink("#18191C"),StrokeThickness=1.5};
        if(state=="running")Pulse(dot);
        row.Children.Add(dot);
        row.Children.Add(new TextBlock{Text=label,FontSize=12.5,Foreground=Ink(state=="running"?"#DCD3FD":state=="failed"?"#F28B9A":"#A9AAB2"),
            FontWeight=state=="running"?FontWeights.SemiBold:FontWeights.Normal,TextWrapping=TextWrapping.Wrap,MaxWidth=560});
        r.steps.Children.Add(row);
        ((Border)r.steps.Parent).Visibility=Visibility.Visible;
    }
    void ShowSteps(Reply r,List<Said> steps){
        Calm(r);r.steps.Children.Clear();r.count=0;
        ((Border)r.steps.Parent).Visibility=Visibility.Collapsed;
        foreach(var s in steps)AddStep(r,s.Text("label"),s.Text("status").Length>0?s.Text("status"):"done");
    }

    void ShowConversation(bool on){
        Find<Grid>("Hero").Visibility=on?Visibility.Collapsed:Visibility.Visible;
        Find<ScrollViewer>("ChatScroll").Visibility=on?Visibility.Visible:Visibility.Collapsed;
    }

    void ScrollChat(){Find<ScrollViewer>("ChatScroll").ScrollToEnd();}
    StackPanel ChatList{get{return Find<StackPanel>("ChatList");}}

    void AddUser(string text){ShowConversation(true);ChatList.Children.Add(Bubble(text));ScrollChat();}
    static Border Bubble(string text){
        var bubble=new Border{Background=Ink("#303138"),CornerRadius=new CornerRadius(12),Padding=new Thickness(16,10,16,11),
            Margin=new Thickness(110,16,0,14),HorizontalAlignment=HorizontalAlignment.Right,MaxWidth=520};
        bubble.Child=new TextBlock{Text=text,TextWrapping=TextWrapping.Wrap,FontSize=15,Foreground=Ink("#EDEDF0")};
        return bubble;
    }

    sealed class Reply{
        public StackPanel steps;public TextBlock status;public TextBlock clock;public StackPanel activity;
        public Button fold;public TextBox answer;public Border card;
        public System.Windows.Threading.DispatcherTimer timer;public Stopwatch watch=Stopwatch.StartNew();public int count;
        public Action still; // ends what moves in the activity row
    }
    /// The answer is there or its chat was left: nothing in it moves any more. Hidden animations cost as much as visible ones.
    static void Quiet(Reply r){
        if(r.timer!=null)r.timer.Stop();
        if(r.still!=null)r.still();r.still=null;
        Calm(r);
    }
    static void Calm(Reply r){foreach(StackPanel row in r.steps.Children)row.Children[0].BeginAnimation(UIElement.OpacityProperty,null);}

    Reply AddViola(){
        ShowConversation(true);
        var r=Answer(true);
        ChatList.Children.Add(r.card);ScrollChat();
        return r;
    }
    /// live: with the row that says what is going on; an answer from History never needs it.
    Reply Answer(bool live){
        var r=new Reply();
        // Her mark on the left, her words beside it: no card (his picture, 22 Dec).
        var row=new Grid();
        row.ColumnDefinitions.Add(new ColumnDefinition{Width=new GridLength(40)});
        row.ColumnDefinitions.Add(new ColumnDefinition());
        var mark=new Image{Source=Look.Png("viola_mark_64.png"),Width=26,Height=26,Stretch=Stretch.Uniform,VerticalAlignment=VerticalAlignment.Top,
            HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,0,0,0)};
        RenderOptions.SetBitmapScalingMode(mark,BitmapScalingMode.HighQuality);
        row.Children.Add(mark);
        var stack=new StackPanel{Margin=new Thickness(0,2,0,0)};
        Grid.SetColumn(stack,1);row.Children.Add(stack);

        // Live activity row: bouncing dots, shimmering status, seconds.
        r.activity=new StackPanel{Orientation=Orientation.Horizontal,Margin=new Thickness(1,1,0,4)};
        if(live){
            r.activity.Children.Add(Bouncer(r));
            r.status=new TextBlock{Text="Thinking",FontSize=13.5,FontWeight=FontWeights.SemiBold,VerticalAlignment=VerticalAlignment.Center,Foreground=Shimmer(r)};
            r.activity.Children.Add(r.status);
            r.clock=new TextBlock{Text="",FontSize=12,Foreground=Ink("#7C7E88"),Margin=new Thickness(8,0,0,0),VerticalAlignment=VerticalAlignment.Center};
            r.activity.Children.Add(r.clock);
            stack.Children.Add(r.activity);
        }

        // Folded summary after the answer: "Worked for 42 s · 3 steps".
        r.fold=new Button{Visibility=Visibility.Collapsed,Padding=new Thickness(10,4,10,4),MinHeight=0,FontSize=12,Foreground=Ink("#A9AAB2"),
            Background=Ink("#1E2024"),BorderBrush=Ink("#36373D"),HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(0,0,0,6)};
        stack.Children.Add(r.fold);

        // Step timeline: a thin rail with a dot per step.
        r.steps=new StackPanel();
        stack.Children.Add(new Border{Child=r.steps,BorderBrush=Ink("#36373D"),BorderThickness=new Thickness(1.5,0,0,0),Margin=new Thickness(5,2,0,2),Padding=new Thickness(0)});

        r.answer=new TextBox{IsReadOnly=true,BorderThickness=new Thickness(0),Background=Brushes.Transparent,TextWrapping=TextWrapping.Wrap,
            FontSize=15,Foreground=Ink("#EDEDF0"),Padding=new Thickness(0),Margin=new Thickness(0,1,0,0),Visibility=Visibility.Collapsed,
            FontFamily=new FontFamily("Segoe UI"),SelectionBrush=Ink("#B3A4F6")};
        stack.Children.Add(r.answer);
        r.card=new Border{Background=Brushes.Transparent,Padding=new Thickness(0),Margin=new Thickness(0,10,40,10),
            HorizontalAlignment=HorizontalAlignment.Stretch,Child=row};
        if(live){
            r.timer=new System.Windows.Threading.DispatcherTimer{Interval=TimeSpan.FromMilliseconds(500)};
            r.timer.Tick+=(s,e)=>{int sec=(int)r.watch.Elapsed.TotalSeconds;r.clock.Text=sec<1?"":Seconds(sec);};
            r.timer.Start();
        }
        return r;
    }

    static string Seconds(int sec){return sec<60?sec+" s":(sec/60)+" min "+(sec%60)+" s";}

    UIElement Bouncer(Reply r){
        var row=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center,Margin=new Thickness(0,2,10,0)};
        string[] tones={"#B3A4F6","#8E80D8","#7DCAFB"};
        for(int i=0;i<3;i++){
            var t=new TranslateTransform();
            var dot=new Ellipse{Width=6,Height=6,Fill=Ink(tones[i]),Margin=new Thickness(0,0,4,0),RenderTransform=t};
            if(!Look.Calm)t.BeginAnimation(TranslateTransform.YProperty,new DoubleAnimation(0,-4,TimeSpan.FromMilliseconds(320)){
                AutoReverse=true,BeginTime=TimeSpan.FromMilliseconds(i*140),RepeatBehavior=RepeatBehavior.Forever,
                EasingFunction=new SineEase{EasingMode=EasingMode.EaseInOut}});
            r.still+=()=>t.BeginAnimation(TranslateTransform.YProperty,null);
            row.Children.Add(dot);
        }
        return row;
    }

    Brush Shimmer(Reply r){
        var brush=new LinearGradientBrush{StartPoint=new Point(0,0),EndPoint=new Point(1,0)};
        brush.GradientStops.Add(new GradientStop(Look.Tone("#8E8F99"),0));
        brush.GradientStops.Add(new GradientStop(Look.Tone("#8E8F99"),0.35));
        brush.GradientStops.Add(new GradientStop(Look.Tone("#D9D0FC"),0.5));
        brush.GradientStops.Add(new GradientStop(Look.Tone("#8E8F99"),0.65));
        brush.GradientStops.Add(new GradientStop(Look.Tone("#8E8F99"),1));
        var move=new TranslateTransform();
        brush.RelativeTransform=move;
        if(!Look.Calm)move.BeginAnimation(TranslateTransform.XProperty,new DoubleAnimation(-1,1,TimeSpan.FromMilliseconds(1600)){RepeatBehavior=RepeatBehavior.Forever});
        r.still+=()=>move.BeginAnimation(TranslateTransform.XProperty,null);
        return brush;
    }

    void Pulse(UIElement e){
        if(Look.Calm)return;
        e.BeginAnimation(UIElement.OpacityProperty,new DoubleAnimation(1,0.35,TimeSpan.FromMilliseconds(650)){AutoReverse=true,RepeatBehavior=RepeatBehavior.Forever});
    }

    void Finish(Reply r,string text,bool problem,bool past=false){
        Quiet(r);
        int sec=(int)Math.Max(1,r.watch.Elapsed.TotalSeconds);
        r.activity.Visibility=Visibility.Collapsed;
        var rail=(Border)r.steps.Parent;
        if(r.count>0){
            string steps=r.count+(r.count==1?" step":" steps");
            string summary=past?steps:(problem?"Stopped after ":"Worked for ")+Seconds(sec)+"  ·  "+steps;
            bool open=false;
            Action paint=()=>{r.fold.Content=summary+(open?"   ⌃":"   ⌄");rail.Visibility=open?Visibility.Visible:Visibility.Collapsed;};
            r.fold.Click+=(s,e)=>{open=!open;paint();};
            paint();r.fold.Visibility=Visibility.Visible;
        }else{
            rail.Visibility=Visibility.Collapsed;
        }
        r.answer.Text=Plain(text);
        r.answer.Foreground=Ink(problem?"#F28B9A":"#EDEDF0");
        r.answer.Visibility=Visibility.Visible;
        if(!past)ScrollChat();
    }

    static string Plain(string text){
        if(text==null)return "";
        var lines=text.Replace("\r","").Split('\n').Select(l=>{
            var t=l.Replace("**","").Replace("__","");
            var trimmed=t.TrimStart();
            if(trimmed.StartsWith("#"))t=trimmed.TrimStart('#').Trim();
            else if(trimmed.StartsWith("* ")||trimmed.StartsWith("- "))t=new string(' ',t.Length-trimmed.Length)+"•  "+trimmed.Substring(2);
            return t;
        });
        return String.Join("\n",lines).Trim();
    }

    // ── History ──────────────────────────────────────────────────────────────
    int asked;
    async void LoadThreads(){
        if(preview)return;
        int ticket=++asked;
        var r=await brain.Ask(new{op="threads"});
        if(ticket!=asked||closing||r.ContainsKey("error"))return;
        rows=r.Rows("threads").Select(t=>new ChatRow{id=t.Text("id"),title=t.Text("title"),kind=t.Text("kind"),
            when=new DateTime(1970,1,1,0,0,0,DateTimeKind.Utc).AddSeconds(t.Number("at")).ToLocalTime()}).ToList();
        ShowThreads();
    }
    /// The list keeps its rows: only what is new, moved or gone changes. A long list comes a few rows at a time.
    void ShowThreads(){
        var panel=Find<StackPanel>("Recent");
        string q=Find<TextBox>("SearchBox").Text.Trim();var today=DateTime.Now.Date;
        var want=new List<UIElement>();var ids=new HashSet<string>();int made=0;bool any=false,more=false;
        foreach(var group in new[]{"Today","Previous"}){
            Func<ChatRow,bool> fits=t=>q.Length==0||t.title.IndexOf(q,StringComparison.OrdinalIgnoreCase)>=0;
            var part=rows.Where(t=>(t.when.Date==today)==(group=="Today")).ToList();
            bool shown=part.Any(fits);
            if(part.Count==0)continue;
            TextBlock head;if(!heads.TryGetValue(group,out head))head=heads[group]=new TextBlock{Text=group,Style=Look.Of("Label")};
            head.Margin=new Thickness(12,any?18:0,0,8);head.Visibility=shown?Visibility.Visible:Visibility.Collapsed;any|=shown;
            want.Add(head);
            foreach(var t in part){
                if(!ids.Add(t.id))continue;
                Row row;
                if(!list.TryGetValue(t.id,out row)){
                    if(!preview&&made==10){more=true;break;}
                    made++;row=list[t.id]=new Row(this,t.id);
                }
                if(t.id==currentChat&&fits(t))chatTitle=t.title;
                row.Show(t,t.id==currentChat);row.Visibility=fits(t)?Visibility.Visible:Visibility.Collapsed;want.Add(row);
            }
            if(more)break;
        }
        if(!any){none.Text=q.Length>0?"No conversations match":"No conversations yet";none.Style=Look.Of("Meta");want.Add(none);}
        var stays=new HashSet<UIElement>(want);
        for(int i=0;i<want.Count;i++){
            while(i<panel.Children.Count&&!stays.Contains(panel.Children[i]))panel.Children.RemoveAt(i);
            if(i<panel.Children.Count&&panel.Children[i]==want[i])continue;
            panel.Children.Remove(want[i]);panel.Children.Insert(i,want[i]);
        }
        if(panel.Children.Count>want.Count)panel.Children.RemoveRange(want.Count,panel.Children.Count-want.Count);
        if(more)window.Dispatcher.BeginInvoke(new Action(ShowThreads),System.Windows.Threading.DispatcherPriority.Background);
        else foreach(var old in list.Keys.Where(k=>!ids.Contains(k)).ToList())list.Remove(old);
        if(page=="Home")Text("Page").Text=chatTitle??"New conversation";
    }
    readonly Dictionary<string,Row> list=new Dictionary<string,Row>();readonly Dictionary<string,TextBlock> heads=new Dictionary<string,TextBlock>();
    readonly TextBlock none=new TextBlock{Margin=new Thickness(12,1,0,0)};
    sealed class Row:Button{
        readonly Border bar;readonly DockPanel line=new DockPanel{Margin=new Thickness(12,0,4,0)};
        readonly TextBlock name=new TextBlock{TextTrimming=TextTrimming.CharacterEllipsis,FontSize=14,VerticalAlignment=VerticalAlignment.Center};
        string kind,title;
        internal Row(Shell shell,string id){
            var g=new Grid();
            bar=new Border{Width=3,CornerRadius=new CornerRadius(1.5),Background=Ink("#B3A4F6"),HorizontalAlignment=HorizontalAlignment.Left,Margin=new Thickness(-1,1,0,1)};
            g.Children.Add(bar);line.Children.Add(name);g.Children.Add(line);
            Style=(Style)Application.Current.Resources[typeof(Button)];
            Content=g;Padding=new Thickness(0,9,6,9);MinHeight=0;Margin=new Thickness(0,1,0,1);HorizontalAlignment=HorizontalAlignment.Stretch;
            HorizontalContentAlignment=HorizontalAlignment.Stretch;BorderBrush=Brushes.Transparent;
            Tag=id;ContextMenu=shell.RowMenu();Click+=(s,e)=>shell.Open(id);
        }
        internal void Show(ChatRow t,bool here){
            bar.Visibility=here?Visibility.Visible:Visibility.Collapsed;name.Foreground=Ink(here?"#EDEDF0":"#BFC0C6");Background=Ink(here?"#303138":"Transparent");
            if(t.kind==kind&&t.title==title)return;
            if(t.kind!=kind){
                if(line.Children.Count>1)line.Children.RemoveAt(0);
                if(t.kind=="glide"){var m=Look.Picture("glide_64.png",15,15);m.Margin=new Thickness(0,0,8,0);DockPanel.SetDock(m,Dock.Left);line.Children.Insert(0,m);}
            }
            kind=t.kind;title=t.title;name.Text=title;ToolTip=title;
            System.Windows.Automation.AutomationProperties.SetName(this,(kind=="glide"?"Glide: ":"")+title);
        }
    }
    ContextMenu rowMenu;string menuFor;
    /// One menu for all rows; it knows which one it was opened on.
    ContextMenu RowMenu(){
        if(rowMenu!=null)return rowMenu;
        rowMenu=new ContextMenu();var gone=new MenuItem{Header="Delete from History"};
        rowMenu.Opened+=(s,e)=>menuFor=(string)((FrameworkElement)rowMenu.PlacementTarget).Tag;
        gone.Click+=async(s,e)=>{string id=menuFor;await brain.Ask(new{op="remove",thread=id});if(currentChat==id)Fresh();LoadThreads();};
        rowMenu.Items.Add(gone);
        return rowMenu;
    }
    async void Open(string id){
        if(preview)return;
        currentChat=id;if(open!=null)Quiet(open);open=null;asking=false;int turn=++opened;var known=rows.FirstOrDefault(t=>t.id==id);chatTitle=known==null?null:known.title;
        Page("Home");ChatList.Children.Clear();ShowConversation(true);ShowThreads();Update();
        var r=await brain.Ask(new{op="messages",thread=id});
        if(currentChat!=id||turn!=opened||closing)return;
        if(r.Text("error").Length>0){Say(r.Text("error"));return;}
        ChatList.Children.Clear();
        var all=r.Rows("messages").Where(m=>m.Text("who")=="viola"||m.Text("text").Length>0).ToList();
        if(all.Count==0){ShowConversation(false);return;}
        // The newest first, as many as he sees; the older ones above them a few at a time, so the window never stands still.
        var sv=Find<ScrollViewer>("ChatScroll");bool full=false;var watch=Stopwatch.StartNew();
        StackPanel few=null; // eight in one box: a new one on top then moves the boxes below it, not every message in them
        for(int i=all.Count-1;i>=0;i--){
            double before=sv.ExtentHeight;
            if(few==null||few.Children.Count==8)ChatList.Children.Insert(0,few=new StackPanel());
            few.Children.Insert(0,Past(all[i]));sv.UpdateLayout();
            if(full)sv.ScrollToVerticalOffset(sv.VerticalOffset+sv.ExtentHeight-before);
            else if(sv.ExtentHeight>sv.ViewportHeight+80||i==0){full=true;ScrollChat();sv.UpdateLayout();}
            else continue;
            if(watch.ElapsedMilliseconds<4)continue;
            await System.Windows.Threading.Dispatcher.Yield(System.Windows.Threading.DispatcherPriority.Background);
            while(!sv.IsVisible&&currentChat==id&&turn==opened&&!closing)await System.Threading.Tasks.Task.Delay(50); // behind Settings nothing is measured, and the place would be lost
            if(currentChat!=id||turn!=opened||closing)return;
            watch.Restart();
        }
    }
    int opened; // which opening of a chat is the newest
    UIElement Past(Said m){
        if(m.Text("who")!="viola")return Bubble(m.Text("text"));
        var a=Answer(false);ShowSteps(a,m.Rows("steps"));Finish(a,m.Text("text"),false,true);
        return a.card;
    }
}
