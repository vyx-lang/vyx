using System;
using System.ComponentModel;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.VisualStudio.Shell;
using Microsoft.VisualStudio.Shell.Interop;

namespace Vyx.VisualStudio {
 [PackageRegistration(UseManagedResourcesOnly=true,AllowsBackgroundLoading=true)]
 [ProvideOptionPage(typeof(VyxSdkOptionsPage),"Vyx","SDK",0,0,true)]
 [Guid("7D0CF6AA-B44E-46A7-B6A8-E69902382901")]
 public sealed class VyxSdkPackage : AsyncPackage {}
 [Guid("9F5ABF20-DEC8-461D-96CC-D131FE61EFFA")]
 public sealed class VyxSdkOptionsPage : DialogPage {
  SdkControl control; bool loaded;
  protected override IWin32Window Window=>control??(control=new SdkControl());
  protected override void OnActivate(CancelEventArgs e){base.OnActivate(e);if(!loaded){((SdkControl)Window).LoadCurrent();loaded=true;}}
  protected override void OnApply(PageApplyEventArgs e){
   try{if(control!=null)control.Save();}
   catch(Exception ex){MessageBox.Show(control,ex.Message,"Vyx SDK",MessageBoxButtons.OK,MessageBoxIcon.Warning);e.ApplyBehavior=ApplyKind.Cancel;return;}
   base.OnApply(e);
  }
  protected override void OnClosed(EventArgs e){control?.Cancel();loaded=false;base.OnClosed(e);}
 }
 internal sealed class SdkControl : UserControl {
  internal readonly TextBox Compiler=new TextBox{Anchor=AnchorStyles.Left|AnchorStyles.Right,Margin=new Padding(3,3,3,3)};
  internal readonly Button Browse=new Button{Text="Browse…",AutoSize=true,Anchor=AnchorStyles.Left};
  readonly Button latest=new Button{Text="Download Latest…",AutoSize=true},versions=new Button{Text="Choose Version…",AutoSize=true},cancel=new Button{Text="Cancel Download",AutoSize=true,Enabled=false};
  readonly Label status=new Label{AutoSize=true,MaximumSize=new Size(585,0),Anchor=AnchorStyles.Left};
  readonly ProgressBar progress=new ProgressBar{Height=16,Anchor=AnchorStyles.Left|AnchorStyles.Right,Style=ProgressBarStyle.Marquee,Visible=false};
  CancellationTokenSource active;
  internal bool Busy=>active!=null;
  internal event EventHandler BusyChanged;
  internal SdkControl(){
   AutoScaleMode=AutoScaleMode.Font;AutoSize=true;AutoSizeMode=AutoSizeMode.GrowAndShrink;MinimumSize=new Size(460,145);
   var grid=new TableLayoutPanel{Dock=DockStyle.Top,AutoSize=true,AutoSizeMode=AutoSizeMode.GrowAndShrink,ColumnCount=3,RowCount=5,Padding=new Padding(12)};
   grid.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));grid.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
   for(int i=0;i<5;i++)grid.RowStyles.Add(new RowStyle(SizeType.AutoSize));
   grid.Controls.Add(new Label{Text="Vyx Compiler:",AutoSize=true,Anchor=AnchorStyles.Left},0,0);grid.Controls.Add(Compiler,1,0);grid.Controls.Add(Browse,2,0);
   var desc=new Label{Text="Select an existing vyxc.exe, or download the official Vyx SDK for this computer. No system PATH changes.",AutoSize=true,MaximumSize=new Size(585,0),Margin=new Padding(3,8,3,5)};
   grid.Controls.Add(desc,0,1);grid.SetColumnSpan(desc,3);
   var row=new FlowLayoutPanel{AutoSize=true,WrapContents=true,FlowDirection=FlowDirection.LeftToRight,Dock=DockStyle.Fill,Margin=new Padding(0,0,0,0)};
   row.Controls.Add(latest);row.Controls.Add(versions);row.Controls.Add(cancel);grid.Controls.Add(row,0,2);grid.SetColumnSpan(row,3);
   grid.Controls.Add(progress,0,3);grid.SetColumnSpan(progress,3);
   grid.Controls.Add(status,0,4);grid.SetColumnSpan(status,3);Controls.Add(grid);
   Browse.Click+=(s,e)=>BrowseCompiler();
   latest.Click+=async(s,e)=>await DownloadSdkAsync(true);
   versions.Click+=async(s,e)=>await DownloadSdkAsync(false);
   cancel.Click+=(s,e)=>Cancel();
  }
  internal void LoadCurrent(){
   if(Busy)return;
   try{Compiler.Text=CompilerLocator.Find();status.Text="Local compiler found.";}
   catch{Compiler.Text="";status.Text="No local compiler. Browse, select an official release, or cancel.";}
  }
  internal void BrowseCompiler(){
   using(var chooser=new OpenFileDialog{Title="Select Vyx compiler",Filter="Vyx compiler (vyxc.exe)|vyxc.exe|Windows executables (*.exe)|*.exe",CheckFileExists=true,CheckPathExists=true,Multiselect=false,RestoreDirectory=true}){
    if(File.Exists(Compiler.Text))chooser.InitialDirectory=Path.GetDirectoryName(Compiler.Text);
    if(chooser.ShowDialog(this)!=DialogResult.OK)return;
    try{Compiler.Text=CompilerLocator.RequirePath(chooser.FileName,"Compiler");status.Text="Selected local compiler.";}
    catch(Exception ex){status.Text=ex.Message;}
   }
  }
  internal void Cancel(){active?.Cancel();}
  internal void Save(bool restart=true){
   if(Busy)throw new InvalidOperationException("Wait for or cancel the SDK download.");
   string selected=Compiler.Text.Trim();
   if(restart)ThreadHelper.JoinableTaskFactory.Run(()=>VyxLanguageClient.SaveSdkSelectionAsync(VyxSdkInstaller.ConfigRoot,selected));
   else VyxLanguageClient.PersistSelection(VyxSdkInstaller.ConfigRoot,selected);
  }
  async Task DownloadSdkAsync(bool useLatest){
   if(Busy)return;
   // Network access occurs only inside explicit user-clicked buttons.
   active=new CancellationTokenSource();var token=active.Token;
   Browse.Enabled=latest.Enabled=versions.Enabled=Compiler.Enabled=false;cancel.Enabled=true;progress.Visible=true;
   IProgress<string> report=new Progress<string>(s=>{if(!IsDisposed)status.Text=s;});
   try{
    report.Report("Reading official GitHub releases…");
    var list=await VyxSdkInstaller.FetchAsync(useLatest,token);
    token.ThrowIfCancellationRequested();
    SdkRelease selection=useLatest?list[0]:ChooseRelease(list);
    if(selection==null)return;
    if(MessageBox.Show(this,"Download "+selection.Title+"?\n"+selection.Archive.Name+"\n"+(selection.Archive.Size/1024/1024)+" MiB from github.com/vyx-lang/vyx. The published SHA-256 will be verified.","Vyx SDK download",MessageBoxButtons.OKCancel,MessageBoxIcon.Question)!=DialogResult.OK)return;
    using(var download=await VyxSdkInstaller.DownloadAsync(selection,VyxSdkInstaller.SdkRoot,report,token)){
     token.ThrowIfCancellationRequested();
     if(MessageBox.Show(this,"SHA-256 verified:\n"+download.Digest+"\n\nInstall into "+VyxSdkInstaller.SdkRoot+"? Existing SDKs and system PATH will not be changed. No downloaded code will be executed.","Install verified Vyx SDK",MessageBoxButtons.OKCancel,MessageBoxIcon.Question)!=DialogResult.OK)return;
     string installed=await Task.Run(()=>VyxSdkInstaller.InstallVerified(download,token,report),token);
     if(MessageBox.Show(this,"SDK installed in:\n"+Path.GetDirectoryName(Path.GetDirectoryName(installed))+"\n\nSelect this compiler now?","Vyx SDK",MessageBoxButtons.YesNo,MessageBoxIcon.Question)==DialogResult.Yes){Compiler.Text=installed;status.Text="Verified SDK installed. Apply/OK to select it for this IDE and Vyx projects.";}
     else status.Text="Verified SDK installed; current compiler selection is unchanged.";
    }
   }catch(OperationCanceledException){if(!IsDisposed)status.Text="SDK download cancelled.";}
   catch(Exception ex){if(!IsDisposed)status.Text="SDK setup failed: "+ex.Message;}
   finally{
    active.Dispose();active=null;
    if(!IsDisposed){Browse.Enabled=latest.Enabled=versions.Enabled=Compiler.Enabled=true;cancel.Enabled=false;progress.Visible=false;BusyChanged?.Invoke(this,EventArgs.Empty);}
   }
  }
  SdkRelease ChooseRelease(SdkRelease[] releases){
   using(var dialog=new Form{Text="Select an official Vyx release",StartPosition=FormStartPosition.CenterParent,Size=new Size(560,290),MinimizeBox=false,MaximizeBox=false,ShowInTaskbar=false,FormBorderStyle=FormBorderStyle.FixedDialog}){
    var choices=new ListBox{Dock=DockStyle.Fill};choices.Items.AddRange(releases.Cast<object>().ToArray());choices.SelectedIndex=0;
    var buttons=new FlowLayoutPanel{Dock=DockStyle.Bottom,FlowDirection=FlowDirection.RightToLeft,AutoSize=true};
    var ok=new Button{Text="Select",DialogResult=DialogResult.OK,AutoSize=true};var no=new Button{Text="Cancel",DialogResult=DialogResult.Cancel,AutoSize=true};
    buttons.Controls.Add(no);buttons.Controls.Add(ok);dialog.Controls.Add(choices);dialog.Controls.Add(buttons);dialog.AcceptButton=ok;dialog.CancelButton=no;
    return dialog.ShowDialog(this)==DialogResult.OK?choices.SelectedItem as SdkRelease:null;
   }
  }
  protected override void Dispose(bool disposing){if(disposing)Cancel();base.Dispose(disposing);}
 }
 internal static class VyxSdkPrompt {
  sealed class WindowOwner : IWin32Window {public IntPtr Handle {get;} public WindowOwner(IntPtr handle){Handle=handle;}}
  // The caller has already tried all local sources. No automatic network operation.
  internal static async Task<string> SelectIfMissingAsync(CancellationToken token){
   await ThreadHelper.JoinableTaskFactory.SwitchToMainThreadAsync(token);
   if(ServiceProvider.GlobalProvider.GetService(typeof(SVsShell))==null)throw new FileNotFoundException("Vyx SDK missing. Open Tools > Options > Vyx > SDK to select a compiler.");
   using(var dialog=new Form{Text="Vyx SDK not found",StartPosition=FormStartPosition.CenterParent,Size=new Size(720,240),MinimumSize=new Size(620,220),ShowInTaskbar=false,MinimizeBox=false,MaximizeBox=false})
   using(var content=new SdkControl{Dock=DockStyle.Fill}){
    content.LoadCurrent();
    var row=new FlowLayoutPanel{Dock=DockStyle.Bottom,FlowDirection=FlowDirection.RightToLeft,AutoSize=true,Padding=new Padding(6)};
    var ok=new Button{Text="Use Compiler",AutoSize=true};var cancel=new Button{Text="Cancel",DialogResult=DialogResult.Cancel,AutoSize=true};
    ok.Click+=(s,e)=>{try{
     if(string.IsNullOrWhiteSpace(content.Compiler.Text))throw new FileNotFoundException("Browse for vyxc.exe or select an official SDK first.");
     content.Save(false);dialog.DialogResult=DialogResult.OK;dialog.Close();
    }catch(Exception ex){MessageBox.Show(dialog,ex.Message,"Vyx SDK",MessageBoxButtons.OK,MessageBoxIcon.Warning);}};
    row.Controls.Add(cancel);row.Controls.Add(ok);dialog.Controls.Add(content);dialog.Controls.Add(row);dialog.CancelButton=cancel;
    dialog.FormClosing+=(s,e)=>{if(content.Busy){content.Cancel();e.Cancel=true;}};
    content.BusyChanged+=(s,e)=>{if(token.IsCancellationRequested)dialog.Close();};
    using(token.Register(()=>{try{if(dialog.IsHandleCreated)dialog.BeginInvoke(new Action(()=>{content.Cancel();dialog.Close();}));}catch(InvalidOperationException){}})){
     var shell=ServiceProvider.GlobalProvider.GetService(typeof(SVsUIShell)) as IVsUIShell;
     IntPtr owner=IntPtr.Zero;if(shell!=null)shell.GetDialogOwnerHwnd(out owner);
     var result=owner==IntPtr.Zero?dialog.ShowDialog():dialog.ShowDialog(new WindowOwner(owner));
     if(result!=DialogResult.OK)throw new OperationCanceledException("Compiler selection cancelled.");
    }
    return CompilerLocator.Find();
   }
  }
 }
}
