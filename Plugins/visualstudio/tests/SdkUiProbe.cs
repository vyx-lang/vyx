using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;

public static class SdkUiProbe {
 static System.Collections.Generic.IEnumerable<Control> Flatten(Control parent){
  yield return parent;foreach(Control child in parent.Controls)foreach(var item in Flatten(child))yield return item;
 }
 [STAThread] public static int Main(string[] args){
  try{
   var ide=args[0];var path=args[1];
   AppDomain.CurrentDomain.AssemblyResolve+=(sender,e)=>{
    string name=new AssemblyName(e.Name).Name+".dll";
    foreach(string f in new[]{"PublicAssemblies\\Microsoft.VisualStudio.Threading.17.x","CommonExtensions\\Microsoft\\Editor","CommonExtensions\\Microsoft\\LanguageServer","PublicAssemblies","PrivateAssemblies",""}){
     string p=Path.Combine(ide,f,name);if(File.Exists(p))return Assembly.LoadFrom(p);
    }return null;
   };
   var assembly=Assembly.LoadFrom(path);var pkg=assembly.GetType("Vyx.VisualStudio.VyxSdkPackage",true);
   if(!pkg.GetCustomAttributes(false).Any(x=>x.GetType().Name=="ProvideOptionPageAttribute"))throw new Exception("Missing native VS option page registration.");
   var options=assembly.GetType("Vyx.VisualStudio.VyxSdkOptionsPage",true);
   if(options.BaseType.FullName!="Microsoft.VisualStudio.Shell.DialogPage")throw new Exception("Not native DialogPage");
   var type=assembly.GetType("Vyx.VisualStudio.SdkControl",true);
   using(var control=(Control)Activator.CreateInstance(type,true)){
    control.Size=new Size(690,500);control.CreateControl();control.PerformLayout();
    var all=Flatten(control).ToArray();var buttons=all.OfType<Button>().ToArray();
    string[] expected={"Browse…","Download Latest…","Choose Version…","Cancel Download"};
    if(!expected.All(text=>buttons.Any(x=>x.Text==text)))throw new Exception("Missing native SDK selection controls");
    var box=all.OfType<TextBox>().Single();
    var size=control.GetPreferredSize(new Size(690,500));
    if(box.Height>34||buttons.Any(x=>x.Height>40)||size.Height>280)throw new Exception("Noncompact form: "+size);
    Console.WriteLine("SDK OPTIONS PASS "+options.FullName+" native TextBox height="+box.Height+", buttons="+string.Join(",",buttons.Select(x=>x.Text+":"+x.Height))+", preferred="+size);
   }return 0;
  }catch(Exception e){Console.Error.WriteLine(e);return 1;}
 }
}
