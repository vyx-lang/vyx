using System;
using System.Collections;
using System.Collections.Generic;
using System.ComponentModel.Composition.Hosting;
using System.IO;
using System.Linq;
using System.Reflection;

// Test the actual compiled extension's MEF export metadata against the selected
// installed VSSDK. This deliberately does not claim an interactive IDE test.
public static class ManifestRegistrationProbe {
 static IEnumerable<string> Values(IDictionary<string,object> metadata,string key){
  object value;
  if(!metadata.TryGetValue(key,out value) || value == null) return new string[0];
  if(value is string) return new[]{(string)value};
  if(value is IEnumerable) return ((IEnumerable)value).Cast<object>().Where(x=>x!=null).Select(x=>x.ToString());
  return new[]{value.ToString()};
 }
 static void Require(bool condition,string message){if(!condition)throw new InvalidOperationException(message);}
 static int Main(){
  var ide=Environment.GetEnvironmentVariable("VYX_TEST_VS_IDE");var dll=Environment.GetEnvironmentVariable("VYX_TEST_VS_DLL");
  AppDomain.CurrentDomain.AssemblyResolve+=(sender,e)=>{
   var name=new AssemblyName(e.Name).Name+".dll";
   foreach(var f in new[]{"PublicAssemblies\\Microsoft.VisualStudio.Threading.17.x","CommonExtensions\\Microsoft\\Editor","CommonExtensions\\Microsoft\\LanguageServer","PublicAssemblies","PrivateAssemblies",""}){
    var path=Path.Combine(ide,f,name);if(File.Exists(path))return Assembly.LoadFrom(path);
   }return null;
  };
  try{
   var assembly=Assembly.LoadFrom(dll);
   using(var catalog=new AssemblyCatalog(assembly)){
    var exports=catalog.Parts.SelectMany(p=>p.ExportDefinitions).ToArray();
    foreach(var e in exports.Where(e=>e.ContractName.Contains("FileExtensionToContentTypeDefinition")||e.ContractName.Contains("ILanguageClient")||e.ContractName.Contains("ContentTypeDefinition"))){
     Console.WriteLine(e.ContractName+": "+string.Join(";",e.Metadata.Select(kv=>kv.Key+"="+string.Join(",",Values(e.Metadata,kv.Key)))));
    }
    var maps=exports.Where(e=>e.ContractName.EndsWith("FileExtensionToContentTypeDefinition")).ToArray();
    Require(maps.Length==3,"Expected exactly two source extension mappings and one manifest filename mapping");
    var manifest=maps.Single(e=>Values(e.Metadata,"FileName").SequenceEqual(new[]{"Vyx.toml"}));
    Require(!Values(manifest.Metadata,"FileExtension").Any(),"Manifest mapping must not own an extension");
    Require(Values(manifest.Metadata,"ContentTypes").SequenceEqual(new[]{"vyx.manifest"}),"Manifest must use its own content type");
    Require(maps.SelectMany(e=>Values(e.Metadata,"FileExtension")).OrderBy(x=>x).SequenceEqual(new[]{".vyi",".vyx"}),"Only Vyx source extensions can be associated");
    var type=exports.Single(e=>e.ContractName.EndsWith("ContentTypeDefinition")&&!e.ContractName.EndsWith("FileExtensionToContentTypeDefinition")&&Values(e.Metadata,"Name").Contains("vyx.manifest"));
    Require(!Values(type.Metadata,"BaseDefinition").Contains("vyx"),"The manifest must not inherit the Vyx source content type");
    var client=exports.Single(e=>e.ContractName.EndsWith("ILanguageClient"));
    Require(Values(client.Metadata,"ContentTypes").OrderBy(x=>x).SequenceEqual(new[]{"vyx","vyx.manifest"}),"One shared ILanguageClient must own both content types");
    Console.WriteLine("VYX_EXACT_MANIFEST_MEF PASS");
   }return 0;
  }catch(Exception ex){Console.Error.WriteLine(ex);return 1;}
 }
}