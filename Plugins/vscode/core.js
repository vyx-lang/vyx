'use strict';
const fs=require('node:fs'),path=require('node:path');
function usable(file){try{if(!fs.statSync(file).isFile())return false;fs.accessSync(file,fs.constants.X_OK);return true;}catch{return false;}}
function resolveCompiler(setting,env=process.env,platform=process.platform){
  let command=(setting || env.VYX_COMPILER || 'vyxc').trim();
  if(!command)command='vyxc';
  const pathLike=path.isAbsolute(command)||command.includes('/')||command.includes('\\');
  if(pathLike){
    if(!path.isAbsolute(command))throw new Error('vyx.compilerPath must be absolute or a PATH program name.');
    if(usable(command))return command;
    throw new Error('Compiler not executable: '+command);
  }
  const suffixes=platform==='win32' && !command.toLowerCase().endsWith('.exe')?['.exe']:[''];
  for(const dir of (env.PATH || env.Path || '').split(path.delimiter)){
    if(!dir)continue;
    for(const suffix of suffixes){const candidate=path.join(dir,command+suffix);if(usable(candidate))return candidate;}
  }
  throw new Error('Cannot find '+command+'. Install Vyx 0.4.71+ or run Vyx: Select Compiler.');
}
function manifestPath(value,root){
 const result=path.resolve(root,value);
 if(!fs.statSync(result).isFile()) throw new Error('Vyx.toml not found: '+result);
 return result;
}
function findManifest(dir,root){
 let current=path.resolve(dir),boundary=path.resolve(root);
 while(current===boundary || (!path.relative(boundary,current).startsWith('..'+path.sep)&&!path.isAbsolute(path.relative(boundary,current))&&path.relative(boundary,current)!=='..')){
  const candidate=path.join(current,'Vyx.toml');try{if(fs.statSync(candidate).isFile())return candidate;}catch{}
  if(current===boundary||path.dirname(current)===current)break;current=path.dirname(current);
 }return undefined;
}
function taskArguments(def,manifest,jobs){
 if(!['build','check','test','run'].includes(def.command))throw new Error('Unsupported Vyx task.');
 const args=[def.command,'--manifest',manifest,'--jobs',String(jobs)];
 if(def.target)args.push('--target',def.target);
 if(def.debug){if(def.command!=='build'&&def.command!=='run')throw new Error('Debug flag is for build/run tasks.');args.push('-g');}
 if(def.args)args.push(...def.args);
 return args;
}
function debugArguments(backend,adapter){
 if(!['lldb','gdb'].includes(backend))throw new Error('Unsupported debugger backend.');
 const args=['dap','--debugger',backend];if(adapter)args.push('--adapter',adapter);return args;
}
function debugEnvironment(env,backend){
 if(env===undefined)return;
 const invalid=()=>new Error('Debug env must contain valid environment names and string values.');
 if(!env||typeof env!=='object')throw invalid();
 const entries=Array.isArray(env)?env.map(item=>{
   if(typeof item!=='string'||!item.includes('='))throw invalid();
   const eq=item.indexOf('=');return [item.slice(0,eq),item.slice(eq+1)];
 }):Object.entries(env);
 if(entries.some(([name,value])=>!name||name.includes('=')||name.includes('\0')||typeof value!=='string'||value.includes('\0')))throw invalid();
 const unique=Object.entries(Object.fromEntries(entries));
 // LLVM 18 expects NAME=VALUE strings; current LLDB also accepts that native representation.
 return backend==='lldb'?unique.map(([name,value])=>name+'='+value):Object.fromEntries(unique);
}
// Official Windows SDK's vyxc.exe is a waiting launcher. The native
// binary must own editor protocol stdio directly so process termination
// reaches its JobObject and cleanup logic. Replicate the SDK launcher
// environment only for the recognizable SDK layout; custom paths stay intact.
function protocolLaunch(command,env=process.env,platform=process.platform){
 const result={command,env:{...env}};
 if(platform!=='win32'||path.basename(command).toLowerCase()!=='vyxc.exe')return result;
 const bin=path.dirname(command),root=path.dirname(bin),native=path.join(bin,'vyxc-native.exe');
 const values={VYX_RUNTIME:'lib/vyx_runtime.a',VYX_STDLIB:'stdlib',VYX_MLIR_LIBRARY:'bin/vyx_mlir.dll',VYX_PROJECT:'cmake/project/build.cmake',VYX_WEB:'runtime/web/build.cmake'};
 if(!usable(native)||!fs.existsSync(path.join(root,values.VYX_RUNTIME))||!fs.statSync(path.join(root,values.VYX_RUNTIME)).isFile())return result;
 result.command=native;
 for(const [key,relative] of Object.entries(values)){const value=path.join(root,relative);if(!result.env[key]&&fs.existsSync(value))result.env[key]=value;}
 const tools={VYX_CLANG:'clang.exe',VYX_MLIR_OPT:'mlir-opt.exe',VYX_MLIR_TRANSLATE:'mlir-translate.exe',VYX_LLI:'lli.exe',VYX_AR:'llvm-ar.exe',VYX_WASM_LD:'wasm-ld.exe',VYX_CMAKE:'cmake.exe'};
 for(const [key,value] of Object.entries(tools))if(!result.env[key])result.env[key]=value;
 return result;
}
function validateProjectName(name){
 if(typeof name!=='string'||!/^[A-Za-z][A-Za-z0-9_-]{0,63}$/.test(name)||/^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i.test(name))throw new Error('Choose a project name of 1–64 letters, numbers, underscores or hyphens, starting with a letter.');
 return name;
}
function createProject(parent,name,kind){
 validateProjectName(name);if(!['executable','library'].includes(kind))throw new Error('Choose Executable or Library.');
 if(!path.isAbsolute(parent)||!fs.statSync(parent).isDirectory())throw new Error('Choose an existing local parent directory.');
 const root=path.join(parent,name),mod=name.replace(/-/g,'_'),source=kind==='executable'?'main.vyx':'lib.vyx';
 // Exclusive directory creation: an existing directory, including a symlink, is never modified.
 fs.mkdirSync(root);fs.mkdirSync(path.join(root,'src'));
 const manifest=path.join(root,'Vyx.toml'), main=path.join(root,'src',source);
 const target=kind==='executable'?'app':'lib';
 fs.writeFileSync(manifest,'[project]\nname = "'+name+'"\ndefault = "'+target+'"\n\n[targets.'+target+']\n'+(kind==='library'?'kind = "static"\n':'')+'sources = ["src/'+source+'"]\n',{flag:'wx'});
 fs.writeFileSync(main,'module '+mod+';\n\n'+(kind==='executable'?'fn main() -> i32 {\n    print("Hello, Vyx!\\n");\n    return 0;\n}\n':'pub fn answer() -> i32 {\n    return 42;\n}\n'),{flag:'wx'});
 fs.writeFileSync(path.join(root,'.gitignore'),'.vyx/\nVyx.lock\n',{flag:'wx'});
 return {root,manifest,main,target,kind};
}
function runnableTargets(data){
 const pkg=data.packages?.find(p=>p.name===data.root);
 if(!pkg)throw new Error('Vyx project metadata did not contain its root package.');
 const targets=Object.entries(pkg.targets||{}).filter(([_,t])=>!t.test&&(!t.kind||['exe','executable'].includes(t.kind))).map(([name])=>name);
 return {targets,default:targets.includes(pkg.default)?pkg.default:undefined};
}
module.exports={resolveCompiler,manifestPath,findManifest,taskArguments,debugArguments,debugEnvironment,protocolLaunch,validateProjectName,createProject,runnableTargets};
