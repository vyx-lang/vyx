package org.vyxlang.jetbrains;
import com.intellij.lang.Language;
public final class VyxLanguage extends Language {
  public static final VyxLanguage INSTANCE = new VyxLanguage();
  private VyxLanguage() { super("Vyx"); }
}
