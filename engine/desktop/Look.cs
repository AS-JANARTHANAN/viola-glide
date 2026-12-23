using System;
using System.Collections.Generic;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;

/// Colours, pictures and small building blocks that the window, the welcome steps and the setup program share.
internal static class Look {
    static readonly Dictionary<string,BitmapSource> pictures=new Dictionary<string,BitmapSource>();
    internal static readonly FontFamily Icons=new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets");
    internal static bool Still; // no animation: previews, or Windows' own setting
    internal static bool Calm{get{return Still||!SystemParameters.ClientAreaAnimation;}}

    internal static void Load(){
        var app=Application.Current??new Application{ShutdownMode=ShutdownMode.OnExplicitShutdown};
        using(var s=typeof(Look).Assembly.GetManifestResourceStream("Look.xaml"))
            app.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Load(s));
    }
    static readonly Dictionary<string,Brush> inks=new Dictionary<string,Brush>();
    /// One brush per colour, frozen: they are shared, so nothing may animate them.
    internal static Brush Ink(string hex){
        Brush b;
        if(inks.TryGetValue(hex,out b))return b;
        b=(Brush)new BrushConverter().ConvertFromString(hex);if(b.CanFreeze)b.Freeze();
        return inks[hex]=b;
    }
    internal static Color Tone(string hex){return (Color)ColorConverter.ConvertFromString(hex);}
    internal static Style Of(string key){return (Style)Application.Current.Resources[key];}

    internal static BitmapSource Png(string name){
        BitmapSource b;
        if(pictures.TryGetValue(name,out b))return b;
        using(var s=typeof(Look).Assembly.GetManifestResourceStream(name)){
            if(s==null)throw new FileNotFoundException("Missing picture: "+name);
            var bmp=new BitmapImage();
            bmp.BeginInit();bmp.CacheOption=BitmapCacheOption.OnLoad;bmp.StreamSource=s;bmp.EndInit();bmp.Freeze();
            return pictures[name]=bmp;
        }
    }
    internal static Image Picture(string name,double w,double h){
        var i=new Image{Source=Png(name),Width=w,Height=h,Stretch=Stretch.Uniform};
        RenderOptions.SetBitmapScalingMode(i,BitmapScalingMode.HighQuality);
        return i;
    }
    internal static TextBlock Glyph(string code,double size,string color){
        return new TextBlock{Text=code,FontFamily=Icons,FontSize=size,Foreground=Ink(color),VerticalAlignment=VerticalAlignment.Center};
    }
    internal static TextBlock Words(string text,double size,string color,bool strong=false){
        return new TextBlock{Text=text,FontSize=size,Foreground=Ink(color),FontWeight=strong?FontWeights.SemiBold:FontWeights.Normal,TextWrapping=TextWrapping.Wrap};
    }
    internal static Button Press(string label,Action act,bool primary=false){
        var b=new Button{Content=label,Style=Of(primary?"PrimaryBtn":"Tile"),HorizontalAlignment=HorizontalAlignment.Left,HorizontalContentAlignment=HorizontalAlignment.Center};
        b.Click+=(s,e)=>act();
        return b;
    }
    /// A text box with a hint, in a rounded frame.
    internal static Border Field(TextBox box,string hint){
        var h=Words(hint,14,"#7C7E88");h.IsHitTestVisible=false;h.Margin=new Thickness(3,0,0,0);h.VerticalAlignment=VerticalAlignment.Center;h.TextWrapping=TextWrapping.NoWrap;
        box.BorderThickness=new Thickness(0);box.Background=Brushes.Transparent;box.Foreground=Ink("#EDEDF0");box.FontSize=14.5;box.VerticalContentAlignment=VerticalAlignment.Center;
        box.TextChanged+=(s,e)=>h.Visibility=box.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
        h.Visibility=box.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
        System.Windows.Automation.AutomationProperties.SetName(box,hint);
        var g=new Grid();g.Children.Add(h);g.Children.Add(box);
        var frame=new Border{Child=g,Height=44,CornerRadius=new CornerRadius(11),Background=Ink("#24262B"),BorderBrush=Ink("#3B3D43"),BorderThickness=new Thickness(1),Padding=new Thickness(12,0,12,0)};
        box.GotKeyboardFocus+=(s,e)=>frame.BorderBrush=Ink("#8E80D8");box.LostKeyboardFocus+=(s,e)=>frame.BorderBrush=Ink("#3B3D43");
        return frame;
    }
    internal static DoubleAnimation Move(double from,double to,double ms,double delay=0,IEasingFunction ease=null){
        return new DoubleAnimation(from,to,TimeSpan.FromMilliseconds(ms)){BeginTime=TimeSpan.FromMilliseconds(delay),EasingFunction=ease??new CubicEase{EasingMode=EasingMode.EaseOut}};
    }
    /// Fades and rises into place.
    internal static void Rise(UIElement e,double delay,double by=14){
        if(Calm)return;
        var t=new TranslateTransform(0,by);e.RenderTransform=t;e.Opacity=0;
        e.BeginAnimation(UIElement.OpacityProperty,Move(0,1,320,delay));
        t.BeginAnimation(TranslateTransform.YProperty,Move(by,0,420,delay));
    }

    [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr hwnd,int attr,ref int value,int size);
    /// The native title bar follows the dark window; round: rounded corners for a window without one (Windows 11).
    internal static void Dark(Window w,bool round=false){
        w.SourceInitialized+=(s,e)=>{
            try{
                var h=new System.Windows.Interop.WindowInteropHelper(w).Handle;
                int on=1,caption=0x00201D1C,text=0x00F0EDED,corner=2;
                DwmSetWindowAttribute(h,20,ref on,4);DwmSetWindowAttribute(h,35,ref caption,4);DwmSetWindowAttribute(h,36,ref text,4);
                if(round)DwmSetWindowAttribute(h,33,ref corner,4);
            }catch{}
        };
    }
    internal static void Save(FrameworkElement root,string path,int w,int h,double dpi=96){
        root.Measure(new Size(w,h));root.Arrange(new Rect(0,0,w,h));root.UpdateLayout();
        var b=new RenderTargetBitmap((int)(w*dpi/96),(int)(h*dpi/96),dpi,dpi,PixelFormats.Pbgra32);b.Render(root);
        var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(b));using(var f=File.Create(path))png.Save(f);
    }
}
