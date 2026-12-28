package org.vyxlang.jetbrains;
import com.intellij.codeInsight.AutoPopupController;
import com.intellij.codeInsight.CodeInsightSettings;
import com.intellij.codeInsight.editorActions.*;
import com.intellij.codeInsight.template.*;
import com.intellij.lang.*;
import com.intellij.openapi.editor.Editor;
import com.intellij.openapi.project.Project;
import com.intellij.psi.PsiFile;
import com.intellij.psi.PsiElement;
import com.intellij.psi.TokenType;
import com.intellij.psi.tree.IElementType;
import org.jetbrains.annotations.NotNull;

public final class VyxEditorSupport {
 static boolean vyx(PsiFile file){return file.getLanguage()==VyxLanguage.INSTANCE;}
 static boolean inCode(PsiFile file,int offset){if(offset<0||offset>=file.getTextLength())return true;PsiElement leaf=file.findElementAt(offset);if(leaf==null)return true;IElementType t=leaf.getNode().getElementType();return t!=VyxLexer.STRING&&t!=VyxLexer.CHARACTER&&t!=VyxLexer.LINE_COMMENT&&t!=VyxLexer.BLOCK_COMMENT;}
 public static final class Typed extends TypedHandlerDelegate{
   public Result charTyped(char ch,@NotNull Project p,@NotNull Editor editor,@NotNull PsiFile file){
     if(vyx(file)&&CodeInsightSettings.getInstance().AUTO_POPUP_COMPLETION_LOOKUP&&(Character.isUnicodeIdentifierPart(ch)||ch=='_'||ch=='.'||ch==':'||ch=='@')){
       int caret=editor.getCaretModel().getOffset();if(inCode(file,Math.max(0,caret-1)))AutoPopupController.getInstance(p).scheduleAutoPopup(editor,f->vyx(f)&&inCode(f,Math.max(0,editor.getCaretModel().getOffset()-1)));
     }return Result.CONTINUE;
   }
 }
 public static final class Braces implements PairedBraceMatcher{
   private static final BracePair[] PAIRS={new BracePair(VyxLexer.LPAREN,VyxLexer.RPAREN,false),new BracePair(VyxLexer.LBRACK,VyxLexer.RBRACK,false),new BracePair(VyxLexer.LBRACE,VyxLexer.RBRACE,true)};
   public BracePair @NotNull [] getPairs(){return PAIRS.clone();}
   public boolean isPairedBracesAllowedBeforeType(@NotNull IElementType left,IElementType next){return next==null||next==TokenType.WHITE_SPACE||next==VyxLexer.PUNCT||next==VyxLexer.RPAREN||next==VyxLexer.RBRACK||next==VyxLexer.RBRACE||next==VyxLexer.LBRACE;}
   public int getCodeConstructStart(PsiFile file,int openingBraceOffset){return openingBraceOffset;}
 }
 public static final class Quotes extends SimpleTokenSetQuoteHandler{public Quotes(){super(VyxLexer.STRING,VyxLexer.CHARACTER);}}
 public static final class TemplateContext extends TemplateContextType{
   public TemplateContext(){super("VYX","Vyx");}
   @Override public boolean isInContext(@NotNull TemplateActionContext ctx){return vyx(ctx.getFile())&&inCode(ctx.getFile(),ctx.getStartOffset());}
 }
}
