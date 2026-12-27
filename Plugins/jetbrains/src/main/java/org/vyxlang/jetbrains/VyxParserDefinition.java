package org.vyxlang.jetbrains;
import com.intellij.extapi.psi.ASTWrapperPsiElement;
import com.intellij.extapi.psi.PsiFileBase;
import com.intellij.lang.*;
import com.intellij.lexer.Lexer;
import com.intellij.openapi.fileTypes.FileType;
import com.intellij.openapi.project.Project;
import com.intellij.psi.*;
import com.intellij.psi.tree.*;
import org.jetbrains.annotations.NotNull;
public final class VyxParserDefinition implements ParserDefinition {
  private static final IFileElementType FILE = new IFileElementType(VyxLanguage.INSTANCE);
  public @NotNull Lexer createLexer(Project project){return new VyxLexer();}
  public @NotNull PsiParser createParser(Project project){return (root,builder)->{
    PsiBuilder.Marker marker=builder.mark();while(!builder.eof())builder.advanceLexer();marker.done(root);return builder.getTreeBuilt();};}
  public @NotNull IFileElementType getFileNodeType(){return FILE;}
  public @NotNull TokenSet getCommentTokens(){return TokenSet.create(VyxLexer.LINE_COMMENT,VyxLexer.BLOCK_COMMENT);}
  public @NotNull TokenSet getStringLiteralElements(){return TokenSet.create(VyxLexer.STRING,VyxLexer.CHARACTER);}
  public @NotNull PsiElement createElement(ASTNode node){return new ASTWrapperPsiElement(node);}
  public @NotNull PsiFile createFile(@NotNull FileViewProvider view){return new PsiFileBase(view,VyxLanguage.INSTANCE){
    public @NotNull FileType getFileType(){return VyxFileType.INSTANCE;}
    public String toString(){return "Vyx File";}};}
}
