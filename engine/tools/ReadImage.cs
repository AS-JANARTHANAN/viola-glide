using System;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using System.Runtime.InteropServices.WindowsRuntime;
using Windows.Graphics.Imaging;
using Windows.Media.FaceAnalysis;
using Windows.Media.Ocr;
using Windows.Storage.Streams;

// Isolated, offline OCR. No screen capture, network use or filesystem writes.
internal class ReadImage {
    static async Task<int> Read(){
        OcrEngine engine=OcrEngine.TryCreateFromUserProfileLanguages();
        if(engine==null)return 2;
        using(var stream=new InMemoryRandomAccessStream()){
            using(var input=Console.OpenStandardInput())
            using(var writer=new DataWriter(stream)){
                var bytes=new byte[65536];
                int size=0,n;
                while((n=input.Read(bytes,0,bytes.Length))>0){
                    size+=n;
                    if(size>67108864)return 3;
                    if(n==bytes.Length)writer.WriteBytes(bytes);
                    else {var piece=new byte[n];Array.Copy(bytes,piece,n);writer.WriteBytes(piece);}
                }
                await writer.StoreAsync();
                writer.DetachStream();
            }
            stream.Seek(0);
            var decoder=await BitmapDecoder.CreateAsync(stream);
            if((long)decoder.PixelWidth*decoder.PixelHeight>32000000)return 4;
            using(var bitmap=await decoder.GetSoftwareBitmapAsync(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Premultiplied)){
                var result=await engine.RecognizeAsync(bitmap);
                Console.OutputEncoding=new UTF8Encoding(false);
                foreach(var line in result.Lines)Console.WriteLine(line.Text);
            }
        }
        return 0;
    }
    // --serve: many pictures from one program that stays open. In: "width height\n" and the BGRA bytes.
    // Out, per picture: one line per word, "line<TAB>left<TAB>top<TAB>width<TAB>height<TAB>text", then an empty line.
    // "width height faces\n" asks where faces are instead (places only, nobody is recognised): the same lines, with "face" as text.
    static async Task<int> Serve(){
        OcrEngine engine=OcrEngine.TryCreateFromUserProfileLanguages();
        if(engine==null)return 2;
        FaceDetector faces=null;
        Console.OutputEncoding=new UTF8Encoding(false);
        using(var input=new BufferedStream(Console.OpenStandardInput(),1<<20))
        using(var output=new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false),1<<16)){
            output.NewLine="\n";
            while(true){
                var head=new StringBuilder();int c;
                while((c=input.ReadByte())!='\n'){if(c<0)return 0;head.Append((char)c);if(head.Length>40)return 3;}
                var size=head.ToString().Split(' ');
                int w=int.Parse(size[0]),h=int.Parse(size[1]);
                if(w<1||h<1||(long)w*h>32000000)return 4;
                var pixels=new byte[w*h*4];
                for(int at=0,n;at<pixels.Length;at+=n)if((n=input.Read(pixels,at,pixels.Length-at))<=0)return 0;
                using(var bitmap=SoftwareBitmap.CreateCopyFromBuffer(pixels.AsBuffer(),BitmapPixelFormat.Bgra8,w,h,BitmapAlphaMode.Premultiplied)){
                    int number=0;
                    if(size.Length>2&&size[2]=="faces"){
                        if(faces==null&&FaceDetector.IsSupported)faces=await FaceDetector.CreateAsync();
                        if(faces!=null)using(var grey=SoftwareBitmap.Convert(bitmap,BitmapPixelFormat.Gray8))
                            foreach(var face in await faces.DetectFacesAsync(grey)){
                                var b=face.FaceBox;
                                output.WriteLine((number++)+"\t"+b.X+"\t"+b.Y+"\t"+b.Width+"\t"+b.Height+"\tface");
                            }
                        output.WriteLine();output.Flush();
                        continue;
                    }
                    var result=await engine.RecognizeAsync(bitmap);
                    foreach(var line in result.Lines){
                        foreach(var word in line.Words){
                            var r=word.BoundingRect;
                            output.WriteLine(number+"\t"+(int)r.X+"\t"+(int)r.Y+"\t"+(int)r.Width+"\t"+(int)r.Height+"\t"+word.Text.Replace('\t',' '));
                        }
                        number++;
                    }
                }
                output.WriteLine();output.Flush();
            }
        }
    }
    [MTAThread] static int Main(string[] args){
        if(args.Length==1&&args[0]=="--serve")try{return Serve().GetAwaiter().GetResult();}
        catch(Exception ex){Console.Error.WriteLine(ex.GetType().Name);return 5;}
        try{return Read().GetAwaiter().GetResult();}
        catch(Exception ex){Console.Error.WriteLine(ex.GetType().Name);return 5;}
    }
}
