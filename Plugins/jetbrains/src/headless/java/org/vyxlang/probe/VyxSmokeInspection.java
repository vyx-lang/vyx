package org.vyxlang.probe;
import com.intellij.codeInspection.*;
import com.intellij.openapi.fileTypes.SyntaxHighlighterFactory;
import com.intellij.psi.PsiFile;
import org.jetbrains.annotations.NotNull;
/** Test-only inspection, never packaged into the actual Vyx plugin. */
public final class VyxSmokeInspection extends LocalInspectionTool {
 static final java.util.concurrent.atomic.AtomicBoolean EDITOR_TESTED=new java.util.concurrent.atomic.AtomicBoolean();
 static final java.util.concurrent.atomic.AtomicBoolean LIVE_TESTED=new java.util.concurrent.atomic.AtomicBoolean();
 static void layout(java.awt.Container root){root.doLayout();for(java.awt.Component child:root.getComponents())if(child instanceof java.awt.Container c)layout(c);}
 static void collect(java.awt.Container root,java.util.List<com.intellij.openapi.ui.TextFieldWithBrowseButton> result){for(var child:root.getComponents()){if(child instanceof com.intellij.openapi.ui.TextFieldWithBrowseButton path)result.add(path);if(child instanceof java.awt.Container c)collect(c,result);}}
 static void optionalProtocol(PsiFile file)throws Exception{
   ClassLoader loader=com.intellij.ide.plugins.PluginManagerCore.getPlugin(com.intellij.openapi.extensions.PluginId.getId("com.redhat.devtools.lsp4ij")).getPluginClassLoader();
   Class<?> managerClass=loader.loadClass("com.redhat.devtools.lsp4ij.LanguageServerManager");Object manager=managerClass.getMethod("getInstance",com.intellij.openapi.project.Project.class).invoke(null,file.getProject());
   java.util.List<?> items=java.util.List.of();
   for(int attempt=0;attempt<100&&items.isEmpty();attempt++){items=(java.util.List<?>)managerClass.getMethod("getStartedLanguageServers",String.class).invoke(manager,"vyx.lsp4ij");if(items.isEmpty())Thread.sleep(100);}
   if(items.isEmpty())throw new AssertionError("No real LSP4IJ Vyx server");
   Object item=items.get(0),endpoint=item.getClass().getMethod("getServer").invoke(item);
   Class<?> serviceInterface=loader.loadClass("org.eclipse.lsp4j.services.LanguageServer");Object service=serviceInterface.getMethod("getTextDocumentService").invoke(endpoint);
   Class<?> docService=loader.loadClass("org.eclipse.lsp4j.services.TextDocumentService");String uri=java.nio.file.Path.of(file.getVirtualFile().getPath()).toUri().toString();
   Class<?> identType=loader.loadClass("org.eclipse.lsp4j.TextDocumentIdentifier");Object ident=identType.getConstructor(String.class).newInstance(uri);
   Class<?> docType=loader.loadClass("org.eclipse.lsp4j.TextDocumentItem");Object doc=docType.getConstructor(String.class,String.class,int.class,String.class).newInstance(uri,"vyx",1,file.getText());
   Class<?> openType=loader.loadClass("org.eclipse.lsp4j.DidOpenTextDocumentParams");Object open=openType.getConstructor(docType).newInstance(doc);docService.getMethod("didOpen",openType).invoke(service,open);
   Class<?> tokenParams=loader.loadClass("org.eclipse.lsp4j.SemanticTokensParams");Object param=tokenParams.getConstructor(identType).newInstance(ident);
   Object tokens=((java.util.concurrent.CompletableFuture<?>)docService.getMethod("semanticTokensFull",tokenParams).invoke(service,param)).get(20,java.util.concurrent.TimeUnit.SECONDS);
   var data=(java.util.List<?>)tokens.getClass().getMethod("getData").invoke(tokens);if(data.isEmpty()||data.size()%5!=0)throw new AssertionError("LSP4IJ semantic tokens empty");
   String line="fn snippet()->i32 { let answer = ad; return 0; }";String modified=file.getText()+line+"\n";
   Class<?> versioned=loader.loadClass("org.eclipse.lsp4j.VersionedTextDocumentIdentifier");Object ver=versioned.getConstructor(String.class,Integer.class).newInstance(uri,2);
   Class<?> event=loader.loadClass("org.eclipse.lsp4j.TextDocumentContentChangeEvent");Object change=event.getConstructor(String.class).newInstance(modified);
   Class<?> changeType=loader.loadClass("org.eclipse.lsp4j.DidChangeTextDocumentParams");Object changeParams=changeType.getConstructor(versioned,java.util.List.class).newInstance(ver,java.util.List.of(change));docService.getMethod("didChange",changeType).invoke(service,changeParams);
   Class<?> pos=loader.loadClass("org.eclipse.lsp4j.Position"),params=loader.loadClass("org.eclipse.lsp4j.CompletionParams");Object position=pos.getConstructor(int.class,int.class).newInstance(4,line.indexOf("ad;")+2);Object completionParams=params.getConstructor(identType,pos).newInstance(ident,position);
   Object result=((java.util.concurrent.CompletableFuture<?>)docService.getMethod("completion",params).invoke(service,completionParams)).get(20,java.util.concurrent.TimeUnit.SECONDS);
   Object side=result.getClass().getMethod((Boolean)result.getClass().getMethod("isLeft").invoke(result)?"getLeft":"getRight").invoke(result);var candidates=(java.util.List<?>)(side instanceof java.util.List?side:side.getClass().getMethod("getItems").invoke(side));
   for(Object candidate:candidates)if("add".equals(candidate.getClass().getMethod("getLabel").invoke(candidate))){Object insert=candidate.getClass().getMethod("getInsertText").invoke(candidate);if(insert==null||!insert.toString().startsWith("add("))throw new AssertionError("LSP4IJ missing callable snippet");System.out.println("VYX_EDITOR_PROTOCOL PASS LSP4IJ tokens="+data.size()/5+" completion=add insert="+insert);return;}
   throw new AssertionError("LSP4IJ missing add candidate");
 }
 static void collectCombos(java.awt.Container root,java.util.List<javax.swing.JComboBox> result){for(var child:root.getComponents()){if(child instanceof javax.swing.JComboBox combo)result.add(combo);if(child instanceof java.awt.Container c)collectCombos(c,result);}}
 public ProblemDescriptor[] checkFile(@NotNull PsiFile file,@NotNull InspectionManager mgr,boolean onTheFly){
   if(!file.getName().endsWith(".vyx"))return ProblemDescriptor.EMPTY_ARRAY;
   var highlighter=SyntaxHighlighterFactory.getSyntaxHighlighter(file.getLanguage(),file.getProject(),file.getVirtualFile());
   String evidence="VYX_SMOKE language="+file.getLanguage().getID()+" fileType="+file.getFileType().getName()+" highlighter="+highlighter.getClass().getName();
   System.out.println(evidence);
   try{
     var lexer=highlighter.getHighlightingLexer();String source="module hello; struct Point { x: i32 } fn sum(value: i32)->i32 { var total=value; let point=Point {x:total}; print(\"hello\"); return sum(point.x); }";
     lexer.start(source);var styles=new java.util.TreeMap<String,String>();while(lexer.getTokenType()!=null){var keys=highlighter.getTokenHighlights(lexer.getTokenType());if(keys.length>0)styles.put(source.substring(lexer.getTokenStart(),lexer.getTokenEnd()),keys[0].getExternalName());lexer.advance();}
     if(!"VYX_FUNCTION".equals(styles.get("sum"))&&!"VYX_CALL".equals(styles.get("sum")))throw new AssertionError(styles);
     if(!"VYX_FIELD".equals(styles.get("x"))||!"VYX_MUTABLE".equals(styles.get("total"))&&!"VYX_VARIABLE".equals(styles.get("total"))||!"VYX_BUILTIN".equals(styles.get("print")))throw new AssertionError(styles);
     var scheme=com.intellij.openapi.editor.colors.EditorColorsManager.getInstance().getGlobalScheme();var palette=new java.util.TreeMap<String,String>();
     for(String key:java.util.List.of("VYX_FUNCTION","VYX_CALL","VYX_FIELD","VYX_USER_TYPE","VYX_VARIABLE","VYX_MUTABLE","VYX_PARAMETER")){var attributes=scheme.getAttributes(com.intellij.openapi.editor.colors.TextAttributesKey.find(key));if(attributes==null||attributes.getForegroundColor()==null)throw new AssertionError("Missing theme color "+key);palette.put(key,Integer.toHexString(attributes.getForegroundColor().getRGB()&0xffffff));}
     if(new java.util.HashSet<>(palette.values()).size()<6)throw new AssertionError("Undifferentiated theme "+palette);
     System.out.println("VYX_EDITOR_COLOR PASS "+scheme.getName()+" "+palette);
     var templates=com.intellij.codeInsight.template.impl.TemplateSettings.getInstance();
     for(String key:java.util.List.of("use","fn","main","print","sout","let","var")){var template=templates.getTemplate(key,"Vyx");if(template==null)throw new AssertionError("Missing live template "+key);}
     System.out.println("VYX_EDITOR_LIVE_TEMPLATES PASS use fn main print sout let var");
     var pairMatcher=com.intellij.lang.LanguageBraceMatching.INSTANCE.forLanguage(file.getLanguage());if(pairMatcher==null||pairMatcher.getPairs().length!=3)throw new AssertionError("Missing actual Vyx brace matcher registration");
     if(com.intellij.codeInsight.editorActions.TypedHandlerDelegate.EP_NAME.getExtensionList().stream().noneMatch(handler->handler.getClass().getName().equals("org.vyxlang.jetbrains.VyxEditorSupport$Typed")))throw new AssertionError("Missing registered Vyx autopopup typed handler");
     System.out.println("VYX_EDITOR_TYPED_BRACES PASS 3 registered brace pairs and autopopup handler");
     var loader=highlighter.getClass().getClassLoader();var descriptor=loader.loadClass("org.vyxlang.jetbrains.VyxLspProvider$Descriptor").getConstructor(com.intellij.openapi.project.Project.class).newInstance(file.getProject());var custom=(com.intellij.platform.lsp.api.customization.LspCustomization)descriptor.getClass().getMethod("getLspCustomization").invoke(descriptor);
     var semantic=(com.intellij.platform.lsp.api.customization.LspSemanticTokensSupport)custom.getSemanticTokensCustomizer();
     if(!semantic.shouldAskServerForSemanticTokens(file)||!semantic.getTokenTypes().contains("struct")||!semantic.getTextAttributesKey("function",java.util.List.of("declaration")).getExternalName().equals("VYX_FUNCTION"))throw new AssertionError("Native LSP semantic customizer");
     var factory=loader.loadClass("org.vyxlang.jetbrains.VyxLsp4ijFactory").getConstructor().newInstance();var features=factory.getClass().getMethod("createClientFeatures").invoke(factory);var semantic4ij=features.getClass().getMethod("getSemanticTokensFeature").invoke(features);var tokenKey=(com.intellij.openapi.editor.colors.TextAttributesKey)semantic4ij.getClass().getSuperclass().getMethod("getTextAttributesKey",String.class,java.util.List.class,com.intellij.psi.PsiFile.class).invoke(semantic4ij,"property",java.util.List.of(),file);if(!tokenKey.getExternalName().equals("VYX_FIELD"))throw new AssertionError("LSP4IJ semantic color");
     System.out.println("VYX_EDITOR_LSP_MAPPING PASS native and optional LSP4IJ; built-in completion insertion");
     var dark=com.intellij.openapi.editor.colors.EditorColorsManager.getInstance().getScheme("Darcula");
     if(dark==null)throw new AssertionError("Missing Darcula scheme");var darkPalette=new java.util.TreeMap<String,String>();for(String key:palette.keySet()){var attrs=dark.getAttributes(com.intellij.openapi.editor.colors.TextAttributesKey.find(key));if(attrs==null||attrs.getForegroundColor()==null)throw new AssertionError("Missing dark Vyx color "+key);darkPalette.put(key,Integer.toHexString(attrs.getForegroundColor().getRGB()&0xffffff));}if(new java.util.HashSet<>(darkPalette.values()).size()<6||!"c8abf3".equals(darkPalette.get("VYX_FUNCTION")))throw new AssertionError("Undifferentiated dark Vyx theme "+darkPalette);System.out.println("VYX_EDITOR_DARK PASS "+darkPalette);
     if("lsp4ij".equals(System.getenv("VYX_EDITOR_PROTOCOL"))&&EDITOR_TESTED.compareAndSet(false,true)){optionalProtocol(file);}
     else if(System.getenv("VYX_EDITOR_PROTOCOL")!=null&&EDITOR_TESTED.compareAndSet(false,true)){
       var manager=com.intellij.platform.lsp.api.LspClientManager.getInstance(file.getProject());
       var provider=loader.loadClass("org.vyxlang.jetbrains.VyxLspProvider").asSubclass(com.intellij.platform.lsp.api.LspIntegrationProvider.class);
       manager.ensureClientStarted(provider,(com.intellij.platform.lsp.api.LspClientDescriptor)descriptor);
       com.intellij.platform.lsp.api.LspClient client=null;
       for(int attempt=0;attempt<150&&client==null;attempt++){for(var candidate:manager.getClients(provider))if(candidate.getState()==com.intellij.platform.lsp.api.LspServerState.Running){client=candidate;break;}if(client==null)Thread.sleep(100);}
       if(client==null)throw new AssertionError("Native Vyx LSP not running in host");
       var server=client;var identifier=server.getDocumentIdentifier(file.getVirtualFile());var document=new org.eclipse.lsp4j.TextDocumentItem(identifier.getUri(),"vyx",1,file.getText());
       server.sendNotification(endpoint->{endpoint.getTextDocumentService().didOpen(new org.eclipse.lsp4j.DidOpenTextDocumentParams(document));return kotlin.Unit.INSTANCE;});
       var capabilities=server.getInitializeResult().getCapabilities();
       var semanticProvider=capabilities.getSemanticTokensProvider();int count=0;String legend="";
       if(semanticProvider!=null){var tokens=server.sendRequestSync(20000,endpoint->endpoint.getTextDocumentService().semanticTokensFull(new org.eclipse.lsp4j.SemanticTokensParams(identifier)));
       if(tokens==null||tokens.getData().size()<5||tokens.getData().size()%5!=0)throw new AssertionError("Invalid/empty semantic tokens");count=tokens.getData().size()/5;legend=semanticProvider.getLegend().getTokenTypes().toString();
       var decoded=new java.util.TreeSet<String>();int row=0,col=0;var values=tokens.getData();String[] lines=file.getText().split("\\R",-1);
       for(int i=0;i<values.size();i+=5){int delta=values.get(i);row+=delta;col=delta==0?col+values.get(i+1):values.get(i+1);int n=values.get(i+2);String type=semanticProvider.getLegend().getTokenTypes().get(values.get(i+3));decoded.add(type+":"+lines[row].substring(col,col+n));}
       for(String wanted:java.util.List.of("struct:Point","property:x","function:add","parameter:value","variable:total"))if(!decoded.contains(wanted))throw new AssertionError("Missing semantic role "+wanted+" "+decoded);System.out.println("VYX_EDITOR_SEMANTIC_ROLES PASS "+decoded);}
       else if(!"legacy".equals(System.getenv("VYX_EDITOR_PROTOCOL")))throw new AssertionError("Compiler missing semanticTokensProvider");
       if(capabilities.getSignatureHelpProvider()!=null){var signature=server.sendRequestSync(20000,endpoint->endpoint.getTextDocumentService().signatureHelp(new org.eclipse.lsp4j.SignatureHelpParams(identifier,new org.eclipse.lsp4j.Position(3,52))));if(signature==null||signature.getSignatures().isEmpty())throw new AssertionError("Signature help empty");System.out.println("VYX_EDITOR_SIGNATURE PASS "+signature.getSignatures().get(0).getLabel()+" active="+signature.getActiveParameter());}
       var completion=server.sendRequestSync(20000,endpoint->endpoint.getTextDocumentService().completion(new org.eclipse.lsp4j.CompletionParams(identifier,new org.eclipse.lsp4j.Position(3,50))));
       var items=completion.isLeft()?completion.getLeft():completion.getRight().getItems();if(items.stream().noneMatch(item->item.getLabel().equals("add")))throw new AssertionError("Missing real callable candidate "+items.size());
       var callable=items.stream().filter(item->item.getLabel().equals("add")).findFirst().orElseThrow();
       var nativeCaps=((com.intellij.platform.lsp.api.LspClientDescriptor)descriptor).getClientCapabilities();Boolean snippet=nativeCaps.getTextDocument().getCompletion().getCompletionItem().getSnippetSupport();
       String line="fn snippet()->i32 { let answer = ad; return 0; }";String modified=file.getText()+line+"\n";
       server.sendNotification(endpoint->{endpoint.getTextDocumentService().didChange(new org.eclipse.lsp4j.DidChangeTextDocumentParams(new org.eclipse.lsp4j.VersionedTextDocumentIdentifier(identifier.getUri(),2),java.util.List.of(new org.eclipse.lsp4j.TextDocumentContentChangeEvent(modified))));return kotlin.Unit.INSTANCE;});
       var fresh=server.sendRequestSync(20000,endpoint->endpoint.getTextDocumentService().completion(new org.eclipse.lsp4j.CompletionParams(identifier,new org.eclipse.lsp4j.Position(4,line.indexOf("ad;")+2))));
       var freshItems=fresh.isLeft()?fresh.getLeft():fresh.getRight().getItems();
       var withCall=freshItems.stream().filter(item->item.getLabel().equals("add")).findFirst().orElseThrow(()->new AssertionError("No callable candidate for ad prefix"));
       String existing=callable.getTextEdit()==null?callable.getInsertText():(callable.getTextEdit().isLeft()?callable.getTextEdit().getLeft().getNewText():callable.getTextEdit().getRight().getNewText());
       String freshInsertion=withCall.getTextEdit()==null?withCall.getInsertText():(withCall.getTextEdit().isLeft()?withCall.getTextEdit().getLeft().getNewText():withCall.getTextEdit().getRight().getNewText());
       if(!"legacy".equals(System.getenv("VYX_EDITOR_PROTOCOL"))&&(freshInsertion==null||!freshInsertion.startsWith("add(")))throw new AssertionError("Unparenthesized call candidate "+withCall);
       if(existing!=null&&existing.contains("("))throw new AssertionError("Existing call would duplicate parentheses "+callable);
       if(!"legacy".equals(System.getenv("VYX_EDITOR_PROTOCOL"))&&(withCall.getLabelDetails()==null||withCall.getSortText()==null||withCall.getFilterText()==null||withCall.getTextEdit()==null))throw new AssertionError("Missing new completion metadata "+withCall);
       System.out.println("VYX_EDITOR_COMPLETION_FIELDS PASS existing="+callable+" fresh="+withCall);
       System.out.println("VYX_EDITOR_PROTOCOL PASS native tokens="+count+" legend="+legend+" existingParen="+callable.getInsertText()+" nativeSnippetSupport="+snippet+" freshCompletion="+withCall.getLabel()+" format="+withCall.getInsertTextFormat()+" insert="+withCall.getInsertText()+" detail="+withCall.getDetail());
     }
   }catch(Throwable e){throw new AssertionError(e);}

   var entries=com.intellij.openapi.extensions.ExtensionPointName.<com.intellij.platform.DirectoryProjectGenerator<?>>create("com.intellij.directoryProjectGenerator").getExtensionList();
   var names=entries.stream().map(com.intellij.platform.DirectoryProjectGenerator::getName).toList();
   if(!names.contains("Vyx Executable")||!names.contains("Vyx Library"))throw new AssertionError("Missing generator: "+names);
   var type=com.intellij.execution.configurations.ConfigurationTypeUtil.findConfigurationType("VyxProject");
   if(type==null||!type.getDisplayName().equals("Vyx"))throw new AssertionError("Missing Vyx run configuration type");
   var modern=com.intellij.ide.wizard.GeneratorNewProjectWizard.EP_NAME.getExtensionList().stream().filter(w->w.getId().startsWith("vyx.")).toList();
   if(modern.size()!=2||com.intellij.util.PlatformUtils.isIntelliJ()&&modern.stream().anyMatch(w->!w.isEnabled()))throw new AssertionError("IDEA generator registration "+modern);
   System.out.println("VYX_MODERN_WIZARD PASS "+modern.stream().map(w->w.getId()+":"+w.isEnabled()).toList());
   var debug=com.intellij.execution.runners.ProgramRunner.findRunnerById("VyxNativeDAP");
   if(com.intellij.openapi.actionSystem.ActionManager.getInstance().getAction("Vyx.NewProject")==null)throw new AssertionError("Missing fallback new project action");
   if(debug==null)throw new AssertionError("Missing optional Vyx debug runner");
   System.out.println("VYX_WIZARD_REGISTRY PASS "+names+" RunConfigurationType="+type.getId()+" runner="+debug.getRunnerId());
   try {
     var cls=entries.stream().filter(it->it.getName().equals("Vyx Executable")).findFirst().orElseThrow().getClass().getSuperclass();
     var path=java.nio.file.Files.createTempDirectory("vyx-wizard-smoke-");
     cls.getMethod("createFiles",java.nio.file.Path.class,boolean.class).invoke(null,path,false);
     if(!java.nio.file.Files.isRegularFile(path.resolve("Vyx.toml"))||!java.nio.file.Files.isRegularFile(path.resolve("src/main.vyx")))throw new AssertionError("Template not created");
     var lib=java.nio.file.Files.createTempDirectory("vyx-library-smoke-");
     cls.getMethod("createFiles",java.nio.file.Path.class,boolean.class).invoke(null,lib,true);
     if(!java.nio.file.Files.isRegularFile(lib.resolve("src/lib.vyx")))throw new AssertionError("Library not created");
     System.out.println("VYX_WIZARD_FILES PASS "+path+" "+lib);
     var config=type.getConfigurationFactories()[0].createTemplateConfiguration(file.getProject());
     var c=config.getClass();c.getField("manifest").set(config,path.resolve("Vyx.toml").toString());c.getField("target").set(config,"app");
     c.getField("args").set(config,"--test \"quoted argument\"");
     c.getField("compiler").set(config,System.getenv("VYX_COMPILER"));
     c.getField("environment").set(config,"VYX_EDITOR_SMOKE=actual value");

     var command=(com.intellij.execution.configurations.GeneralCommandLine)c.getMethod("command").invoke(config);
     if(!"actual value".equals(command.getEnvironment().get("VYX_EDITOR_SMOKE")))throw new AssertionError("Environment forwarding");
     if(!command.getParametersList().getList().contains("quoted argument"))throw new AssertionError("Argument parsing");
     var saved=new org.jdom.Element("configuration");config.writeExternal(saved);
     var restored=type.getConfigurationFactories()[0].createTemplateConfiguration(file.getProject());restored.readExternal(saved);
     if(!c.getField("manifest").get(restored).equals(path.resolve("Vyx.toml").toString()))throw new AssertionError("Run config serialization");
     if(!debug.canRun(com.intellij.execution.executors.DefaultDebugExecutor.EXECUTOR_ID,config))throw new AssertionError("Debug runner does not accept Vyx");
     var actual=command.createProcess();String output=new String(actual.getInputStream().readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
     String errors=new String(actual.getErrorStream().readAllBytes(),java.nio.charset.StandardCharsets.UTF_8);
     if(!actual.waitFor(60,java.util.concurrent.TimeUnit.SECONDS)||actual.exitValue()!=0||!output.contains("Hello, Vyx!"))throw new AssertionError(output+" "+errors);
     System.out.println("VYX_RUN_CONFIG PASS "+command.getCommandLineString()+" output=Hello, Vyx!");
     var auto=com.intellij.execution.RunManager.getInstance(file.getProject()).getConfigurationSettingsList(type);
     if(auto.size()!=1||!auto.get(0).getConfiguration().getClass().getField("target").get(auto.get(0).getConfiguration()).equals("main"))throw new AssertionError("Automatic existing project target not registered: "+auto);
     System.out.println("VYX_EXISTING_PROJECT PASS default=main "+auto.get(0).getName());

     var exe=(java.nio.file.Path)c.getMethod("buildExecutable",boolean.class,com.intellij.openapi.progress.ProgressIndicator.class).invoke(config,true,null);
     var dap=debug.getClass().getMethod("createDAP",c,java.nio.file.Path.class).invoke(null,config,exe);
     var launch=(String)dap.getClass().getMethod("getLaunchConfiguration").invoke(dap);
     if(!launch.contains("VYX_EDITOR_SMOKE")||!launch.contains("actual value")||!launch.contains("quoted argument")||!launch.contains("program"))throw new AssertionError("DAP launch arguments "+launch);
     System.out.println("VYX_DAP_CONFIG PASS "+launch);
     if("1".equals(System.getenv("VYX_TEST_LIVE_SDK"))&&LIVE_TESTED.compareAndSet(false,true)){
       Class<?> sdk=c.getClassLoader().loadClass("org.vyxlang.jetbrains.VyxSdkManager");var releases=(java.util.List<?>)sdk.getMethod("releases",boolean.class,com.intellij.openapi.progress.ProgressIndicator.class).invoke(null,true,null);
       Object release=releases.get(0);var installed=(java.nio.file.Path)sdk.getMethod("install",release.getClass(),java.nio.file.Path.class,com.intellij.openapi.progress.ProgressIndicator.class).invoke(null,release,java.nio.file.Files.createTempDirectory("vyx-live-sdk-headless-"),null);
       if(!java.nio.file.Files.isRegularFile(installed))throw new AssertionError("Live SDK install did not create compiler");
       System.out.println("VYX_LIVE_SDK PASS "+release+" compiler="+installed);
     }
     try {
      javax.swing.SwingUtilities.invokeAndWait(()->{
       try{
        com.intellij.openapi.options.SettingsEditor editor=config.getConfigurationEditor();editor.resetFrom(config);var form=editor.getComponent();
        var configClass=c.getClassLoader().loadClass("org.vyxlang.jetbrains.VyxConfigurable");c.getClassLoader().loadClass("org.vyxlang.jetbrains.VyxSdkManager");
        var settings=(com.intellij.openapi.options.Configurable)configClass.getConstructor(com.intellij.openapi.project.Project.class).newInstance(file.getProject());
        var settingsForm=settings.createComponent();
        for(var view:java.util.List.of(form,settingsForm)){
          view.setSize(900,700);layout(view);
          var paths=new java.util.ArrayList<com.intellij.openapi.ui.TextFieldWithBrowseButton>();collect(view,paths);
          if(paths.size()<2)throw new AssertionError("Native browse fields missing: "+paths.size());
          for(var item:paths)if(item.getHeight()>60||item.getHeight()<15||item.getButton().getActionListeners().length==0)throw new AssertionError("Invalid browse row height/listener "+item.getHeight()+" "+item.getButton().getActionListeners().length);
          var xs=paths.stream().map(x->javax.swing.SwingUtilities.convertPoint(x.getParent(),x.getLocation(),view).x).toList();if(xs.stream().mapToInt(Integer::intValue).max().orElse(0)-xs.stream().mapToInt(Integer::intValue).min().orElse(0)>5)throw new AssertionError("Misaligned form fields "+xs);
          System.out.println("VYX_FORM PASS "+paths.size()+" native browse rows "+paths.stream().map(x->Integer.toString(x.getHeight())).toList()+" left="+xs);
        }
        var combos=new java.util.ArrayList<javax.swing.JComboBox>();collectCombos(form,combos);
        if(combos.stream().noneMatch(combo->java.util.stream.IntStream.range(0,combo.getItemCount()).anyMatch(i->"app".equals(combo.getItemAt(i)))))throw new AssertionError("Manifest target dropdown missing app");
        settings.disposeUIResources();editor.dispose();
       }catch(Exception ex){throw new AssertionError(ex);}
      });
     }catch(Exception ex){throw new AssertionError(ex);}


   }catch(Exception ex){throw new AssertionError(ex);}

   if(!file.getLanguage().getID().equals("Vyx")||!file.getFileType().getName().equals("Vyx")||!highlighter.getClass().getName().contains("VyxHighlighterFactory"))throw new AssertionError(evidence);
   return new ProblemDescriptor[]{mgr.createProblemDescriptor(file,evidence,(LocalQuickFix)null,ProblemHighlightType.GENERIC_ERROR_OR_WARNING,onTheFly)};
 }
}
