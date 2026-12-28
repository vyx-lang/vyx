using System;
using System.Collections.Generic;
using System.ComponentModel.Composition;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using Microsoft.VisualStudio.LanguageServer.Client;
using Microsoft.VisualStudio.Threading;
using Microsoft.VisualStudio.Utilities;
namespace Vyx.VisualStudio {
 internal static class LanguageContent {
  [Export] [Name("vyx")] [BaseDefinition(CodeRemoteContentDefinition.CodeRemoteContentTypeName)]
  internal static ContentTypeDefinition Definition=null;
  [Export] [FileExtension(".vyx")] [ContentType("vyx")]
  internal static FileExtensionToContentTypeDefinition Source=null;
  [Export] [FileExtension(".vyi")] [ContentType("vyx")]
  internal static FileExtensionToContentTypeDefinition Interface=null;
  // Use the SDK's filename-specific association. Never associate .toml with Vyx.
  // The manifest has its own content type, so the Vyx source grammar is not used.
  [Export] [Name("vyx.manifest")] [BaseDefinition(CodeRemoteContentDefinition.CodeRemoteContentTypeName)]
  internal static ContentTypeDefinition ManifestDefinition=null;
  [Export] [FileName("Vyx.toml")] [ContentType("vyx.manifest")]
  internal static FileExtensionToContentTypeDefinition Manifest=null;
 }
 [Export(typeof(ILanguageClient))] [ContentType("vyx")] [ContentType("vyx.manifest")] [PartCreationPolicy(CreationPolicy.Shared)]
 public sealed class VyxLanguageClient : ILanguageClient, IDisposable {
  NativeServerProcess process;
  readonly object gate=new object();
  readonly SemaphoreSlim transitions=new SemaphoreSlim(1,1);
  static readonly object currentGate=new object();
  static VyxLanguageClient current;
  string activeCompiler,pendingCompiler;
  TaskCompletionSource<bool> initialization;
  bool disposed,loaded;
  // Default host root; tests use an isolated root, never the user's SDK settings.
  internal string ConfigRoot=VyxSdkInstaller.ConfigRoot;
  public string Name=>"Vyx Language Server";
  public IEnumerable<string> ConfigurationSections=>new[]{"vyx"};
  public object InitializationOptions=>null;
  public IEnumerable<string> FilesToWatch=>new[]{"**/*.vyx","**/*.vyi","**/Vyx.toml"};
  public event AsyncEventHandler<EventArgs> StartAsync;
  public event AsyncEventHandler<EventArgs> StopAsync;

  static ProcessStartInfo ServerInfo(string compiler) {
   var info=new ProcessStartInfo{FileName=compiler,Arguments="lsp",UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true};
   CompilerLocator.ConfigureProtocolServer(info);return info;
  }
  public async Task<Connection> ActivateAsync(CancellationToken token) {
   token.ThrowIfCancellationRequested();
   string selected;
   lock(gate){if(disposed)throw new ObjectDisposedException(Name);selected=pendingCompiler;}
   string compiler=selected;
   if(compiler==null){
    try { compiler=CompilerLocator.Find(ConfigRoot); }
    catch(FileNotFoundException) { compiler=await VyxSdkPrompt.SelectIfMissingAsync(token); }
    CompilerLocator.ExportProcessSelection(compiler);
   }
   var info=ServerInfo(compiler);
   lock(gate) {
    if(disposed)throw new ObjectDisposedException(Name);
    DisposeProcess();
    var next=NativeServerProcess.Start(info);
    try {
     token.ThrowIfCancellationRequested();process=next;activeCompiler=compiler;
     return new Connection(next.Reader,next.Writer);
    } catch {next.Dispose();throw;}
   }
  }
  static TaskCompletionSource<bool> NewInitialization()=>new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
  public async Task OnLoadedAsync() {
   await transitions.WaitAsync();
   try {
    lock(gate){if(disposed||loaded)return;loaded=true;initialization=NewInitialization();}
    lock(currentGate){current=this;}
    await StartAsync.InvokeAsync(this,EventArgs.Empty);
   } finally {transitions.Release();}
  }
  public Task OnServerInitializedAsync(){lock(gate)initialization?.TrySetResult(true);return Task.CompletedTask;}
  public bool ShowNotificationOnInitializeFailed=>true;
  void FailInitialization(Exception e) {
   lock(gate) {
    DisposeProcess();
    initialization?.TrySetException(e??new InvalidOperationException("Visual Studio could not initialize the Vyx server."));
   }
  }
  public Task<InitializationFailureContext> OnServerInitializeFailedAsync(ILanguageClientInitializationInfo info){
   FailInitialization(info?.InitializationException);
   return Task.FromResult(new InitializationFailureContext{FailureMessage="Vyx language server could not initialize. Verify Tools > Options > Vyx > SDK, SDK version and Visual Studio LSP trace."});
  }
  public Task OnServerInitializeFailedAsync(Exception e){Trace.TraceError("Vyx language server failed: "+e.Message);FailInitialization(e);return Task.CompletedTask;}

