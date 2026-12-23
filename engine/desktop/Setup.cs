using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using Microsoft.Win32;

[assembly:AssemblyTitle("Viola Setup")]
[assembly:AssemblyProduct("Viola")]
[assembly:AssemblyVersion("0.1.0.0")]

/// ViolaSetup.exe: shows what Viola is, puts it on this PC (no administrator, only for this Windows user) and opens it for the
/// name, the key and the phone. The same program without a payload is Uninstall.exe.
///   ViolaSetup.exe --quiet [--to folder] [--plain]     installs without a window; --plain: no shortcuts, no entry in Windows
internal static class Setup {
    const string Marker="viola.installed",Entry=@"Software\Microsoft\Windows\CurrentVersion\Uninstall\ViolaApp";
    static readonly string Local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    static string folder=Path.Combine(Local,"Programs","Viola");
    static readonly string Data=Path.Combine(Local,"ViolaApp");
    static string App{get{return Path.Combine(folder,"ViolaDesktop.exe");}}
    static Square square;
    static bool plain;

    static Stream Payload(){return typeof(Setup).Assembly.GetManifestResourceStream("app.zip");}

    [STAThread]static int Main(string[] args){
        bool quiet=Array.IndexOf(args,"--quiet")>=0;plain=Array.IndexOf(args,"--plain")>=0;
        int to=Array.IndexOf(args,"--to");if(to>=0&&to+1<args.Length)folder=Path.GetFullPath(args[to+1]);else if(!File.Exists(Path.Combine(folder,Marker)))folder=Installed()??folder;
        bool remove=Payload()==null;
        try{
            if(args.Length>1&&args[0]=="--preview"){Look.Still=true;Look.Load();Preview(args[1],args.Length>2?args[2]:"install");return 0;}
            if(quiet){if(remove)Remove(false);else Install(null,false);return 0;}
            Look.Load();square=new Square(remove?"Remove Viola":"Viola Setup",remove?0:8);
            square.Closed=()=>Application.Current.Shutdown();
            if(remove)AskRemove(args);
            else square.Go(Square.Hello(()=>square.Go(Square.Page("This is how you use it","",Square.Demo(),Look.Press("Next",AskInstall,true)),1)),0);
            square.window.Show();square.window.Activate();
            return Application.Current.Run();
        }catch(Exception ex){
            if(quiet){Console.Error.WriteLine(ex.Message);try{File.WriteAllText(Path.Combine(Path.GetTempPath(),"ViolaSetup.log"),ex.ToString());}catch{}return 1;}
            MessageBox.Show(ex.Message,"Viola Setup");return 1;
        }
    }

    /// Where Viola is on this PC already, as Windows' list of apps knows it; null when it isn't. An update goes to the same place.
    static string Installed(){
        try{using(var k=Registry.CurrentUser.OpenSubKey(Entry)){
            string at=k==null?null:k.GetValue("InstallLocation") as string;
            return !string.IsNullOrEmpty(at)&&File.Exists(Path.Combine(at,Marker))?Path.GetFullPath(at):null;
        }}catch{return null;}
    }

