using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;

/// The small square window of the first minutes: what Viola is, how it is used, setting it up. One page after another slides in.
internal sealed class Square {
    internal const double Side=520;
    internal readonly Window window;
    readonly Grid stage=new Grid{ClipToBounds=true};
    readonly StackPanel dots=new StackPanel{Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
    readonly int count;
    internal Action Closed;
    FrameworkElement now;

    internal Square(string title,int pages){
        count=pages;
        window=new Window{Title=title,Width=Side,Height=Side,WindowStyle=WindowStyle.None,ResizeMode=ResizeMode.NoResize,Background=Look.Ink("#18191C"),
            Foreground=Look.Ink("#EDEDF0"),FontFamily=new FontFamily("Segoe UI"),FontSize=14,WindowStartupLocation=WindowStartupLocation.CenterScreen,
            Icon=Look.Png("viola_mark_64.png"),UseLayoutRounding=true};
        Look.Dark(window,true);
        var root=new Grid{Background=new RadialGradientBrush{Center=new Point(0.5,0.12),GradientOrigin=new Point(0.5,0.12),RadiusX=0.9,RadiusY=0.7,
            GradientStops={new GradientStop(Look.Tone("#262236"),0),new GradientStop(Look.Tone("#18191C"),1)}}};
        root.RowDefinitions.Add(new RowDefinition{Height=new GridLength(44)});
        root.RowDefinitions.Add(new RowDefinition());
        root.RowDefinitions.Add(new RowDefinition{Height=new GridLength(34)});
        var close=new Button{Style=Look.Of("IconBtn"),Width=34,Height=34,HorizontalAlignment=HorizontalAlignment.Right,Margin=new Thickness(0,6,8,0),Content=Look.Glyph("\uE8BB",11,"#A9AAB2"),ToolTip="Close"};
        System.Windows.Automation.AutomationProperties.SetName(close,"Close");
        close.Click+=(s,e)=>window.Close();
        var bar=new Border{Background=Brushes.Transparent};bar.MouseLeftButtonDown+=(s,e)=>{if(e.ButtonState==MouseButtonState.Pressed)window.DragMove();};
        root.Children.Add(bar);root.Children.Add(close);
        Grid.SetRow(stage,1);root.Children.Add(stage);Grid.SetRow(dots,2);root.Children.Add(dots);
        window.Content=new Border{Child=root,BorderBrush=Look.Ink("#36373D"),BorderThickness=new Thickness(1)};
        window.Closed+=(s,e)=>{if(Closed!=null)Closed();};
    }

    internal void Go(FrameworkElement page,int dot,bool back=false){
        var old=now;now=page;
        stage.Children.Add(page);
        if(old!=null){
            if(Look.Calm)stage.Children.Remove(old);
            else{
                var away=new TranslateTransform();old.RenderTransform=away;old.IsHitTestVisible=false;
                var fade=Look.Move(1,0,170);fade.Completed+=(s,e)=>stage.Children.Remove(old);
                old.BeginAnimation(UIElement.OpacityProperty,fade);away.BeginAnimation(TranslateTransform.XProperty,Look.Move(0,back?46:-46,220));
                var come=new TranslateTransform(back?-46:46,0);page.RenderTransform=come;page.Opacity=0;
                page.BeginAnimation(UIElement.OpacityProperty,Look.Move(0,1,260,90));come.BeginAnimation(TranslateTransform.XProperty,Look.Move(back?-46:46,0,340,90));
            }
        }
        dots.Children.Clear();
        for(int i=0;i<count;i++)dots.Children.Add(new Border{Width=i==dot?18:6,Height=6,CornerRadius=new CornerRadius(3),Margin=new Thickness(3,0,3,0),Background=Look.Ink(i==dot?"#B3A4F6":i<dot?"#5B4F8F":"#36373D")});
    }

    /// A page: heading, text, something of its own, and the buttons at the bottom.
    internal static Grid Page(string title,string text,UIElement body,Button main,Button other=null){
        var g=new Grid{Margin=new Thickness(40,6,40,10)};
        g.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});g.RowDefinitions.Add(new RowDefinition());g.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
        var top=new StackPanel();
        var h=Look.Words(title,25,"#EDEDF0",true);top.Children.Add(h);
        if(text.Length>0){var p=Look.Words(text,14.5,"#A9AAB2");p.Margin=new Thickness(0,8,0,0);p.LineHeight=21;top.Children.Add(p);Look.Rise(p,120);}
        Look.Rise(h,60);
        g.Children.Add(top);
        if(body!=null){Grid.SetRow((FrameworkElement)body,1);g.Children.Add(body);Look.Rise(body,180);}
        var row=new DockPanel{LastChildFill=false};Grid.SetRow(row,2);g.Children.Add(row);
        if(main!=null){main.MinWidth=132;main.Height=42;main.IsDefault=true;DockPanel.SetDock(main,Dock.Right);row.Children.Add(main);}
        if(other!=null){other.Height=42;other.Background=Brushes.Transparent;other.BorderBrush=Brushes.Transparent;other.Foreground=Look.Ink("#A9AAB2");other.Padding=new Thickness(4,8,12,8);DockPanel.SetDock(other,Dock.Left);row.Children.Add(other);}
        return g;
    }

    /// "This is Viola": the mark arrives, then the words.
    internal static Grid Hello(Action next){
        var g=new Grid{Margin=new Thickness(40,0,40,10)};
        g.RowDefinitions.Add(new RowDefinition());g.RowDefinitions.Add(new RowDefinition{Height=GridLength.Auto});
        var middle=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
        var orb=new Grid{Width=190,Height=180,HorizontalAlignment=HorizontalAlignment.Center};
        var mark=Look.Picture("viola_mark_256.png",124,118);mark.RenderTransformOrigin=new Point(0.5,0.5);orb.Children.Add(mark);
        if(!Look.Calm){
            var pop=new ScaleTransform(0.4,0.4);mark.RenderTransform=pop;mark.Opacity=0;
            var spring=new BackEase{Amplitude=0.55,EasingMode=EasingMode.EaseOut};
            mark.BeginAnimation(UIElement.OpacityProperty,Look.Move(0,1,260,120));
            pop.BeginAnimation(ScaleTransform.ScaleXProperty,Look.Move(0.4,1,620,120,spring));pop.BeginAnimation(ScaleTransform.ScaleYProperty,Look.Move(0.4,1,620,120,spring));
        }
        middle.Children.Add(orb);
        var h=Look.Words("This is Viola",30,"#EDEDF0",true);h.TextAlignment=TextAlignment.Center;h.Margin=new Thickness(0,14,0,0);
        var p=Look.Words("Tell Viola what you want done. It sees your screen, moves the mouse, types, and finishes the job in any app.",15,"#A9AAB2");
        p.TextAlignment=TextAlignment.Center;p.LineHeight=22;p.Margin=new Thickness(14,8,14,0);
        middle.Children.Add(h);middle.Children.Add(p);Look.Rise(h,620);Look.Rise(p,760);
        g.Children.Add(middle);
        var b=Look.Press("How it works",next,true);b.HorizontalAlignment=HorizontalAlignment.Center;b.MinWidth=150;b.Height=42;b.IsDefault=true;Grid.SetRow(b,1);g.Children.Add(b);Look.Rise(b,920);
        return g;
    }

    /// "This is how you use it": a small screen where the bar gets a wish, the cursor goes and does it.
    internal static FrameworkElement Demo(){
        var box=new StackPanel{Margin=new Thickness(0,16,0,0)};
        var c=new Canvas{Width=438,Height=178,ClipToBounds=true};
        Action<UIElement,double,double> put=(e,x,y)=>{Canvas.SetLeft(e,x);Canvas.SetTop(e,y);c.Children.Add(e);};
        // an app window with a few rows and a button
        put(new Border{Width=290,Height=118,CornerRadius=new CornerRadius(9),Background=Look.Ink("#24262B"),BorderBrush=Look.Ink("#3B3D43"),BorderThickness=new Thickness(1)},74,52);
        for(int i=0;i<3;i++)put(new Border{Width=new[]{120.0,168,96}[i],Height=7,CornerRadius=new CornerRadius(3.5),Background=Look.Ink("#3B3D43")},94,74+i*19);
        var button=new Border{Width=76,Height=26,CornerRadius=new CornerRadius(8),Background=Look.Ink("#34323F"),BorderBrush=Look.Ink("#5B4F8F"),BorderThickness=new Thickness(1),
            Child=new TextBlock{Text="Save",FontSize=11.5,Foreground=Look.Ink("#EDEDF0"),HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center}};
        put(button,268,130);
        // the bar at the top of the screen
        var said=new TextBlock{Text="Save this file for me",FontSize=12,Foreground=Look.Ink("#EDEDF0"),VerticalAlignment=VerticalAlignment.Center};
        var line=new StackPanel{Orientation=Orientation.Horizontal,Margin=new Thickness(7,0,14,0)};
        line.Children.Add(Look.Picture("glide_64.png",20,20));said.Margin=new Thickness(7,0,0,1);line.Children.Add(said);
        put(new Border{Height=30,CornerRadius=new CornerRadius(15),Background=Look.Ink("#1E1933"),BorderBrush=Look.Ink("#8E80D8"),BorderThickness=new Thickness(1),Child=line},136,8);
        var arrow=new Path{Data=Geometry.Parse("M0,0 L0,17 L4.6,12.9 L7.6,19.4 L10.4,18.1 L7.5,11.8 L13.4,11.4 Z"),Fill=Look.Ink("#C9BDFB"),Stroke=Look.Ink("#242032"),StrokeThickness=1};
        var ripple=new Ellipse{Width=34,Height=34,Stroke=Look.Ink("#C9BDFB"),StrokeThickness=1.6,Opacity=0,RenderTransformOrigin=new Point(0.5,0.5)};
        put(ripple,291,126);put(arrow,306,142);
        if(!Look.Calm){
            var go=new TranslateTransform();arrow.RenderTransform=go;var wave=new ScaleTransform(0.3,0.3);ripple.RenderTransform=wave;
            Func<double[],double[],DoubleAnimationUsingKeyFrames> keys=(at,to)=>{
                var a=new DoubleAnimationUsingKeyFrames{Duration=TimeSpan.FromMilliseconds(3600),RepeatBehavior=RepeatBehavior.Forever};
                for(int i=0;i<at.Length;i++)a.KeyFrames.Add(new SplineDoubleKeyFrame(to[i],KeyTime.FromTimeSpan(TimeSpan.FromMilliseconds(at[i])),new KeySpline(0.35,0,0.2,1)));
                return a;
            };
            go.BeginAnimation(TranslateTransform.XProperty,keys(new[]{0.0,900,1900,3300,3600},new[]{-196.0,-196,0,0,0}));
            go.BeginAnimation(TranslateTransform.YProperty,keys(new[]{0.0,900,1900,3300,3600},new[]{-52.0,-52,0,0,0}));
            arrow.BeginAnimation(UIElement.OpacityProperty,keys(new[]{0.0,250,3250,3600},new[]{0.0,1,1,0}));
            said.BeginAnimation(UIElement.OpacityProperty,keys(new[]{0.0,150,550,3250,3600},new[]{0.0,0,1,1,0}));
            ripple.BeginAnimation(UIElement.OpacityProperty,keys(new[]{0.0,1950,2000,2450,3600},new[]{0.0,0,0.9,0,0}));
            foreach(var p in new[]{ScaleTransform.ScaleXProperty,ScaleTransform.ScaleYProperty})wave.BeginAnimation(p,keys(new[]{0.0,1950,2450,3600},new[]{0.3,0.3,1.35,1.35}));
        }
        box.Children.Add(new Border{Child=c,Height=182,CornerRadius=new CornerRadius(12),Background=Look.Ink("#1C1D21"),BorderBrush=Look.Ink("#2D2E33"),BorderThickness=new Thickness(1),ClipToBounds=true});
        foreach(var pair in new[]{new[]{"\uE768","Press Start Glide and say what you want, or touch the bar and type it."},new[]{"\uE8FB","It asks you before sending, deleting or buying."},new[]{"\uE71A","Press Esc twice, or the stop button, and it stops at once."}}){
            var row=new StackPanel{Orientation=Orientation.Horizontal,Margin=new Thickness(2,11,0,0)};
            var i=Look.Glyph(pair[0],13,"#B3A4F6");i.Width=26;row.Children.Add(i);row.Children.Add(Look.Words(pair[1],13.5,"#DCDDE2"));box.Children.Add(row);
        }
        return box;
    }
}
