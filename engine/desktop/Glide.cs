using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;

/// Start Glide: a bubble leaves the button, flies in an arc to the top centre of the screen and becomes the bar there.
/// It lands exactly where the real bar (viola.exe, class VIOLA_OVERLAY) shows its mark, holds "Starting…" until that bar is
/// on the screen, then fades into it. It has its own thread, so connecting the call can't make it stutter, and it never
/// takes focus or clicks.
internal sealed class GlideBubble {
    // The bar's own measures (engine/src/overlay.rs): margin, mark, gap, chip.
    const double Top=8,Mark=46,Gap=6,ChipH=30,W=220,H=150,Pad=24;
    const double Flight=0.62,MaxHold=25;
    [DllImport("user32.dll")]static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int w,int hh,uint flags);
    [DllImport("user32.dll")]static extern int GetWindowLong(IntPtr h,int i);
    [DllImport("user32.dll")]static extern int SetWindowLong(IntPtr h,int i,int v);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)]static extern IntPtr FindWindowEx(IntPtr parent,IntPtr after,string cls,string title);
    [DllImport("user32.dll")]static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
    [DllImport("kernel32.dll")]static extern IntPtr OpenProcess(uint access,bool inherit,uint pid);
    [DllImport("kernel32.dll")]static extern bool CloseHandle(IntPtr h);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]static extern bool QueryFullProcessImageName(IntPtr h,uint flags,System.Text.StringBuilder name,ref int size);
    [DllImport("user32.dll")]static extern bool IsWindowVisible(IntPtr h);

    readonly Point from;      // the button's mark, in screen pixels
    readonly double fromSize; // and its size, before scaling
    readonly double scale;
    readonly bool calm;       // Windows' "animation effects" are off: no flight, it just appears at the top
    readonly Canvas root=new Canvas{Width=W,Height=H,IsHitTestVisible=false};
    readonly Grid ball=new Grid{Width=Mark,Height=Mark,RenderTransformOrigin=new Point(0.5,0.5)};
    readonly Ellipse ripple=new Ellipse{Width=Mark,Height=Mark,StrokeThickness=1.5,Opacity=0,RenderTransformOrigin=new Point(0.5,0.5)};
    readonly Border chip=new Border{Height=ChipH,CornerRadius=new CornerRadius(ChipH/2),BorderThickness=new Thickness(1),Opacity=0,Padding=new Thickness(12,0,14,0)};
    readonly ScaleTransform size=new ScaleTransform(1,1),stretch=new ScaleTransform(1,1),wave=new ScaleTransform(1,1);
    readonly RotateTransform turn=new RotateTransform(),unturn=new RotateTransform();
    Window window;IntPtr handle;Stopwatch clock;
    double landed=-1,leaving=-1;int px=int.MinValue,py;
    volatile bool cancelled;
    internal Point Target;    // where the mark lands, in screen pixels
    internal double Longest;internal int Frames;double lastFrame=-1; // measured by the test

    GlideBubble(Point from,double fromSize,double scale,bool calm){
        this.from=from;this.fromSize=fromSize;this.scale=scale;this.calm=calm;
        var area=System.Windows.Forms.Screen.PrimaryScreen.WorkingArea;
        Target=new Point(area.Left+area.Width/2.0,area.Top+(Top+Mark/2)*scale);
        Draw();
    }

    static Brush Ink(byte a,byte r,byte g,byte b){var x=new SolidColorBrush(Color.FromArgb(a,r,g,b));x.Freeze();return x;}

    void Draw(){
        var glass=Ink(240,30,25,51);var edge=Ink(178,183,157,251);
        var mark=new Image{Source=Load(),Width=Mark*0.8,Height=Mark*0.8,Stretch=Stretch.Uniform,HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
        RenderOptions.SetBitmapScalingMode(mark,BitmapScalingMode.HighQuality);
        ball.Children.Add(new Ellipse{Fill=glass,Stroke=edge,StrokeThickness=1.4});
        // a soft light at the top left makes it a bubble, not a flat disc
        ball.Children.Add(new Ellipse{Margin=new Thickness(3),Fill=new RadialGradientBrush{GradientOrigin=new Point(0.3,0.22),Center=new Point(0.3,0.22),RadiusX=0.6,RadiusY=0.6,GradientStops={new GradientStop(Color.FromArgb(70,220,208,255),0),new GradientStop(Color.FromArgb(0,220,208,255),1)}}});
        ball.Children.Add(mark);
        var moves=new TransformGroup();moves.Children.Add(size);moves.Children.Add(unturn);moves.Children.Add(stretch);moves.Children.Add(turn); // stretched along its way, the mark stays upright
        ball.RenderTransform=moves;
        ripple.Stroke=edge;ripple.RenderTransform=wave;
        chip.Background=glass;chip.BorderBrush=Ink(70,183,157,251);
        var row=new StackPanel{Orientation=Orientation.Horizontal,VerticalAlignment=VerticalAlignment.Center};
        row.Children.Add(new Ellipse{Width=7,Height=7,Fill=Ink(255,183,157,251),Margin=new Thickness(0,1,8,0)});
        row.Children.Add(new TextBlock{Text="Starting…",FontFamily=new FontFamily("Segoe UI"),FontSize=12,FontWeight=FontWeights.SemiBold,Foreground=Ink(255,246,243,255)});
        chip.Child=row;
        Canvas.SetLeft(ball,(W-Mark)/2);Canvas.SetTop(ball,Pad);
        Canvas.SetLeft(ripple,(W-Mark)/2);Canvas.SetTop(ripple,Pad);
        chip.Measure(new Size(double.PositiveInfinity,ChipH));
        Canvas.SetLeft(chip,(W-chip.DesiredSize.Width)/2);Canvas.SetTop(chip,Pad+Mark+Gap);
        root.Children.Add(ripple);root.Children.Add(chip);root.Children.Add(ball);
    }

    static BitmapSource Load(){ // its own copy: the window's cache belongs to another thread
        using(var s=typeof(GlideBubble).Assembly.GetManifestResourceStream("glide_64.png")){
            var b=new BitmapImage();b.BeginInit();b.CacheOption=BitmapCacheOption.OnLoad;b.StreamSource=s;b.EndInit();b.Freeze();return b;
        }
    }

    static double Clamp(double v){return v<0?0:v>1?1:v;}
    static double Ease(double k){return k<0.5?4*k*k*k:1-Math.Pow(-2*k+2,3)/2;} // leaves softly, arrives softly

    /// The mark's centre at flight progress k: up along the button's side first, then over to the middle.
    Point Path(double k){
        double e=Ease(k);
        var bend=new Point(from.X+(Target.X-from.X)*0.18,Target.Y+(from.Y-Target.Y)*0.12);
        double a=(1-e)*(1-e),b=2*(1-e)*e,c=e*e;
        return new Point(a*from.X+b*bend.X+c*Target.X,a*from.Y+b*bend.Y+c*Target.Y);
    }

    /// Everything at time t. Returns the mark's centre in screen pixels.
    internal Point Pose(double t,double held,double gone){
        double k=calm?1:Clamp(t/Flight);
        var at=Path(k);
        double grow=fromSize/Mark+(1-fromSize/Mark)*Ease(k);
        // stretched along the way it goes, more the faster it is
        var ahead=Path(Math.Min(1,k+0.01));
        double speed=k>=1?0:Math.Sqrt(Math.Pow(ahead.X-at.X,2)+Math.Pow(ahead.Y-at.Y,2))/(0.01*Flight)/scale;
        double pull=Math.Min(0.34,speed/7000);
        double way=k>=1?0:Math.Atan2(ahead.Y-at.Y,ahead.X-at.X)*180/Math.PI;
        double sx=1+pull,sy=1-pull*0.55;
        if(held>=0&&!calm){double j=0.16*Math.Exp(-7*held)*Math.Cos(24*held);sx=1+j;sy=1-j;way=0;} // lands like jelly
        double breath=held>0.6&&!calm?1+0.02*Math.Sin((held-0.6)*3):1;
        size.ScaleX=size.ScaleY=grow*breath;
        stretch.ScaleX=sx;stretch.ScaleY=sy;
        turn.Angle=way;unturn.Angle=-way;
        double r=held<0?0:Clamp(held/0.5);
        wave.ScaleX=wave.ScaleY=1+0.55*r;ripple.Opacity=held<0||calm?0:0.7*(1-r);
        double show=held<0?0:Clamp((held-0.05)/0.16);
        chip.Opacity=show;
        root.Opacity=gone<0?(calm?Clamp(t/0.15):Clamp(t/0.05)):1-Clamp(gone/0.16);
        return at;
    }

    /// Our own bar, from the viola.exe next to this program: another copy of Viola may be running too.
    static bool BarShows(){
        for(var h=FindWindowEx(IntPtr.Zero,IntPtr.Zero,"VIOLA_OVERLAY",null);h!=IntPtr.Zero;h=FindWindowEx(IntPtr.Zero,h,"VIOLA_OVERLAY",null)){
            if(!IsWindowVisible(h))continue;
            uint pid;GetWindowThreadProcessId(h,out pid);
            var p=OpenProcess(0x1000,false,pid);if(p==IntPtr.Zero)continue;
            var name=new System.Text.StringBuilder(1024);int n=1024;bool ok=QueryFullProcessImageName(p,0,name,ref n);CloseHandle(p);
            if(ok&&name.ToString().StartsWith(AppDomain.CurrentDomain.BaseDirectory,StringComparison.OrdinalIgnoreCase))return true;
        }
        return false;
    }

    void Frame(object sender,EventArgs e){
        double t=clock.Elapsed.TotalSeconds;
        if(lastFrame>=0){Longest=Math.Max(Longest,t-lastFrame);}lastFrame=t;Frames++;
        if(landed<0&&(calm||t>=Flight))landed=t;
        double held=landed<0?-1:t-landed;
        if(leaving<0&&landed>=0&&(cancelled||held>MaxHold||(held>0.12&&BarShows())))leaving=t;
        if(leaving<0&&cancelled)leaving=t;
        double gone=leaving<0?-1:t-leaving;
        var at=Pose(t,held,gone);
        int x=(int)Math.Round(at.X-W/2*scale),y=(int)Math.Round(at.Y-(Pad+Mark/2)*scale);
        if(x!=px||y!=py){px=x;py=y;SetWindowPos(handle,new IntPtr(-1),x,y,0,0,0x0001|0x0010);} // topmost, no size, no focus
        if(gone>0.18){CompositionTarget.Rendering-=Frame;window.Close();Dispatcher.CurrentDispatcher.BeginInvokeShutdown(DispatcherPriority.Background);}
    }

    void Run(){
        window=new Window{WindowStyle=WindowStyle.None,AllowsTransparency=true,Background=Brushes.Transparent,Topmost=true,ShowActivated=false,
            ShowInTaskbar=false,ResizeMode=ResizeMode.NoResize,Width=W,Height=H,Left=-9000,Top=-9000,Content=root,Title="Glide",IsHitTestVisible=false,Focusable=false};
        window.SourceInitialized+=(s,e)=>{
            handle=new WindowInteropHelper(window).Handle;
            SetWindowLong(handle,-20,GetWindowLong(handle,-20)|0x20|0x80|0x08000000); // clicks go through, no taskbar, never active
        };
        Pose(0,-1,-1);
        window.Show();
        clock=Stopwatch.StartNew();
        CompositionTarget.Rendering+=Frame;
        Dispatcher.Run();
    }

    /// Starts it and returns at once. from: the centre of the button's mark in screen pixels.
    internal static GlideBubble Fly(Point from,double fromSize,double scale,bool calm,Action<GlideBubble> over=null){
        GlideBubble b=null;var made=new ManualResetEvent(false);
        var t=new Thread(()=>{
            try{b=new GlideBubble(from,fromSize,scale,calm);made.Set();b.Run();}
            catch(Exception){} // an animation must never stop Glide itself
            finally{made.Set();if(over!=null)over(b);}
        }){IsBackground=true,Name="viola-glide-bubble"};
        t.SetApartmentState(ApartmentState.STA);t.Start();made.WaitOne(500);
        return b;
    }
    internal void Cancel(){cancelled=true;}

    /// Test: the poses along the way in one picture, and (live=true) one real flight with its frame times.
    internal static string Check(string png,bool live){
        var sheet=new DrawingVisual();var b=new GlideBubble(new Point(287,903),36,1,false){Target=new Point(960,31)};
        using(var dc=sheet.RenderOpen()){
            dc.DrawRectangle(Ink(255,24,25,28),null,new Rect(0,0,1920,1080));
            foreach(double t in new[]{0.02,0.15,0.22,0.27,0.31,0.35,0.40,0.47,0.62}){
                var at=b.Pose(t,-1,-1);b.root.Opacity=1;Snap(dc,b,at,0,0);
            }
            int i=0;
            foreach(double held in new[]{0.0,0.06,0.13,0.2,0.4,1.2}){b.Pose(Flight,held,-1);Snap(dc,b,new Point(500+i*230,560),0,0);i++;}
        }
        var bmp=new RenderTargetBitmap(1920,1080,96,96,PixelFormats.Pbgra32);bmp.Render(sheet);
        var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));using(var f=File.Create(png))enc.Save(f);
        if(!live)return "poses drawn";
        var done=new ManualResetEvent(false);GlideBubble r=null;
        var x=Fly(new Point(287,903),36,1,false,q=>{r=q;done.Set();});
        Thread.Sleep(900);if(x!=null)x.Cancel();done.WaitOne(3000);
        return r==null?"failed":r.Frames+" frames, longest gap "+(r.Longest*1000).ToString("0")+" ms";
    }
    static void Snap(DrawingContext dc,GlideBubble b,Point at,double dx,double dy){
        b.root.Measure(new Size(W,H));b.root.Arrange(new Rect(0,0,W,H));b.root.UpdateLayout();
        var one=new RenderTargetBitmap((int)W*2,(int)H*2,192,192,PixelFormats.Pbgra32);one.Render(b.root);
        dc.DrawImage(one,new Rect(at.X-W/2+dx,at.Y-(Pad+Mark/2)+dy,W,H));
    }
}
