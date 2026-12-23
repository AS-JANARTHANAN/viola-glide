// ViolaDesktop.exe --ears: turns speech into words with what Windows itself brings. No key, nothing leaves the PC.
// In: one line of JSON {free, names, verbs, after, phrases}, then pieces: a byte (0 sound, 1 he stopped speaking), two bytes of
// length, the sound (16 kHz, 16 bit, mono). Out: one line of JSON per result.
// Two listeners share the sound: one only knows Viola's commands and the names of the programs on this PC, so it gets those
// right; the other writes down free speech.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Speech.AudioFormat;
using System.Speech.Recognition;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

static class Ears{
    static readonly object gate=new object();
    static StreamWriter mouth;
    static volatile bool gone;
    static volatile int waiting; // since when the commands' listener owes an answer

    public static int Listen(){
        mouth=new StreamWriter(Console.OpenStandardOutput(),new UTF8Encoding(false)){AutoFlush=true};
        var input=Console.OpenStandardInput();
        var ask=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(FirstLine(input));
        var pipes=new List<Pipe>();var engines=new List<SpeechRecognitionEngine>();
        bool both=ask.ContainsKey("free")&&ask["free"] is bool&&(bool)ask["free"];
        foreach(bool free in both?new[]{false,true}:new[]{false})try{
            var engine=Engine();
            if(engine==null)continue;
            foreach(var g in free?new Grammar[]{new DictationGrammar()}:Command(engine,ask))engine.LoadGrammar(g);
            engine.InitialSilenceTimeout=engine.BabbleTimeout=TimeSpan.Zero;
            engine.EndSilenceTimeout=TimeSpan.FromMilliseconds(free?600:200);engine.EndSilenceTimeoutAmbiguous=TimeSpan.FromMilliseconds(free?700:300);
            string kind=free?"free":"command";
            engine.SpeechHypothesized+=(s,e)=>Say(kind,e.Result,false);
            engine.SpeechRecognitionRejected+=(s,e)=>{if(!free)waiting=0;if(e.Result!=null&&e.Result.Alternates.Count>0)Out(new{kind=kind+"?",text=e.Result.Alternates[0].Text,final=true,sure=Math.Round(e.Result.Alternates[0].Confidence,2)});};
            engine.SpeechRecognized+=(s,e)=>{if(!free)waiting=0;Say(kind,e.Result,true);};
            engine.AudioStateChanged+=(s,e)=>{if(!free&&e.AudioState==AudioState.Silence)waiting=0;};
            var pipe=new Pipe();engine.SetInputToAudioStream(pipe,new SpeechAudioFormatInfo(16000,AudioBitsPerSample.Sixteen,AudioChannel.Mono));
            engine.RecognizeAsync(RecognizeMode.Multiple);pipes.Add(pipe);engines.Add(engine);
            Out(new{kind="ready",text=kind,name=engine.RecognizerInfo.Culture.Name});
        }catch(Exception e){Out(new{kind="trouble",text=(free?"free: ":"command: ")+e.GetBaseException().Message});}
        if(pipes.Count==0){Out(new{kind="none",text=""});return 1;}
        Out(new{kind="on",text=""});
        // The engine answers half a second behind the sound. When he stops, the quiet of his room is put in once more, eight times
        // over: then it answers at once. (Not plain zeros: after those it took the room itself for speech and never answered again.)
        var head=new byte[3];var last=new byte[3200];
        while(Fill(input,head)){
            var piece=new byte[head[1]|head[2]<<8];if(!Fill(input,piece))break;
            if(head[0]==1){for(int i=0;i<8;i++)pipes[0].Add((byte[])last.Clone());if(waiting==0)waiting=Environment.TickCount|1;continue;}
            foreach(var p in pipes)p.Add(piece);
            Buffer.BlockCopy(last,piece.Length>last.Length?0:piece.Length,last,0,Math.Max(0,last.Length-piece.Length));
            int n=Math.Min(piece.Length,last.Length);Buffer.BlockCopy(piece,piece.Length-n,last,last.Length-n,n);
            if(waiting!=0&&Environment.TickCount-waiting>3000){
                if(engines[0].AudioState==AudioState.Speech){Out(new{kind="trouble",text="stuck"});Environment.Exit(3);} // Glide starts new ears
                waiting=0;
            }
        }
        foreach(var p in pipes)p.End();
        Thread.Sleep(700); // the last words
        gone=true;return 0;
    }