  // Only the native options Apply/OK path calls this; the initial missing-SDK
  // popup persists directly while ActivateAsync is in flight.
  internal static async Task SaveSdkSelectionAsync(string root,string path) {
   string selected=VyxSdkInstaller.ValidateSelected(path);
   VyxLanguageClient host;lock(currentGate)host=current;
   if(host!=null&&string.Equals(root,host.ConfigRoot,StringComparison.OrdinalIgnoreCase)){
    await host.SwitchSdkAsync(selected);return;
   }
   PersistSelection(root,selected);
  }
  internal static void PersistSelection(string root,string selected) {
   VyxSdkInstaller.SaveSelected(root,selected);
   CompilerLocator.ExportProcessSelection(selected);
  }
  async Task SwitchSdkAsync(string selected) {
   await transitions.WaitAsync();
   try {
    string old;Task initial;
    lock(gate){if(disposed)throw new ObjectDisposedException(Name);old=activeCompiler;initial=initialization?.Task;}
    if(initial!=null&&!initial.IsCompleted&&old!=null)await AwaitInitialization(initial);
    lock(gate)old=activeCompiler;
    string next=string.IsNullOrEmpty(selected)?CompilerLocator.Find(ConfigRoot,true):selected;
    if(string.Equals(old,next,StringComparison.OrdinalIgnoreCase)){PersistSelection(ConfigRoot,selected);return;}
    // Validate the actual LSP endpoint before disturbing the known working one.
    await ProbeAsync(next);
    if(StartAsync==null||StopAsync==null)throw new InvalidOperationException("Visual Studio has not attached its language server lifecycle yet; try Apply again after loading a Vyx document.");
    // Only after the host acknowledges shutdown do we close the old native pipes.
    if(old!=null)await StopAsync.InvokeAsync(this,EventArgs.Empty);
    lock(gate)DisposeProcess();
    try {
     await StartSelectedAsync(next);
     PersistSelection(ConfigRoot,selected);
    } catch(Exception ex) {
     // Settings are still the old selection until the new server has initialized.
     try {
      await StopAsync.InvokeAsync(this,EventArgs.Empty);
      lock(gate)DisposeProcess();
      if(old!=null)await StartSelectedAsync(old);
     } catch(Exception rollback) {
      Trace.TraceError("Vyx SDK rollback failed: "+rollback);
      throw new InvalidOperationException("New SDK failed and the previous language server could not be restarted. Previous SDK selection is unchanged; reopen the Vyx document or restart Visual Studio.",new AggregateException(ex,rollback));
     }
     throw new InvalidOperationException(old==null?"New SDK failed to initialize. Previous SDK selection is unchanged.":"New SDK failed to initialize. Previous SDK selection is unchanged and the previous language server was restored.",ex);
    }
   } finally {transitions.Release();}
  }
  async Task StartSelectedAsync(string compiler) {
   Task ready;
   lock(gate){
    if(disposed)throw new ObjectDisposedException(Name);
    pendingCompiler=compiler;initialization=NewInitialization();ready=initialization.Task;
   }
   try {
    await StartAsync.InvokeAsync(this,EventArgs.Empty);
    await AwaitInitialization(ready);
    lock(gate)if(process==null||!string.Equals(activeCompiler,compiler,StringComparison.OrdinalIgnoreCase))throw new InvalidOperationException("Visual Studio did not start the selected Vyx compiler.");
   } finally {lock(gate)pendingCompiler=null;}
  }
  static async Task AwaitInitialization(Task task) {
   if(await Task.WhenAny(task,Task.Delay(15000))!=task)throw new TimeoutException("Visual Studio did not initialize the selected Vyx SDK in time.");
   await task;
  }

