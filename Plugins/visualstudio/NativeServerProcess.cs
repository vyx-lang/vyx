using System;
using System.Collections;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;

namespace Vyx.VisualStudio {
 // A .NET Framework Process creates a text StreamWriter for stdin. With a
 // UTF-8 console that may inject a BOM before Content-Length. Create exact
 // binary pipes and inherit only their child endpoints.
 internal sealed class NativeServerProcess : IDisposable {
  const uint INHERIT=1, USE_STD_HANDLES=0x100, EXTENDED=0x80000, UNICODE_ENV=0x400, NO_WINDOW=0x08000000;
  [StructLayout(LayoutKind.Sequential)] struct Security {public int Length;public IntPtr Descriptor;public int Inherit;}
  [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct Startup {
   public int Cb;public IntPtr Reserved,Desktop,Title;public int X,Y,XSize,YSize,XChars,YChars,Fill,Flags;
   public short Show,Reserved2Size;public IntPtr Reserved2,Input,Output,Error;
  }
  [StructLayout(LayoutKind.Sequential)] struct StartupEx {public Startup Startup;public IntPtr Attributes;}
  [StructLayout(LayoutKind.Sequential)] struct ProcessInfo {public IntPtr Process,Thread;public uint PID,TID;}
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool CreatePipe(out SafeFileHandle read,out SafeFileHandle write,ref Security attributes,uint size);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool SetHandleInformation(SafeFileHandle handle,uint mask,uint flags);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool InitializeProcThreadAttributeList(IntPtr list,int count,int flags,ref IntPtr bytes);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool UpdateProcThreadAttribute(IntPtr list,uint flags,IntPtr attribute,IntPtr value,IntPtr bytes,IntPtr previous,IntPtr returned);
  [DllImport("kernel32.dll")] static extern void DeleteProcThreadAttributeList(IntPtr list);
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateProcess(string app,StringBuilder command,IntPtr processAttributes,IntPtr threadAttributes,bool inherit,uint flags,IntPtr environment,string directory,ref StartupEx startup,out ProcessInfo result);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool CloseHandle(IntPtr handle);
  [DllImport("kernel32.dll",SetLastError=true)] static extern uint WaitForSingleObject(SafeFileHandle handle,uint milliseconds);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool GetExitCodeProcess(SafeFileHandle process,out uint code);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool TerminateProcess(SafeFileHandle process,uint code);
  SafeFileHandle child;
  public Stream Reader{get;private set;}
  public Stream Writer{get;private set;}
  Stream error;
  public uint Id{get;private set;}
  public string Program{get;private set;}
  static void Success(bool ok){if(!ok)throw new Win32Exception(Marshal.GetLastWin32Error());}
  static void Pipe(out SafeFileHandle read,out SafeFileHandle write) {
   var security=new Security {Length=Marshal.SizeOf(typeof(Security)),Inherit=1};
   Success(CreatePipe(out read,out write,ref security,0));
  }
  static IntPtr EnvironmentBlock(ProcessStartInfo info) {
   var vars=new List<string>();foreach(DictionaryEntry item in info.EnvironmentVariables) vars.Add((string)item.Key+"="+(string)item.Value);
   vars.Sort(StringComparer.OrdinalIgnoreCase);
   return Marshal.StringToHGlobalUni(string.Join("\0",vars)+"\0");
  }
  public static NativeServerProcess Start(ProcessStartInfo info) {
   SafeFileHandle inRead=null,inWrite=null,outRead=null,outWrite=null,errRead=null,errWrite=null;
   IntPtr list=IntPtr.Zero,handles=IntPtr.Zero,env=IntPtr.Zero;bool initialized=false;
   var result=new NativeServerProcess();
   try {
    Pipe(out inRead,out inWrite); Pipe(out outRead,out outWrite); Pipe(out errRead,out errWrite);
    Success(SetHandleInformation(inWrite,INHERIT,0));Success(SetHandleInformation(outRead,INHERIT,0));Success(SetHandleInformation(errRead,INHERIT,0));
    IntPtr bytes=IntPtr.Zero;InitializeProcThreadAttributeList(IntPtr.Zero,1,0,ref bytes);
    if(bytes==IntPtr.Zero)throw new Win32Exception(Marshal.GetLastWin32Error());
    list=Marshal.AllocHGlobal(bytes);Success(InitializeProcThreadAttributeList(list,1,0,ref bytes));initialized=true;
    IntPtr[] inherit={inRead.DangerousGetHandle(),outWrite.DangerousGetHandle(),errWrite.DangerousGetHandle()};
    handles=Marshal.AllocHGlobal(IntPtr.Size*inherit.Length);Marshal.Copy(inherit,0,handles,inherit.Length);
    Success(UpdateProcThreadAttribute(list,0,new IntPtr(0x20002),handles,new IntPtr(IntPtr.Size*inherit.Length),IntPtr.Zero,IntPtr.Zero));
    env=EnvironmentBlock(info);
    var startup=new StartupEx {Startup=new Startup {Cb=Marshal.SizeOf(typeof(StartupEx)),Flags=(int)USE_STD_HANDLES,Input=inherit[0],Output=inherit[1],Error=inherit[2]},Attributes=list};
    ProcessInfo pi;
    Success(CreateProcess(info.FileName,new StringBuilder("\""+info.FileName+"\" lsp"),IntPtr.Zero,IntPtr.Zero,true,EXTENDED|UNICODE_ENV|NO_WINDOW,env,null,ref startup,out pi));
    result.child=new SafeFileHandle(pi.Process,true);CloseHandle(pi.Thread);result.Id=pi.PID;result.Program=info.FileName;
    result.Writer=new FileStream(inWrite,FileAccess.Write,1,false);inWrite=null;
    result.Reader=new FileStream(outRead,FileAccess.Read,4096,false);outRead=null;
    result.error=new FileStream(errRead,FileAccess.Read,4096,false);errRead=null;
    result.StartErrorPump();
    return result;
   } catch {result.Dispose();throw;} finally {
    foreach(var h in new[]{inRead,inWrite,outRead,outWrite,errRead,errWrite})if(h!=null)h.Dispose();
    if(initialized)DeleteProcThreadAttributeList(list);if(list!=IntPtr.Zero)Marshal.FreeHGlobal(list);
    if(handles!=IntPtr.Zero)Marshal.FreeHGlobal(handles);if(env!=IntPtr.Zero)Marshal.FreeHGlobal(env);
   }
  }
  void StartErrorPump(){
   var stderr=error;
   Task.Run(()=>{try{using(var r=new StreamReader(stderr,Encoding.UTF8)){string line;while((line=r.ReadLine())!=null)Trace.WriteLine(line,"Vyx LSP");}}catch(IOException){}catch(ObjectDisposedException){}});
  }
  public int WaitExitCode(int milliseconds) {
   if(child==null||child.IsClosed)return -1;
   uint code;if(WaitForSingleObject(child,(uint)milliseconds)!=0||!GetExitCodeProcess(child,out code))return -1;
   return unchecked((int)code);
  }
  public void Dispose(){
   try{Writer?.Dispose();}catch(IOException){}
   if(child!=null&&!child.IsClosed){if(WaitForSingleObject(child,1500)!=0){TerminateProcess(child,1);WaitForSingleObject(child,1500);}child.Dispose();}
   try{Reader?.Dispose();}catch(IOException){}
   try{error?.Dispose();}catch(IOException){}
  }
 }
}
