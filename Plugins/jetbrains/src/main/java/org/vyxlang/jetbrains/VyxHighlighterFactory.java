package org.vyxlang.jetbrains;
import com.intellij.openapi.editor.DefaultLanguageHighlighterColors;
import com.intellij.openapi.editor.colors.TextAttributesKey;
import com.intellij.openapi.fileTypes.*;
import com.intellij.openapi.project.Project;
import com.intellij.openapi.vfs.VirtualFile;
import com.intellij.lexer.Lexer;
import com.intellij.psi.tree.IElementType;
import org.jetbrains.annotations.NotNull;
public final class VyxHighlighterFactory extends SyntaxHighlighterFactory {
  public static final TextAttributesKey KEYWORD=key("KEYWORD",DefaultLanguageHighlighterColors.KEYWORD),
    TYPE=key("TYPE",DefaultLanguageHighlighterColors.CLASS_NAME),
    NUMBER=key("NUMBER",DefaultLanguageHighlighterColors.NUMBER),
    STRING=key("STRING",DefaultLanguageHighlighterColors.STRING),
    LINE_COMMENT=key("LINE_COMMENT",DefaultLanguageHighlighterColors.LINE_COMMENT),
    BLOCK_COMMENT=key("BLOCK_COMMENT",DefaultLanguageHighlighterColors.BLOCK_COMMENT),
    OPERATOR=key("OPERATOR",DefaultLanguageHighlighterColors.OPERATION_SIGN),
    ATTRIBUTE=key("ATTRIBUTE",DefaultLanguageHighlighterColors.METADATA);
  private static TextAttributesKey key(String suffix,TextAttributesKey fallback){return TextAttributesKey.createTextAttributesKey("VYX_"+suffix,fallback);}
  public @NotNull SyntaxHighlighter getSyntaxHighlighter(Project p,VirtualFile f){return new Highlighter();}
  public static final class Highlighter extends SyntaxHighlighterBase {
    public @NotNull Lexer getHighlightingLexer(){return new VyxHighlightLexer();}
    public TextAttributesKey @NotNull [] getTokenHighlights(IElementType t){
      return pack(t==VyxHighlightLexer.FN?VyxSemanticColors.FUNCTION:t==VyxHighlightLexer.CALL?VyxSemanticColors.CALL:t==VyxHighlightLexer.FIELD?VyxSemanticColors.FIELD:t==VyxHighlightLexer.USER_TYPE?VyxSemanticColors.TYPE:t==VyxHighlightLexer.MODULE?VyxSemanticColors.MODULE:t==VyxHighlightLexer.PARAMETER?VyxSemanticColors.PARAMETER:t==VyxHighlightLexer.BUILTIN?VyxSemanticColors.BUILTIN:t==VyxHighlightLexer.MUTABLE?VyxSemanticColors.MUTABLE:t==VyxHighlightLexer.CONSTANT?VyxSemanticColors.CONSTANT:t==VyxHighlightLexer.VARIABLE?VyxSemanticColors.VARIABLE:t==VyxLexer.KEYWORD?KEYWORD:t==VyxLexer.TYPE?TYPE:t==VyxLexer.NUMBER?NUMBER:
       t==VyxLexer.STRING||t==VyxLexer.CHARACTER?STRING:t==VyxLexer.LINE_COMMENT?LINE_COMMENT:
       t==VyxLexer.BLOCK_COMMENT?BLOCK_COMMENT:t==VyxLexer.OPERATOR?OPERATOR:t==VyxLexer.ATTRIBUTE?ATTRIBUTE:null);}
  }
}