  // True native initialize/shutdown preflight, not just a PE/file check.
  internal static async Task ProbeAsync(string compiler) {
   var child=NativeServerProcess.Start(ServerInfo(compiler));
   try {
    var probe=Task.Run(()=>{
     Send(child.Writer,"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{\"rootUri\":null,\"processId\":null,\"capabilities\":{}}}");
     var init=ReadReply(child.Reader,1);
     object obj;if(!init.TryGetValue("result",out obj)||!(obj is Dictionary<string,object> result)||!result.TryGetValue("capabilities",out obj)||!(obj is Dictionary<string,object> caps)||!caps.ContainsKey("completionProvider"))throw new InvalidDataException("Selected executable did not initialize a Vyx LSP endpoint.");
     Send(child.Writer,"{\"jsonrpc\":\"2.0\",\"method\":\"initialized\",\"params\":{}}");
     Send(child.Writer,"{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"shutdown\"}");
     var stopped=ReadReply(child.Reader,2);if(stopped.ContainsKey("error")||!stopped.ContainsKey("result"))throw new InvalidDataException("Selected SDK did not shut down cleanly.");
     Send(child.Writer,"{\"jsonrpc\":\"2.0\",\"method\":\"exit\"}");
     if(child.WaitExitCode(3000)!=0)throw new InvalidDataException("Selected SDK did not exit cleanly.");
    });
    if(await Task.WhenAny(probe,Task.Delay(15000))!=probe){_ = probe.ContinueWith(t=>{var ignored=t.Exception;},TaskContinuationOptions.OnlyOnFaulted);throw new TimeoutException("Selected Vyx SDK did not answer its language server preflight.");}
    await probe;
   } finally {child.Dispose();}
  }
  static void Send(Stream stream,string json) {
   byte[] body=Encoding.UTF8.GetBytes(json),head=Encoding.ASCII.GetBytes("Content-Length: "+body.Length+"\r\n\r\n");
   stream.Write(head,0,head.Length);stream.Write(body,0,body.Length);stream.Flush();
  }
  static Dictionary<string,object> ReadReply(Stream stream,int id) {
   for(int messages=0;messages<64;messages++){
    int length=-1;var header=new StringBuilder();
    for(int n=0;n<8192;n++){
     int b=stream.ReadByte();if(b<0)throw new EndOfStreamException("Selected SDK closed its language server connection.");
     header.Append((char)b);if(header.Length>=4&&header.ToString(header.Length-4,4)=="\r\n\r\n")break;
    }
    foreach(var line in header.ToString().Split(new[]{"\r\n"},StringSplitOptions.None)){
     if(line.StartsWith("Content-Length:",StringComparison.OrdinalIgnoreCase))int.TryParse(line.Substring(15).Trim(),out length);
    }
    if(length<=0||length>2*1024*1024)throw new InvalidDataException("Invalid LSP preflight response length.");
    var body=new byte[length];int read=0;while(read<length){int n=stream.Read(body,read,length-read);if(n==0)throw new EndOfStreamException();read+=n;}
    var message=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(Encoding.UTF8.GetString(body));
    if(message.TryGetValue("id",out object reply)&&reply is int value&&value==id)return message;
   }
   throw new InvalidDataException("Expected LSP preflight response was not received.");
  }
  void DisposeProcess(){
   if(process!=null){try{process.Dispose();}finally{process=null;activeCompiler=null;}}
  }
  public void Dispose(){
   lock(currentGate)if(ReferenceEquals(current,this))current=null;
   lock(gate){disposed=true;DisposeProcess();initialization?.TrySetCanceled();}
  }
 }
}
