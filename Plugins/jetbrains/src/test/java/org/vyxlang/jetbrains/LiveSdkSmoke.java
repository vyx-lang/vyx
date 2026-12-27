package org.vyxlang.jetbrains;
import java.nio.file.*;
public final class LiveSdkSmoke {
 public static void main(String[] args)throws Exception{
   var releases=VyxSdkManager.releases(true,null);
   if(releases.size()!=1)throw new AssertionError("No unique Latest");
   var r=releases.get(0);System.out.println("LIVE LATEST "+r+" size="+r.archive().size()+" sidecarOnly="+r.sidecarOnly());
   Path output=VyxSdkManager.install(r,Path.of(args[0]),null);
   if(!Files.isRegularFile(output))throw new AssertionError("Missing SDK executable");
   System.out.println("LIVE OFFICIAL SDK INSTALL PASS "+output);
 }
}