    static string FirstLine(Stream s){var line=new List<byte>();int b;while((b=s.ReadByte())>=0&&b!='\n')line.Add((byte)b);return Encoding.UTF8.GetString(line.ToArray());}

    static bool Fill(Stream s,byte[] to){int at=0,n;while(at<to.Length){if((n=s.Read(to,at,to.Length-at))<=0)return false;at+=n;}return true;}

    static void Say(string kind,RecognitionResult r,bool final){Out(new{kind=kind,text=r.Text,final=final,sure=Math.Round(r.Confidence,2)});}

    static void Out(object o){if(gone)return;lock(gate)try{mouth.WriteLine(new JavaScriptSerializer().Serialize(o));}catch(IOException){Environment.Exit(0);}}

    static SpeechRecognitionEngine Engine(){
        var all=SpeechRecognitionEngine.InstalledRecognizers();
        var mine=all.FirstOrDefault(r=>r.Culture.Equals(CultureInfo.CurrentUICulture))??all.FirstOrDefault(r=>r.Culture.Name=="en-US")??all.FirstOrDefault(r=>r.Culture.TwoLetterISOLanguageName=="en");
        return mine==null?null:new SpeechRecognitionEngine(mine);
    }

    static string[] Words(Dictionary<string,object> ask,string key){
        object v;return ask.TryGetValue(key,out v)&&v is System.Collections.IEnumerable?((System.Collections.IEnumerable)v).Cast<object>().Select(x=>x+"").Where(x=>x.Trim().Length>0).Distinct().ToArray():new string[0];
    }

    static IEnumerable<Grammar> Command(SpeechRecognitionEngine engine,Dictionary<string,object> ask){
        var culture=engine.RecognizerInfo.Culture;
        string[] names=Words(ask,"names"),verbs=Words(ask,"verbs"),after=Words(ask,"after"),phrases=Words(ask,"phrases");
        if(names.Length>0&&verbs.Length>0){
            var b=new GrammarBuilder{Culture=culture};b.Append(new Choices(verbs));b.Append(new Choices(names));yield return new Grammar(b){Name="open",Weight=0.6f};
            var more=new GrammarBuilder{Culture=culture};more.Append(new Choices(verbs));more.Append(new Choices(names));more.Append(new Choices("and","and then","then"));more.AppendWildcard();
            yield return new Grammar(more){Name="more",Weight=0.5f};
            // Without this one, "close everything except Chrome" was heard as "close Chrome".
            var keep=new GrammarBuilder{Culture=culture};keep.Append(new Choices("close everything except","close all apps except","close everything but"));keep.Append(new Choices(names));
            var also=new GrammarBuilder{Culture=culture};also.Append("and");also.Append(new Choices(names));keep.Append(also,0,2);
            yield return new Grammar(keep){Name="keep",Weight=0.6f};
        }
        if(names.Length>0&&after.Length>0){var b=new GrammarBuilder{Culture=culture};b.Append(new Choices(names));b.Append(new Choices(after));yield return new Grammar(b){Name="after",Weight=0.4f};}
        if(phrases.Length>0){var b=new GrammarBuilder{Culture=culture};b.Append(new Choices(phrases));yield return new Grammar(b){Name="phrase"};}
    }

    // Sound that is still coming in, as the stream the engine reads: it waits for more instead of ending.
    sealed class Pipe:Stream{
        readonly Queue<byte[]> parts=new Queue<byte[]>();byte[] now=new byte[0];int at;bool ended;
        public void Add(byte[] b){lock(parts){parts.Enqueue(b);Monitor.Pulse(parts);}}
        public void End(){lock(parts){ended=true;Monitor.PulseAll(parts);}}
        public override int Read(byte[] to,int offset,int count){
            int got=0;
            while(got<count){
                if(at>=now.Length){lock(parts){while(parts.Count==0){if(ended)return got;Monitor.Wait(parts);}now=parts.Dequeue();at=0;}}
                int n=Math.Min(count-got,now.Length-at);Array.Copy(now,at,to,offset+got,n);at+=n;got+=n;
            }
            return got;
        }
        public override bool CanRead{get{return true;}}
        public override bool CanSeek{get{return false;}}
        public override bool CanWrite{get{return false;}}
        public override long Length{get{return -1;}}
        public override long Position{get{return 0;}set{}}
        public override long Seek(long o,SeekOrigin s){return 0;}
        public override void SetLength(long v){}
        public override void Write(byte[] b,int o,int c){}
        public override void Flush(){}
    }
}
