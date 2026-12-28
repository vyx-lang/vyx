using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Diagnostics;
using System.Reflection;
using System.Collections.Generic;
using System.ComponentModel.Composition.Hosting;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Microsoft.VisualStudio.LanguageServer.Client;
using Microsoft.VisualStudio.Threading;
public static class SdkSwitchProbe {
 static void Check(bool value,string why){if(!value)throw new Exception(why);}
 public static int Main(string[] args){
  string ide=args[0];
  AppDomain.CurrentDomain.AssemblyResolve+=(sender,e)=>{
   string name=new AssemblyName(e.Name).Name+".dll";
   foreach(string f in new[]{"PublicAssemblies\\Microsoft.VisualStudio.Threading.17.x","CommonExtensions\\Microsoft\\Editor","CommonExtensions\\Microsoft\\LanguageServer","PublicAssemblies","PrivateAssemblies",""}){
    string p=Path.Combine(ide,f,name);if(File.Exists(p))return Assembly.LoadFrom(p);
   }return null;
  };
  try{return Run(args).GetAwaiter().GetResult();}catch(Exception e){Console.Error.WriteLine(e);return 1;}
 }
 static void Send(Stream stream,object message){
  byte[] b=Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(message)),h=Encoding.ASCII.GetBytes("Content-Length: "+b.Length+"\r\n\r\n");
  stream.Write(h,0,h.Length);stream.Write(b,0,b.Length);stream.Flush();
 }
 static Dictionary<string,object> Read(Stream stream,int id){
  for(int k=0;k<64;k++){
   var head=new StringBuilder();int b;while((b=stream.ReadByte())>=0){head.Append((char)b);if(head.Length>=4&&head.ToString(head.Length-4,4)=="\r\n\r\n")break;}
   Check(b>=0,"native SDK output closed");
   int n=int.Parse(head.ToString().Split(new[]{"\r\n"},StringSplitOptions.None).First(x=>x.StartsWith("Content-Length:",StringComparison.OrdinalIgnoreCase)).Substring(15).Trim());
   byte[] body=new byte[n];int read=0;while(read<n){int got=stream.Read(body,read,n-read);Check(got>0,"truncated reply");read+=got;}
   var msg=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(Encoding.UTF8.GetString(body));
   if(msg.ContainsKey("id")&&Convert.ToInt32(msg["id"])==id)return msg;
  }throw new Exception("No response");
 }
 static Dictionary<string,object> D(object x)=>(Dictionary<string,object>)x;
 static async Task<int> Run(string[] args){
  string dll=args[1],root=args[2],old=args[3],next=args[4],invalid=args[5];
  var asm=Assembly.LoadFrom(dll);var type=asm.GetType("Vyx.VisualStudio.VyxLanguageClient",true);var installer=asm.GetType("Vyx.VisualStudio.VyxSdkInstaller",true);
  var save=installer.GetMethod("SaveSelected",BindingFlags.Static|BindingFlags.NonPublic);var read=installer.GetMethod("ReadSelected",BindingFlags.Static|BindingFlags.NonPublic);
  var switchSdk=type.GetMethod("SaveSdkSelectionAsync",BindingFlags.Static|BindingFlags.NonPublic);
  Func<string,Task> select=p=>(Task)switchSdk.Invoke(null,new object[]{root,p});
  Func<string> saved=()=> (string)read.Invoke(null,new object[]{root});
  save.Invoke(null,new object[]{root,old});
  using(var catalog=new AssemblyCatalog(asm))
  using(var container=new CompositionContainer(catalog))
  using(var lifetime=(IDisposable)container.GetExports(typeof(ILanguageClient),null,null).Single().Value){
   var client=(ILanguageClient)lifetime;
   type.GetField("ConfigRoot",BindingFlags.Instance|BindingFlags.NonPublic).SetValue(client,root);
   Connection connection=null;object process=null;uint pid=0;int starts=0,stops=0;bool failStart=false;Dictionary<string,object> caps=null;
   var procField=type.GetField("process",BindingFlags.Instance|BindingFlags.NonPublic);
   client.StartAsync+=async(s,e)=>{
    if(failStart){failStart=false;throw new InvalidOperationException("simulated host start failure after preflight");}
    starts++;connection=await client.ActivateAsync(CancellationToken.None);process=procField.GetValue(client);
    pid=(uint)process.GetType().GetProperty("Id").GetValue(process);
    Send(connection.Writer,new {jsonrpc="2.0",id=1,method="initialize",@params=new {rootUri=new Uri(root+Path.DirectorySeparatorChar).AbsoluteUri,capabilities=new {textDocument=new {completion=new {completionItem=new {snippetSupport=true}}}}}});
    caps=D(D(Read(connection.Reader,1)["result"])["capabilities"]);
    Send(connection.Writer,new {jsonrpc="2.0",method="initialized",@params=new {}});
    await client.OnServerInitializedAsync();Console.WriteLine("START "+pid+" semantic="+caps.ContainsKey("semanticTokensProvider"));
   };
   client.StopAsync+=(s,e)=>{
    if(connection==null)return Task.CompletedTask;
    stops++;Send(connection.Writer,new {jsonrpc="2.0",id=9,method="shutdown"});Check(Read(connection.Reader,9).ContainsKey("result"),"shutdown not acknowledged");
    Send(connection.Writer,new {jsonrpc="2.0",method="exit"});
    Check((int)process.GetType().GetMethod("WaitExitCode").Invoke(process,new object[]{5000})==0,"native old SDK failed to exit cleanly");Console.WriteLine("STOP "+pid);
    connection=null;return Task.CompletedTask;
   };
   await client.OnLoadedAsync();await client.OnLoadedAsync();uint oldPid=pid;Check(starts==1&&!caps.ContainsKey("semanticTokensProvider"),"not old published SDK");
   try{await select(invalid);throw new Exception("invalid PE-backed SDK accepted");}catch(Exception e){Check(e.Message!="invalid PE-backed SDK accepted","invalid SDK accepted");}
   Check(saved()==old&&pid==oldPid&&starts==1&&stops==0,"failed preflight disturbed old SDK");Console.WriteLine("FAILED PREFLIGHT PRESERVED OLD "+oldPid);
   await select(next);uint newPid=pid;Check(newPid!=oldPid&&starts==2&&stops==1&&saved()==next&&caps.ContainsKey("semanticTokensProvider"),"SDK switch did not start new compiler/metadata");
   string uri=new Uri(Path.Combine(root,"main.vyx")).AbsoluteUri;string src="struct MyStruct { field1:i32,field2:f64 }\nfn main()->i32 {\n    let a=My\n    return 0;\n}\n";
   Send(connection.Writer,new {jsonrpc="2.0",method="textDocument/didOpen",@params=new {textDocument=new {uri,languageId="vyx",version=1,text=src}}});
   Send(connection.Writer,new {jsonrpc="2.0",method="textDocument/completion",id=2,@params=new {textDocument=new {uri},position=new {line=2,character=12}}});
   var result=Read(connection.Reader,2)["result"];var items=((System.Collections.IEnumerable)(result is Dictionary<string,object>?D(result)["items"]:result)).Cast<object>();
   var item=items.Select(D).Single(x=>(string)x["label"]=="MyStruct");
   Check(Convert.ToInt32(item["kind"])==22&&Convert.ToInt32(item["insertTextFormat"])==2,"new MyStruct typed snippet missing");
   Console.WriteLine("NEW COMPLETION "+new JavaScriptSerializer().Serialize(item));
   await select(next);Check(pid==newPid&&starts==2&&stops==1,"same selection restarted");
   failStart=true;
   try{await select(old);throw new Exception("simulated host start failure accepted");}catch(Exception e){Check(e.Message!="simulated host start failure accepted","failed start accepted");}
   Check(saved()==next&&pid!=newPid&&starts==3&&stops==2&&caps.ContainsKey("semanticTokensProvider"),"rollback did not restore previous working compiler");
   Console.WriteLine("FAILED START ROLLBACK PRESERVED NEW SELECTION "+pid);
   // Dispose closes final process; the test host issues graceful shutdown itself.
   Send(connection.Writer,new {jsonrpc="2.0",id=9,method="shutdown"});Check(Read(connection.Reader,9).ContainsKey("result"),"final shutdown");Send(connection.Writer,new {jsonrpc="2.0",method="exit"});Check((int)process.GetType().GetMethod("WaitExitCode").Invoke(process,new object[]{5000})==0,"final exit");
   Console.WriteLine("PASS native SDK event handshake old->new, preflight rejection, no duplicate start, MyStruct, rollback");
  }return 0;
 }
}
