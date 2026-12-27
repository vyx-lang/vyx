using System;
using System.IO;
using System.Reflection;
using System.Diagnostics;
using System.Linq;
using System.ComponentModel.Composition.Hosting;
using System.Threading;
using System.Threading.Tasks;
public static class Bridge {
 static void Pump(Stream input,Stream output) {
  var buf=new byte[16384];int n;
  while((n=input.Read(buf,0,buf.Length))>0){output.Write(buf,0,n);output.Flush();}
 }
 static int Main(string[] args) {
  string ide=Environment.GetEnvironmentVariable("VYX_TEST_VS_IDE"),dll=Environment.GetEnvironmentVariable("VYX_TEST_VS_DLL");
  AppDomain.CurrentDomain.AssemblyResolve+=(sender,e)=>{
   string name=new AssemblyName(e.Name).Name+".dll";
   foreach(string f in new[]{"PublicAssemblies\\Microsoft.VisualStudio.Threading.17.x","CommonExtensions\\Microsoft\\Editor","CommonExtensions\\Microsoft\\LanguageServer","PublicAssemblies","PrivateAssemblies",""}){
    string p=Path.Combine(ide,f,name);if(File.Exists(p))return Assembly.LoadFrom(p);
   }
   return null;
  };
  try{
   var assembly=Assembly.LoadFrom(dll);
   var type=assembly.GetType("Vyx.VisualStudio.VyxLanguageClient",true);
   var contract=type.GetInterface("Microsoft.VisualStudio.LanguageServer.Client.ILanguageClient",true);
   if(contract==null)throw new InvalidOperationException("Native ILanguageClient contract absent");
   using(var catalog=new AssemblyCatalog(assembly))
   using(var container=new CompositionContainer(catalog))
   using(var client=(IDisposable)container.GetExports(contract,null,null).Single().Value){
    var t=(Task)type.GetMethod("ActivateAsync").Invoke(client,new object[]{CancellationToken.None});
    t.GetAwaiter().GetResult();
    var c=t.GetType().GetProperty("Result").GetValue(t);
    var read=(Stream)c.GetType().GetProperty("Reader").GetValue(c);
    var write=(Stream)c.GetType().GetProperty("Writer").GetValue(c);
    // Run the real native SDK connection's streams, not a mocked server.
    Task.Run(()=>{try{Pump(Console.OpenStandardInput(),write);}catch(IOException){}finally{write.Close();}});
    Pump(read,Console.OpenStandardOutput());
    var process=type.GetField("process",BindingFlags.Instance|BindingFlags.NonPublic).GetValue(client);
    return (int)process.GetType().GetMethod("WaitExitCode").Invoke(process,new object[]{2000});
   }
  }catch(Exception ex){Console.Error.WriteLine(ex);return 1;}
 }
}