    // ── The folder ───────────────────────────────────────────────────────────
    const long Needs=200L<<20; // unpacked about 65 MB, and an update keeps the old one beside it until it is done
    /// The folder Viola gets when this one is picked: a folder of its own in it, unless it is an empty or an own one called Viola.
    internal static string Own(string picked){
        string at=Path.GetFullPath(picked);
        return Path.GetFileName(at.TrimEnd('\\')).Equals("Viola",StringComparison.OrdinalIgnoreCase)?at.TrimEnd('\\'):Path.Combine(at,"Viola");
    }
    /// Why Viola can't be put there, in plain words; "" when it can.
    internal static string Refuses(string at){
        if(at.StartsWith(@"\\"))return "Choose a folder on this PC, not on the network.";
        DriveInfo drive;
        try{drive=new DriveInfo(Path.GetPathRoot(at));if(!drive.IsReady)return "This drive isn't ready.";}catch{return "This drive isn't there.";}
        if(drive.DriveType==DriveType.Network||drive.DriveType==DriveType.CDRom)return "Choose a folder on a drive of this PC.";
        if(drive.AvailableFreeSpace<Needs)return "There isn't enough free space on "+drive.Name.TrimEnd('\\')+" Viola needs 200 MB.";
        try{
            if(File.Exists(at))return "There is a file with this name.";
            if(Directory.Exists(at)&&Directory.GetFileSystemEntries(at).Length>0&&!File.Exists(Path.Combine(at,Marker)))return "This folder has other files in it. Choose another one.";
            string near=at;while(!Directory.Exists(near))near=Path.GetDirectoryName(near);
            string probe=Path.Combine(near,"viola-"+Guid.NewGuid().ToString("N"));Directory.CreateDirectory(probe);Directory.Delete(probe);
        }catch{return "Windows doesn't let Viola write there without an administrator. Choose another folder, for example D:\\Viola.";}
        return "";
    }
    static string Room(){try{return "Needs 200 MB. "+(new DriveInfo(Path.GetPathRoot(folder)).AvailableFreeSpace/(1L<<30)).ToString("N0")+" GB free on "+Path.GetPathRoot(folder).TrimEnd('\\');}catch{return "Needs 200 MB.";}}

    // ── Install ──────────────────────────────────────────────────────────────
    static Grid InstallPage(out CheckBox desktop,Action go){
        var body=new StackPanel{Margin=new Thickness(0,22,0,0)};
        bool update=File.Exists(Path.Combine(folder,Marker));
        var where=new DockPanel();var text=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
        text.Children.Add(Look.Words(update?"Installed in":"Install in",13,"#9698A3"));
        var p=Look.Words(folder,13.5,"#DCDDE2");p.Margin=new Thickness(0,3,0,0);text.Children.Add(p);
        var says=Look.Words(Room(),12.5,"#9698A3");says.Margin=new Thickness(0,4,0,0);
        if(!update){ // an update stays where Viola is, as with other programs
            text.Children.Add(says);
            var change=Look.Press("Change",()=>{
                string picked=PickFolder.Ask(square.window,folder);if(picked==null)return;
                string at=Own(picked),why=Refuses(at);
                if(why.Length==0){folder=at;p.Text=at;says.Text=File.Exists(Path.Combine(at,Marker))?"Viola is there already and will be updated.":Room();}else says.Text=why;
                says.Foreground=Look.Ink(why.Length==0?"#9698A3":"#F5C26B");
            });
            change.VerticalAlignment=VerticalAlignment.Center;change.Margin=new Thickness(12,0,0,0);DockPanel.SetDock(change,Dock.Right);where.Children.Add(change);
        }
        where.Children.Add(text);
        body.Children.Add(new Border{Child=where,Background=Look.Ink("#24262B"),BorderBrush=Look.Ink("#36373D"),BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(11),Padding=new Thickness(14,10,14,12)});
        desktop=new CheckBox{Content="Put a shortcut on the desktop",IsChecked=true,Margin=new Thickness(2,18,0,0)};body.Children.Add(desktop);
        var note=Look.Words("No administrator needed. Your chats and your key stay on this PC, and Windows Settings can remove Viola at any time.",13,"#9698A3");note.Margin=new Thickness(2,18,0,0);note.LineHeight=19;body.Children.Add(note);
        return Square.Page(update?"Update Viola":"Install Viola","Only for you, on this PC.",body,Look.Press(update?"Update":"Install",go,true));
    }
    static void AskInstall(){CheckBox desktop=null;square.Go(InstallPage(out desktop,()=>Working(desktop.IsChecked==true)),2);}

