package org.vyxlang.jetbrains;
import com.intellij.openapi.fileTypes.LanguageFileType;
import com.intellij.openapi.util.IconLoader;
import javax.swing.Icon;
import org.jetbrains.annotations.NotNull;
public final class VyxFileType extends LanguageFileType {
  public static final VyxFileType INSTANCE = new VyxFileType();
  public static final Icon ICON = IconLoader.getIcon("/icons/vyx.svg", VyxFileType.class);
  private VyxFileType() { super(VyxLanguage.INSTANCE); }
  @Override public @NotNull String getName() { return "Vyx"; }
  @Override public @NotNull String getDescription() { return "Vyx source and interface"; }
  @Override public @NotNull String getDefaultExtension() { return "vyx"; }
  @Override public Icon getIcon() { return ICON; }
}
