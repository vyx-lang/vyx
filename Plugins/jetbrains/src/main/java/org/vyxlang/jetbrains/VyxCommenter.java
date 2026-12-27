package org.vyxlang.jetbrains;
import com.intellij.lang.Commenter;
public final class VyxCommenter implements Commenter {
 public String getLineCommentPrefix(){return "//";}
 public String getBlockCommentPrefix(){return "/*";}
 public String getBlockCommentSuffix(){return "*/";}
 public String getCommentedBlockCommentPrefix(){return null;}
 public String getCommentedBlockCommentSuffix(){return null;}
}