    static Grid WorkPage(out Border bar,out TextBlock says){
        var body=new StackPanel{VerticalAlignment=VerticalAlignment.Center};
        var mark=Look.Picture("viola_mark_256.png",92,88);mark.Margin=new Thickness(0,0,0,30);body.Children.Add(mark);
        if(!Look.Calm){
            var turn=new ScaleTransform(1,1);mark.RenderTransformOrigin=new Point(0.5,0.5);mark.RenderTransform=turn;
            var breathe=new DoubleAnimation(1,1.06,TimeSpan.FromSeconds(1.1)){AutoReverse=true,RepeatBehavior=RepeatBehavior.Forever,EasingFunction=new SineEase{EasingMode=EasingMode.EaseInOut}};
            turn.BeginAnimation(ScaleTransform.ScaleXProperty,breathe);turn.BeginAnimation(ScaleTransform.ScaleYProperty,breathe);
        }
        bar=new Border{Height=6,Width=0,CornerRadius=new CornerRadius(3),Background=Look.Ink("#B3A4F6"),HorizontalAlignment=HorizontalAlignment.Left};
        body.Children.Add(new Border{Child=bar,Height=6,CornerRadius=new CornerRadius(3),Background=Look.Ink("#2D2E33"),Width=360});
        says=Look.Words("Getting ready…",13.5,"#A9AAB2");says.TextAlignment=TextAlignment.Center;says.Margin=new Thickness(0,14,0,0);body.Children.Add(says);
        return Square.Page("Installing","",body,null);
    }
    static async void Working(bool desktop){
        Border bar;TextBlock says;square.Go(WorkPage(out bar,out says),2);
        double shown=0;
        Action<double,string> tell=(k,text)=>square.window.Dispatcher.BeginInvoke(new Action(()=>{
            says.Text=text;if(k*360-shown<3&&k<1)return;
            shown=k*360;bar.BeginAnimation(FrameworkElement.WidthProperty,new DoubleAnimation(shown,TimeSpan.FromMilliseconds(220)));}));
        try{
            await Task.Run(()=>Install(tell,desktop));
            await Task.Delay(500);
            Process.Start(new ProcessStartInfo(App,File.Exists(Path.Combine(Data,"set.up"))?"":"--welcome"){WorkingDirectory=folder,UseShellExecute=false});
            await Task.Delay(900); // the next page opens at the same place, then this window goes
            Application.Current.Shutdown();
        }catch(Exception ex){
            var why=Look.Words(ex.Message,14,"#F5C26B");why.Margin=new Thickness(0,20,0,0);
            square.Go(Square.Page("It did not work","Nothing of the old version was changed.",why,Look.Press("Try again",AskInstall,true)),2);
        }
    }

