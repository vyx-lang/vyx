using System;
using System.Collections.Generic;
using System.ComponentModel.Composition;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;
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
 }
 [Export(typeof(ILanguageClient))] [ContentType("vyx")] [PartCreationPolicy(CreationPolicy.Shared)]
 public sealed class VyxLanguageClient : ILanguageClient, IDisposable {
  NativeServerProcess process;
  readonly object gate=new object();
  public string Name=>"Vyx Language Server";
  public IEnumerable<string> ConfigurationSections=>new[]{"vyx"};
  public object InitializationOptions=>null;
  public IEnumerable<string> FilesToWatch=>new[]{"**/*.vyx","**/*.vyi","**/Vyx.toml"};
  public event AsyncEventHandler<EventArgs> StartAsync;
  // The VS host sends shutdown; this required event is only for client-initiated stop.
#pragma warning disable 67
  public event AsyncEventHandler<EventArgs> StopAsync;
#pragma warning restore 67
  public async Task<Connection> ActivateAsync(CancellationToken token) {
   token.ThrowIfCancellationRequested();
   string compiler;
   try { compiler=CompilerLocator.Find(); } catch(System.IO.FileNotFoundException) { compiler=await VyxSdkPrompt.SelectIfMissingAsync(token); }
   CompilerLocator.ExportProcessSelection(compiler);
   var info=new ProcessStartInfo{FileName=compiler,Arguments="lsp",UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true};
   CompilerLocator.ConfigureProtocolServer(info);
   lock(gate) {
    DisposeProcess();
    var next=NativeServerProcess.Start(info);
    try {
     token.ThrowIfCancellationRequested();process=next;
     return new Connection(next.Reader,next.Writer);
    } catch {next.Dispose();throw;}
   }
  }
  public Task OnLoadedAsync()=>StartAsync.InvokeAsync(this,EventArgs.Empty);
  public Task OnServerInitializedAsync()=>Task.CompletedTask;
  public bool ShowNotificationOnInitializeFailed=>true;
  public Task<InitializationFailureContext> OnServerInitializeFailedAsync(ILanguageClientInitializationInfo info){Dispose(); return Task.FromResult(new InitializationFailureContext{FailureMessage="Vyx language server could not initialize. Verify Tools > Options > Vyx > SDK, SDK version and Visual Studio LSP trace."});}
  public Task OnServerInitializeFailedAsync(Exception e){Trace.TraceError("Vyx language server failed: "+e.Message);Dispose();return Task.CompletedTask;}
  void DisposeProcess(){
   if(process==null)return;
   try{process.Dispose();}finally{process=null;}
  }
  public void Dispose(){lock(gate)DisposeProcess();}
 }
}
