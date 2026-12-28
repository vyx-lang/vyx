package org.vyxlang.jetbrains;

import com.intellij.psi.tree.IElementType;
import com.google.gson.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import com.intellij.execution.configurations.GeneralCommandLine;

/** Actual SDK classpath tests; exercises exact production process command path rather than fake server. */
public final class Smoke {
 static void require(boolean ok,String why){if(!ok)throw new AssertionError(why);}
 public static void main(String[] args) throws Exception{
   var lexer=new VyxLexer();String src="module demo; /* outer /* nested */ end */ fn borrow<'a>(a:&'a i32)->i32 { let c='x'; return 0x2ai32; }";
   lexer.start(src,0,src.length(),0);int pos=0;var types=new HashSet<IElementType>();
   while(lexer.getTokenType()!=null){require(lexer.getTokenStart()==pos&&lexer.getTokenEnd()>pos,"lexer coverage");pos=lexer.getTokenEnd();types.add(lexer.getTokenType());lexer.advance();}
   require(pos==src.length()&&types.containsAll(List.of(VyxLexer.KEYWORD,VyxLexer.TYPE,VyxLexer.BLOCK_COMMENT,VyxLexer.CHARACTER,VyxLexer.NUMBER)),"lexer kinds");
   String nested="\"${call(\"x\", {1})} end\"";
   lexer.start(nested,0,nested.length(),0);require(lexer.getTokenType()==VyxLexer.STRING&&lexer.getTokenEnd()==nested.length(),"nested interpolation is one literal span");
   var state=new VyxSettings();require(!state.activeLsp4ij(),"default native client");
   state.getState().useLsp4ij=true;require(!state.activeLsp4ij(),"open-project ownership immutable");
   var alternate=new VyxSettings();alternate.getState().useLsp4ij=true;require(alternate.activeLsp4ij(),"next project can use optional client");
   for(String word:List.of("class","interface","static_assert")){lexer.start(word,0,word.length(),0);require(lexer.getTokenType()==VyxLexer.KEYWORD,"reserved "+word);}
   for(String word:List.of("bf16","tf32")){lexer.start(word,0,word.length(),0);require(lexer.getTokenType()==VyxLexer.TYPE,"contextual GPU type color "+word);}
   var factory=new VyxDapFactory();require(factory.getLaunchConfigurations().size()==3,"DAP configs");
   Path compiler=VyxCommands.resolveCompiler(args[0],System.getenv());Path root=Files.createTempDirectory("vyx-jetbrains-smoke-");
   try{
     Path exeProject=root.resolve("generatedApp"),libProject=root.resolve("generatedLib");VyxProjectGenerator.createFiles(exeProject,false);VyxProjectGenerator.createFiles(libProject,true);
     for(Path generated:List.of(exeProject,libProject)){
       String verb=generated.equals(exeProject)?"run":"build";
       var projectCmd=VyxCommands.commandLine(compiler,List.of(verb,"--manifest",generated.resolve("Vyx.toml").toString(),"-j","2"),generated,System.getenv());
       var process=projectCmd.createProcess();String out=new String(process.getInputStream().readAllBytes(),StandardCharsets.UTF_8);String err=new String(process.getErrorStream().readAllBytes(),StandardCharsets.UTF_8);
       require(process.waitFor(60,TimeUnit.SECONDS)&&process.exitValue()==0,"generated "+verb+" "+out+" "+err);
       if(verb.equals("run"))require(out.contains("Hello, Vyx!"),"generated executable output: "+out);
       System.out.println("Generated "+verb+" actual compiler PASS: "+out);
     }
     Path manifest=root.resolve("Vyx.toml"), file=root.resolve("main.vyx");
     Files.writeString(manifest,"[project]\nname=\"smoke\"\ndefault=\"app\"\n[targets.app]\nsources=[\"main.vyx\"]\n");
     Files.writeString(file,"module smoke;\npub fn answer()->i32{return 42;}\nfn main()->i32{return answer();}\n");
     require(VyxCommands.resolveManifest(file,root).equals(manifest),"manifest discovery");
     var cmd=VyxCommands.commandLine(compiler,List.of("lsp"),root,System.getenv());
     if(System.getProperty("os.name").contains("Windows")&&Files.exists(compiler.resolveSibling("vyxc-native.exe")))
       require(cmd.getExePath().endsWith("vyxc-native.exe"),"must directly own native Windows server");
     try(var peer=new Peer(cmd)){
       String uri=file.toUri().toString();String rootUri=root.toUri().toString();String text=Files.readString(file);
       JsonObject caps=peer.request("initialize",obj("processId",null,"rootUri",rootUri,"capabilities",obj())).getAsJsonObject("capabilities");
       require(caps.get("definitionProvider").getAsBoolean()&&caps.has("renameProvider")&&caps.has("documentFormattingProvider"),"real server capabilities");
       peer.notify("initialized",obj());
       peer.notify("textDocument/didOpen",obj("textDocument",obj("uri",uri,"languageId","vyx","version",1,"text",text)));
       JsonObject diags=peer.event("textDocument/publishDiagnostics");require(diags.getAsJsonArray("diagnostics").isEmpty(),"clean diagnostics");
       JsonObject position=obj("textDocument",obj("uri",uri),"position",obj("line",2,"character",22));
       JsonElement def=peer.requestRaw("textDocument/definition",position);require(!def.isJsonNull(),"actual definition");
       JsonElement hover=peer.requestRaw("textDocument/hover",position);require(!hover.isJsonNull(),"actual hover");
       peer.requestRaw("textDocument/completion",position);
       JsonObject refs=position.deepCopy();refs.add("context",obj("includeDeclaration",true));require(peer.requestRaw("textDocument/references",refs).getAsJsonArray().size()>=2,"real references");
       JsonObject rename=position.deepCopy();rename.addProperty("newName","result_value");require(!peer.requestRaw("textDocument/rename",rename).isJsonNull(),"checked rename");
       require(peer.requestRaw("textDocument/formatting",obj("textDocument",obj("uri",uri),"options",obj("tabSize",4,"insertSpaces",true))).isJsonArray(),"format");
       peer.requestRaw("shutdown",JsonNull.INSTANCE);peer.notify("exit",JsonNull.INSTANCE);
       require(peer.process.waitFor(10,TimeUnit.SECONDS),"LSP shutdown");require(peer.process.exitValue()==0,"LSP exit status");
     }
     System.out.println("Real Vyx LSP + lexer + official Windows SDK command ownership PASS");
     if(args.length>=2){
       Path bundled=VyxCommands.privateLldbDap(compiler);
       String selected=bundled==null?args[1]:"";
       var dap=VyxCommands.commandLine(compiler,VyxCommands.dapArguments("lldb",selected,true),root,System.getenv());
       if(bundled!=null)require(bundled.toString().equals(dap.getEnvironment().get("VYX_LLDB_DAP")),"must discover the SDK private DAP adapter without manual settings");
       Process p=dap.createProcess();String output=new String(p.getInputStream().readAllBytes(),StandardCharsets.UTF_8);String err=new String(p.getErrorStream().readAllBytes(),StandardCharsets.UTF_8);
       require(p.waitFor(30,TimeUnit.SECONDS)&&p.exitValue()==0,"native LLDB DAP probe "+err);
       require(output.contains("supportsConfigurationDoneRequest"),"real native DAP capability handshake "+output);
       System.out.println("Real native DAP probe capability handshake PASS: "+output);
       // Actual launch, breakpoint, stack, local evaluation and process exit.
       Path debugSrc=root.resolve("debug.vyx"),target=root.resolve("debug"+(System.getProperty("os.name").contains("Windows")?".exe":""));
       Files.writeString(debugSrc,"fn main()->i32 {\n    var value=20;\n    value += 22;\n    return value;\n}\n");
       var compile=VyxCommands.commandLine(compiler,List.of(debugSrc.toString(),"-g","--emit=exe","-o",target.toString()),root,System.getenv());
       Process built=compile.createProcess();var stdout=built.getInputStream().readAllBytes();var stderr=built.getErrorStream().readAllBytes();
       require(built.waitFor(60,TimeUnit.SECONDS)&&built.exitValue()==0,"debug fixture compile "+new String(stderr,StandardCharsets.UTF_8));
       var launchCmd=VyxCommands.commandLine(compiler,VyxCommands.dapArguments("lldb",selected,false),root,System.getenv());
       try(var peer=new Peer(launchCmd)){
         var caps=peer.dapRequest("initialize",obj("adapterID","vyx","clientID","vyx-jetbrains-test","linesStartAt1",true,"columnsStartAt1",true,"pathFormat","path","supportsRunInTerminalRequest",false));
         require(caps.get("supportsConfigurationDoneRequest").getAsBoolean(),"configurationDone supported");
         int launched=peer.dapSend("launch",obj("program",target.toString(),"cwd",root.toString(),"args",new JsonArray(),"stopOnEntry",false,"disableASLR",false));
         peer.dapEvent("initialized");
         JsonArray bps=new JsonArray();bps.add(obj("line",3));
         var breakpoints=peer.dapRequest("setBreakpoints",obj("source",obj("name",debugSrc.getFileName().toString(),"path",debugSrc.toString()),"breakpoints",bps));
         require(breakpoints.getAsJsonArray("breakpoints").get(0).getAsJsonObject().get("verified").getAsBoolean(),"verified source breakpoint");
         peer.dapRequest("configurationDone",obj());peer.dapResponse(launched,"launch");peer.dapEvent("stopped");
         int tid=peer.dapRequest("threads",obj()).getAsJsonArray("threads").get(0).getAsJsonObject().get("id").getAsInt();
         var stack=peer.dapRequest("stackTrace",obj("threadId",tid)).getAsJsonArray("stackFrames").get(0).getAsJsonObject();
         require(stack.get("line").getAsInt()==3,"source stack line "+stack);
         int frame=stack.get("id").getAsInt();
         var eval=peer.dapRequest("evaluate",obj("expression","value","frameId",frame,"context","watch"));
         require(eval.get("result").getAsString().contains("20"),"real evaluated value "+eval);
         var scopes=peer.dapRequest("scopes",obj("frameId",frame)).getAsJsonArray("scopes");require(!scopes.isEmpty(),"real scopes");
         peer.dapRequest("next",obj("threadId",tid));peer.dapEvent("stopped");
         peer.dapRequest("continue",obj("threadId",tid));var event=peer.dapEvent("exited");
         require(event.get("exitCode").getAsInt()==42,"real exit 42 "+event);
         peer.dapRequest("disconnect",obj("terminateDebuggee",false));
         require(peer.process.waitFor(10,TimeUnit.SECONDS),"adapter shutdown");
          int status=peer.process.exitValue();System.out.printf("Native DAP actual shutdown exit %d (0x%08X)%n",status,status);
          if("1".equals(System.getenv("VYX_DAP_REQUIRE_CLEAN_EXIT")))require(status==0,"adapter abnormal exit "+status);
       }
       System.out.println("Real Vyx DAP command: native source breakpoint, stack, scope/evaluation, step, continue, exit 42 PASS");
     }
   }finally{
     // Only owned temporary fixture, including files created by compiler workers.
     try(var paths=Files.walk(root)){for(Path p:paths.sorted(Comparator.reverseOrder()).toList())Files.deleteIfExists(p);}
   }
 }
 static final Gson GSON=new Gson();
 static JsonObject obj(Object... pairs){var j=new JsonObject();for(int i=0;i<pairs.length;i+=2)j.add((String)pairs[i],GSON.toJsonTree(pairs[i+1]));return j;}
 static final class Peer implements AutoCloseable{
   final Process process;final BufferedInputStream input;final OutputStream output;final BlockingQueue<JsonObject> queue=new LinkedBlockingQueue<>();final List<JsonObject> pending=new ArrayList<>();int seq;
   Peer(GeneralCommandLine command)throws Exception{
     process=command.createProcess();input=new BufferedInputStream(process.getInputStream());output=process.getOutputStream();
     Thread reader=new Thread(()->{try{while(true){String line=line();int length=-1;while(!line.isEmpty()){if(line.toLowerCase(Locale.ROOT).startsWith("content-length:"))length=Integer.parseInt(line.substring(15).trim());line=line();}if(length<0||length>32*1024*1024)return;byte[] body=input.readNBytes(length);if(body.length!=length)return;queue.add(JsonParser.parseString(new String(body,StandardCharsets.UTF_8)).getAsJsonObject());}}catch(Exception ignored){}});reader.setDaemon(true);reader.start();
   }
   String line()throws IOException{var b=new ByteArrayOutputStream();int c;while((c=input.read())!=-1&&c!=10)if(c!=13)b.write(c);if(c==-1)throw new EOFException();return b.toString(StandardCharsets.US_ASCII);}
   void send(JsonObject j)throws IOException{byte[] body=GSON.toJson(j).getBytes(StandardCharsets.UTF_8);output.write(("Content-Length: "+body.length+"\r\n\r\n").getBytes(StandardCharsets.US_ASCII));output.write(body);output.flush();}
   JsonObject waitFor(java.util.function.Predicate<JsonObject> pred)throws Exception{long end=System.nanoTime()+TimeUnit.SECONDS.toNanos(30);for(;;){for(var it=pending.iterator();it.hasNext();){var j=it.next();if(pred.test(j)){it.remove();return j;}}long left=end-System.nanoTime();if(left<=0)throw new AssertionError("protocol timeout "+pending);var j=queue.poll(left,TimeUnit.NANOSECONDS);if(j==null)throw new AssertionError("protocol timeout "+pending);if(pred.test(j))return j;pending.add(j);}}
   JsonElement requestRaw(String method,JsonElement params)throws Exception{int id=++seq;send(obj("jsonrpc","2.0","id",id,"method",method,"params",params));var j=waitFor(x->x.has("id")&&!x.get("id").isJsonNull()&&x.get("id").isJsonPrimitive()&&x.get("id").getAsString().equals(Integer.toString(id)));require(!j.has("error"),method+" "+j);return j.get("result");}
   JsonObject request(String method,JsonObject params)throws Exception{return requestRaw(method,params).getAsJsonObject();}
   void notify(String method,JsonElement params)throws IOException{send(obj("jsonrpc","2.0","method",method,"params",params));}
   JsonObject event(String method)throws Exception{return waitFor(x->x.has("method")&&x.get("method").getAsString().equals(method)).getAsJsonObject("params");}
   int dapSend(String cmd,JsonObject arguments)throws Exception{int id=++seq;send(obj("seq",id,"type","request","command",cmd,"arguments",arguments));return id;}
   JsonObject dapResponse(int id,String label)throws Exception{var j=waitFor(x->x.has("request_seq")&&x.get("request_seq").getAsInt()==id);require(j.get("success").getAsBoolean(),label+" "+j);return j.has("body")?j.getAsJsonObject("body"):obj();}
   JsonObject dapRequest(String cmd,JsonObject args)throws Exception{return dapResponse(dapSend(cmd,args),cmd);}
   JsonObject dapEvent(String name)throws Exception{var j=waitFor(x->x.has("event")&&x.get("event").getAsString().equals(name));return j.has("body")?j.getAsJsonObject("body"):obj();}
   public void close(){if(process.isAlive())process.destroyForcibly();}
 }
}