    /// Unpacks beside the old version, swaps the folders, and only then removes the old one.
    static void Install(Action<double,string> tell,bool desktop){
        tell=tell??((k,t)=>{});
        if(Directory.Exists(folder)&&Directory.GetFileSystemEntries(folder).Length>0&&!File.Exists(Path.Combine(folder,Marker)))
            throw new IOException("This folder has other files in it: "+folder);
        string fresh=Free(".new"),old=Free(".old");
        Directory.CreateDirectory(fresh);File.WriteAllText(Path.Combine(fresh,Marker),"");
        using(var zip=new ZipArchive(Payload(),ZipArchiveMode.Read)){
            long all=0,done=0;foreach(var e in zip.Entries)all+=e.Length;
            string root=Path.GetFullPath(fresh)+Path.DirectorySeparatorChar;
            foreach(var e in zip.Entries){
                string file=Path.GetFullPath(Path.Combine(fresh,e.FullName));
                if(!file.StartsWith(root,StringComparison.OrdinalIgnoreCase))throw new IOException("Damaged setup file.");
                if(e.Name.Length==0){Directory.CreateDirectory(file);continue;}
                Directory.CreateDirectory(Path.GetDirectoryName(file));e.ExtractToFile(file,true);
                done+=e.Length;tell(0.92*done/Math.Max(1,all),"Copying Viola to this PC…");
            }
        }
        tell(0.94,"Finishing…");
        Quit();
        if(Directory.Exists(folder)){if(Directory.GetFileSystemEntries(folder).Length==0)Directory.Delete(folder);else Patient(()=>Directory.Move(folder,old));}
        Directory.CreateDirectory(Path.GetDirectoryName(folder));
        try{Patient(()=>Directory.Move(fresh,folder));}
        catch{if(Directory.Exists(old)&&!Directory.Exists(folder))Directory.Move(old,folder);throw;}
        Leftover(old); // a file still in use goes with the next update
        if(!plain){Shortcuts(desktop);Register();}
        tell(1,"Done");
    }
    /// Deletes a folder only when it is one that this program made. The marker goes last: when a file is in use, the rest stays Viola's.
    static void Drop(string dir){
        if(!Directory.Exists(dir))return;
        string marker=Path.Combine(dir,Marker);
        if(!File.Exists(marker))throw new IOException("This folder is not Viola's: "+dir);
        foreach(var d in Directory.GetDirectories(dir))Directory.Delete(d,true);
        foreach(var f in Directory.GetFiles(dir))if(!f.Equals(marker,StringComparison.OrdinalIgnoreCase))File.Delete(f);
        File.Delete(marker);Directory.Delete(dir);
    }
    /// A folder name beside Viola's that is free. What earlier updates left there goes first, as far as Windows lets it; it never stops an update.
    static string Free(string ending){
        string free=null;
        for(int i=1;i<20;i++){
            string at=folder+ending+(i==1?"":i.ToString());
            if(Leftover(at)&&free==null)free=at;
        }
        if(free==null)throw new IOException("Please delete the old folders named "+Path.GetFileName(folder)+ending+" in "+Path.GetDirectoryName(folder)+".");
        return free;
    }
    /// Clears one leftover folder. True when nothing is there (any more). One without the marker goes only when every file in it is one of Viola's.
    static bool Leftover(string dir){
        if(File.Exists(dir))return false;
        if(!Directory.Exists(dir))return true;
        try{
            string marker=Path.Combine(dir,Marker);
            if(!File.Exists(marker)){if(!Ours(dir))return false;File.WriteAllText(marker,"");}
            Drop(dir);return !Directory.Exists(dir);
        }catch(IOException){return false;}catch(UnauthorizedAccessException){return false;}
    }
    static bool Ours(string dir){
        if(Payload()==null)return false;
        var names=new System.Collections.Generic.HashSet<string>(StringComparer.OrdinalIgnoreCase);
        using(var zip=new ZipArchive(Payload(),ZipArchiveMode.Read))foreach(var e in zip.Entries)names.Add(e.FullName.Replace('/','\\'));
        foreach(var f in Directory.GetFiles(dir,"*",SearchOption.AllDirectories)){
            string name=f.Substring(dir.Length).TrimStart('\\');
            if(!names.Contains(name)&&name.IndexOf("__pycache__",StringComparison.OrdinalIgnoreCase)<0)return false;
        }
        return true;
    }
    static void Patient(Action a){for(int i=0;;i++)try{a();return;}catch(IOException){if(i>40)throw;Thread.Sleep(150);}catch(UnauthorizedAccessException){if(i>40)throw;Thread.Sleep(150);}}

    /// Asks the installed Viola to end and waits until it has. Only programs from its own folder count.
    static void Quit(){
        if(!File.Exists(App))return;
        try{Process.Start(new ProcessStartInfo(App,"--quit"){UseShellExecute=false}).WaitForExit(3000);}catch{}
        for(int i=0;i<60&&Runs(false);i++)Thread.Sleep(150);
        Runs(true);
    }
    static bool Runs(bool end){
        bool any=false;string root=Path.GetFullPath(folder)+Path.DirectorySeparatorChar;
        foreach(var name in new[]{"ViolaDesktop","viola","pythonw","ReadImage"})foreach(var p in Process.GetProcessesByName(name))using(p)try{
            if(!p.MainModule.FileName.StartsWith(root,StringComparison.OrdinalIgnoreCase))continue;
            any=true;if(end){p.Kill();p.WaitForExit(2000);}
        }catch{}
        return any;
    }

    // ── Shortcuts and the entry in Windows' list of apps ─────────────────────
    static object Shell(){return Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));}
    static object Call(object o,string name,BindingFlags how,params object[] a){return o.GetType().InvokeMember(name,how,null,o,a);}
    static string Target(string link){try{return Convert.ToString(Call(Call(Shell(),"CreateShortcut",BindingFlags.InvokeMethod,link),"TargetPath",BindingFlags.GetProperty));}catch{return "";}}
    static string[] Places(){return new[]{Environment.GetFolderPath(Environment.SpecialFolder.Programs),Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory)};}
    static void Shortcuts(bool desktop){
        var at=Places();
        for(int i=0;i<(desktop?2:1);i++){
            string link=Path.Combine(at[i],"Viola.lnk");
            if(File.Exists(link)&&!Target(link).Equals(App,StringComparison.OrdinalIgnoreCase))link=Path.Combine(at[i],"Viola Glide.lnk"); // the name belongs to another program: leave that one alone
            var s=Call(Shell(),"CreateShortcut",BindingFlags.InvokeMethod,link);
            Call(s,"TargetPath",BindingFlags.SetProperty,App);Call(s,"WorkingDirectory",BindingFlags.SetProperty,folder);
            Call(s,"Description",BindingFlags.SetProperty,"Viola: tell it what to do on your screen");Call(s,"Save",BindingFlags.InvokeMethod);
        }
    }
    static void Register(){
        using(var k=Registry.CurrentUser.CreateSubKey(Entry)){
            k.SetValue("DisplayName","Viola");k.SetValue("DisplayVersion",typeof(Setup).Assembly.GetName().Version.ToString(3));k.SetValue("Publisher","Viola open source");
            k.SetValue("DisplayIcon",App);k.SetValue("InstallLocation",folder);k.SetValue("UninstallString","\""+Path.Combine(folder,"Uninstall.exe")+"\"");
            k.SetValue("NoModify",1);k.SetValue("NoRepair",1);
        }
    }

    // ── Remove ───────────────────────────────────────────────────────────────
    static void AskRemove(string[] args){
        string here=AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        if(Array.IndexOf(args,"--to")<0){ // a program can't delete itself: a copy in the temp folder does it
            string copy=Path.Combine(Path.GetTempPath(),"ViolaUninstall.exe");File.Copy(typeof(Setup).Assembly.Location,copy,true);
            Process.Start(new ProcessStartInfo(copy,"--to \""+here+"\""){UseShellExecute=false,WorkingDirectory=Path.GetTempPath()});
            Environment.Exit(0);
        }
        var all=new CheckBox{Content="Also delete my chats, my key and my settings",Margin=new Thickness(2,24,0,0)};
        var says=Look.Words("",13.5,"#F5C26B");says.Margin=new Thickness(2,16,0,0);
        var body=new StackPanel();body.Children.Add(all);body.Children.Add(says);
        Button go=null;go=Look.Press("Remove",async()=>{
            go.IsEnabled=false;says.Text="Removing…";bool data=all.IsChecked==true;
            try{await Task.Run(()=>Remove(data));square.Go(Square.Page("Viola is removed",data?"":"Your chats and settings are still in "+Data+".",null,Look.Press("Close",()=>square.window.Close(),true)),0);}
            catch(Exception ex){says.Text=ex.Message;go.IsEnabled=true;}
        },true);
        square.Go(Square.Page("Remove Viola?","The program is deleted from this PC.",body,go,Look.Press("Keep it",()=>square.window.Close())),0);
    }
    static void Remove(bool data){
        if(!File.Exists(Path.Combine(folder,Marker)))throw new IOException("Viola is not installed in "+folder);
        Quit();
        if(!plain){
            foreach(var place in Places())foreach(var name in new[]{"Viola.lnk","Viola Glide.lnk"}){
                string link=Path.Combine(place,name);if(File.Exists(link)&&Target(link).Equals(App,StringComparison.OrdinalIgnoreCase))File.Delete(link);
            }
            Registry.CurrentUser.DeleteSubKeyTree(Entry,false);
            using(var r=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run",true))if(r!=null)r.DeleteValue("ViolaApp",false);
        }
        Patient(()=>Drop(folder));
        if(data&&Directory.Exists(Data))Directory.Delete(Data,true);
    }

    static void Preview(string png,string what){
        if(what=="fresh"){folder=@"D:\Viola";what="install";}
        square=new Square("Viola Setup",8);
        if(what=="install"){CheckBox c;square.Go(InstallPage(out c,()=>{}),2);}
        else{Border bar;TextBlock says;var p=WorkPage(out bar,out says);bar.Width=214;says.Text="Copying Viola to this PC…";square.Go(p,2);}
        Look.Save((FrameworkElement)square.window.Content,png,(int)Square.Side,(int)Square.Side);
    }
}

/// Windows' own window for choosing a folder.
internal static class PickFolder {
    [System.Runtime.InteropServices.ComImport,System.Runtime.InteropServices.Guid("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")]class Dialog{}
    [System.Runtime.InteropServices.ComImport,System.Runtime.InteropServices.Guid("42F85136-DB7E-439C-85F1-E4075D135FC8"),System.Runtime.InteropServices.InterfaceType(System.Runtime.InteropServices.ComInterfaceType.InterfaceIsIUnknown)]
    interface IFileDialog {
        [System.Runtime.InteropServices.PreserveSig]int Show(IntPtr owner);
        void SetFileTypes(uint n,IntPtr types);void SetFileTypeIndex(uint i);void GetFileTypeIndex(out uint i);void Advise(IntPtr events,out uint cookie);void Unadvise(uint cookie);
        void SetOptions(uint options);void GetOptions(out uint options);void SetDefaultFolder(IItem item);void SetFolder(IItem item);void GetFolder(out IItem item);void GetCurrentSelection(out IItem item);
        void SetFileName([System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.LPWStr)]string name);
        void GetFileName([System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.LPWStr)]out string name);
        void SetTitle([System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.LPWStr)]string title);
        void SetOkButtonLabel([System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.LPWStr)]string label);
        void SetFileNameLabel([System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.LPWStr)]string label);
        void GetResult(out IItem item);
    }
    [System.Runtime.InteropServices.ComImport,System.Runtime.InteropServices.Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE"),System.Runtime.InteropServices.InterfaceType(System.Runtime.InteropServices.ComInterfaceType.InterfaceIsIUnknown)]
    interface IItem {
        void BindToHandler(IntPtr ctx,ref Guid handler,ref Guid iid,out IntPtr result);void GetParent(out IItem parent);
        void GetDisplayName(uint kind,[System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.LPWStr)]out string name);
    }
    [System.Runtime.InteropServices.DllImport("shell32.dll",CharSet=System.Runtime.InteropServices.CharSet.Unicode,PreserveSig=false)]
    static extern void SHCreateItemFromParsingName(string path,IntPtr ctx,[System.Runtime.InteropServices.In]ref Guid iid,out IItem item);

    /// The folder the user chose, or null. It opens at the nearest folder of `start` that is there.
    internal static string Ask(Window owner,string start){
        const uint Folders=0x20,RealOnly=0x40,MustExist=0x800,FullPath=0x80058000;
        var d=(IFileDialog)new Dialog();uint options;d.GetOptions(out options);d.SetOptions(options|Folders|RealOnly|MustExist);
        d.SetTitle("Where should Viola go?");d.SetOkButtonLabel("Choose");
        try{while(start!=null&&!Directory.Exists(start))start=Path.GetDirectoryName(start);
            if(start!=null){var id=new Guid("43826D1E-E718-42EE-BC55-A1E261C37BFE");IItem at;SHCreateItemFromParsingName(start,IntPtr.Zero,ref id,out at);d.SetFolder(at);}}catch{}
        if(d.Show(new System.Windows.Interop.WindowInteropHelper(owner).Handle)!=0)return null;
        IItem item;string path;d.GetResult(out item);item.GetDisplayName(FullPath,out path);return path;
    }
}
