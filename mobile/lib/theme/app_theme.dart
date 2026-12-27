// app_theme.dart
// Provides a centralized theme token class to replace raw Colors throughout the app.
// Each static method returns a Color based on the current Theme (light/dark) and
// a consistent palette. The implementation uses ThemeController.instance.isDark(context)
// and custom shades to match the design requirements.

import 'package:flutter/material.dart';
import 'theme_controller.dart';

/// Shared spacing scale (existing ad-hoc values, named): use these
/// instead of new magic numbers so screens stay on one rhythm.
class AppSpacing {
  static const double xs = 4;
  static const double sm = 8;
  static const double md = 12;
  static const double lg = 16;
  static const double xl = 20;
  static const double xxl = 24;
}

/// Shared page container: every top-level page centres its content
/// in a column no wider than [pageMaxWidth], so dashboard,
/// benchmark, About and detail pages line up at the same width on
/// wide screens instead of each screen picking its own cap.
class AppLayout {
  static const double pageMaxWidth = 1100;
  static const BoxConstraints pageConstraints =
      BoxConstraints(maxWidth: pageMaxWidth);
}

/// Shared corner radii: badges 3, cards/buttons/inputs 6, dialogs 8.
class AppRadii {
  static const double sm = 3;
  static const double md = 6;
  static const double lg = 8;
  static const BorderRadius card = BorderRadius.all(Radius.circular(md));
  static const BorderRadius badge = BorderRadius.all(Radius.circular(sm));
}

/// Shared text styles for the small print that used to be ad-hoc
/// 10-11px inline values: metadata, captions and chart labels.
/// Screens should use these (or the textTheme label/bodySmall
/// styles, which carry the same sizes) instead of new literals.
class AppTypography {
  /// Secondary/metadata floor, raised 12.5 -> 13 (slice 13): the
  /// small print carries counts, CIs and timestamps readers must
  /// actually read, so it sits at body size, muted by colour only.
  static const double metadataSize = 13;

  /// Chart axis / data-label floor, raised 12 -> 12.5.
  static const double chartLabelSize = 12.5;

  /// Chart value labels: same floor as metadata.
  static const double chartValueSize = 13;

  /// Metadata / secondary detail under a title.
  static TextStyle metadata(BuildContext context) => TextStyle(
      fontSize: metadataSize,
      height: 1.4,
      color: AppThemeColors.textMuted(context));

  /// Chart axis / data labels: readable at dashboard density.
  static TextStyle chartLabel(BuildContext context) => TextStyle(
      fontSize: chartLabelSize,
      height: 1.3,
      color: AppThemeColors.textMuted(context));

  /// Chart value labels sitting on/above marks.
  static TextStyle chartValue(BuildContext context) => TextStyle(
      fontSize: chartValueSize,
      fontWeight: FontWeight.w600,
      height: 1.3,
      color: AppThemeColors.textPrimary(context));
}

class AppThemeColors {
  /// Unifies dark mode checking across platform dispatcher, user override, and Theme context.
  static bool isDark(BuildContext context) =>
      ThemeController.instance.isDark(context);

  static Color border(BuildContext context) =>
      isDark(context) ? const Color(0xFF2C405A) : const Color(0xFFD8DEE6);

  static Color textPrimary(BuildContext context) =>
      isDark(context) ? Colors.white : const Color(0xFF1A283B);

  static Color textMuted(BuildContext context) =>
      isDark(context) ? const Color(0xFFA8B8CC) : const Color(0xFF526174);

  static Color primarySlate(BuildContext context) =>
      Theme.of(context).colorScheme.primary;

  // Background & surface tokens. Light: warm-paper scaffold
  // (#F2EFE9) under white cards and soft-paper sub-surfaces.
  // Dark: deep navy-slate layers, scaffold #0D1521 < card
  // #162335 < sub/elevated #1D2D42/#1A293D, never flat black.
  static Color scaffoldBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF0D1521) : const Color(0xFFF2EFE9);

  static Color drawerBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF111C2B) : const Color(0xFFFAF8F3);

  /// Soft blue-grey wash at the top of the dashboard, fading into
  /// [scaffoldBg]. Decorative only; text on it keeps AA contrast.
  static Color scaffoldWash(BuildContext context) =>
      isDark(context) ? const Color(0xFF16273C) : const Color(0xFFE3EAF2);

  /// Raised surface (dialogs, menus, sheets) above [cardBg].
  static Color elevatedBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF1A293D) : Colors.white;

  static Color cardBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF162335) : Colors.white;

  static Color subCardBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF1D2D42) : const Color(0xFFF7F5F0);

  static Color selectedTileBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF243A56) : const Color(0xFFE4EBF3);

  /// Hover wash for nav tiles/buttons: opaque (not a translucent
  /// overlay) so textPrimary/textMuted contrast on it is fixed and
  /// AA in both brightnesses, same as [selectedTileBg].
  static Color hoverTileBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF1D2D42) : const Color(0xFFE9EEF4);

  /// Disabled control surface/foreground. Disabled controls are
  /// exempt from WCAG contrast, but these keep the label readable
  /// (AA) instead of the default ~38%-opacity fade.
  static Color disabledBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF1D2D42) : const Color(0xFFEDE9E0);

  static Color disabledFg(BuildContext context) => textMuted(context);

  // Status tag colors with proper dark mode contrast
  static Color tagCompletedBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF183324) : const Color(0xFFEDF4F0);

  static Color tagCompletedText(BuildContext context) =>
      isDark(context) ? const Color(0xFF68D391) : const Color(0xFF245E43);

  static Color tagCompletedBorder(BuildContext context) =>
      isDark(context) ? const Color(0xFF2F855A) : const Color(0xFFCFE2D7);

  static Color tagRunningBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF1E2D42) : const Color(0xFFE4EBF3);

  static Color tagRunningText(BuildContext context) =>
      isDark(context) ? const Color(0xFF90CDF4) : const Color(0xFF1A283B);

  static Color tagRunningBorder(BuildContext context) =>
      isDark(context) ? const Color(0xFF3182CE) : const Color(0xFFB9C4D2);

  static Color tagFailedBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF3D1B1B) : const Color(0xFFF8EDED);

  static Color tagFailedText(BuildContext context) =>
      isDark(context) ? const Color(0xFFFEB2B2) : const Color(0xFF8A2C2C);

  static Color tagFailedBorder(BuildContext context) =>
      isDark(context) ? const Color(0xFF9B2C2C) : const Color(0xFFE8CFCF);

  // Accent text/icon tokens: each shade clears WCAG AA (4.5:1) for
  // normal text on the card/scaffold backgrounds of its brightness,
  // unlike the raw Material accent colours they replace.
  static Color accentText(BuildContext context) =>
      isDark(context) ? const Color(0xFFA5B4FC) : const Color(0xFF3730A3);

  static Color orangeText(BuildContext context) =>
      isDark(context) ? const Color(0xFFF59E0B) : const Color(0xFFA84E08);

  static Color deepOrangeText(BuildContext context) =>
      isDark(context) ? const Color(0xFFFB923C) : const Color(0xFFC2410C);

  static Color tealText(BuildContext context) =>
      isDark(context) ? const Color(0xFF5EEAD4) : const Color(0xFF0F766E);

  // Error related tokens
  static Color errorBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF3D1B1B) : const Color(0xFFF8EDED);

  static Color errorBorder(BuildContext context) =>
      isDark(context) ? const Color(0xFF9B2C2C) : const Color(0xFFE8CFCF);

  static Color errorText(BuildContext context) =>
      isDark(context) ? const Color(0xFFFEB2B2) : const Color(0xFF8A2C2C);

  // Warning related tokens
  static Color warningBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF3B2E1E) : const Color(0xFFFFF4E5);

  static Color warningBorder(BuildContext context) =>
      isDark(context) ? const Color(0xFFD69E2E) : const Color(0xFF8A5A12);

  static Color warningText(BuildContext context) =>
      isDark(context) ? const Color(0xFFFBD38D) : const Color(0xFF7C4A03);

  // Success related tokens
  static Color successBg(BuildContext context) =>
      isDark(context) ? const Color(0xFF183324) : const Color(0xFFE5F5E5);

  static Color successBorder(BuildContext context) =>
      isDark(context) ? const Color(0xFF2F855A) : const Color(0xFF2E7D32);

  static Color successText(BuildContext context) =>
      isDark(context) ? const Color(0xFF68D391) : const Color(0xFF245E43);
}

class AppTheme {
  // Shared type scale: Georgia display headings (existing identity),
  // default sans for body. Sizes step up from the old ad-hoc 10-13px
  // inline values so dense screens stay readable on web.
  static TextTheme _textTheme(Color primary, Color muted,
          {required bool dark}) =>
      (dark ? Typography.material2021().white : Typography.material2021().black)
          .copyWith(
        headlineSmall: TextStyle(
            fontFamily: 'Georgia',
            fontSize: 22,
            fontWeight: FontWeight.bold,
            color: primary,
            height: 1.2),
        titleLarge: TextStyle(
            fontFamily: 'Georgia',
            fontSize: 18,
            fontWeight: FontWeight.bold,
            color: primary,
            height: 1.25),
        titleMedium: TextStyle(
            fontSize: 15, fontWeight: FontWeight.w600, color: primary),
        titleSmall: TextStyle(
            fontSize: 14, fontWeight: FontWeight.w600, color: primary),
        bodyLarge: TextStyle(fontSize: 14, color: primary, height: 1.45),
        bodyMedium: TextStyle(fontSize: 13, color: primary, height: 1.45),
        // Metadata/caption floor is AppTypography.metadataSize
        // (13, raised from 12.5 in slice 13).
        bodySmall: TextStyle(
            fontSize: AppTypography.metadataSize, color: muted, height: 1.4),
        labelLarge: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
        labelMedium: TextStyle(
            fontSize: AppTypography.metadataSize,
            fontWeight: FontWeight.w600,
            color: primary),
        // Chart/axis labels and other small labels: 12.5 floor.
        labelSmall: TextStyle(
            fontSize: AppTypography.chartLabelSize,
            fontWeight: FontWeight.w600,
            color: muted),
      );

  // One button shape everywhere: 6px radius matching cards/inputs,
  // 48px minimum height for touch targets.
  static final _buttonShape =
      RoundedRectangleBorder(borderRadius: BorderRadius.circular(6));
  // Disabled buttons keep an AA-readable label (muted on the
  // disabled surface) rather than Material's faded default, and
  // hover/focus overlays are the opaque hover wash so contrast
  // never depends on what is underneath.
  static WidgetStateProperty<Color?> _stateOverlay(Color hover) =>
      WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.hovered) ||
                states.contains(WidgetState.focused)
            ? hover
            : null,
      );
  // Keyboard focus is a 1.5px outline in the focus colour, never
  // the hover wash alone, so focus stays visible in both themes.
  static WidgetStateProperty<BorderSide?> _focusSide(Color focus,
          [BorderSide? resting]) =>
      WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.focused)
            ? BorderSide(color: focus, width: 1.5)
            : resting,
      );
  static ElevatedButtonThemeData _elevated(Color bg, Color fg, Color disabledBg,
          Color disabledFg, Color hover, Color focus) =>
      ElevatedButtonThemeData(
        style: ElevatedButton.styleFrom(
          backgroundColor: bg,
          foregroundColor: fg,
          disabledBackgroundColor: disabledBg,
          disabledForegroundColor: disabledFg,
          elevation: 0,
          minimumSize: const Size(0, 48),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          shape: _buttonShape,
          textStyle: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
        ).copyWith(overlayColor: _stateOverlay(hover), side: _focusSide(focus)),
      );
  static OutlinedButtonThemeData _outlined(
          Color fg, Color border, Color disabledFg, Color hover, Color focus) =>
      OutlinedButtonThemeData(
        style: OutlinedButton.styleFrom(
          foregroundColor: fg,
          disabledForegroundColor: disabledFg,
          minimumSize: const Size(0, 48),
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
          shape: _buttonShape,
          side: BorderSide(color: border),
          textStyle: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
        ).copyWith(
            overlayColor: _stateOverlay(hover),
            side: _focusSide(focus, BorderSide(color: border))),
      );
  static TextButtonThemeData _textButton(
          Color fg, Color disabledFg, Color hover, Color focus) =>
      TextButtonThemeData(
        style: TextButton.styleFrom(
          foregroundColor: fg,
          disabledForegroundColor: disabledFg,
          minimumSize: const Size(0, 48),
          shape: _buttonShape,
          textStyle: const TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
        ).copyWith(overlayColor: _stateOverlay(hover), side: _focusSide(focus)),
      );

  // Icon buttons and list tiles keep a 48px minimum touch target
  // even on desktop (where adaptive density would shrink them),
  // and keyboard focus gets an outline, not colour alone.
  static IconButtonThemeData _iconButton(
          Color focus, Color fg, Color disabledFg, Color hover) =>
      IconButtonThemeData(
        style: ButtonStyle(
          minimumSize: const WidgetStatePropertyAll(Size(48, 48)),
          tapTargetSize: MaterialTapTargetSize.padded,
          foregroundColor: WidgetStateProperty.resolveWith(
            (states) => states.contains(WidgetState.disabled) ? disabledFg : fg,
          ),
          overlayColor: _stateOverlay(hover),
          side: WidgetStateProperty.resolveWith(
            (states) => states.contains(WidgetState.focused)
                ? BorderSide(color: focus, width: 1.5)
                : null,
          ),
          shape: const WidgetStatePropertyAll(
            RoundedRectangleBorder(borderRadius: AppRadii.card),
          ),
        ),
      );
  static ListTileThemeData _listTile(
          Color primary, Color muted, Color selectedBg) =>
      ListTileThemeData(
        minTileHeight: 48,
        iconColor: muted,
        textColor: primary,
        // Selected label stays textPrimary (white in dark), not the
        // accent primary, whose contrast on selectedBg is thinner.
        selectedColor: primary,
        selectedTileColor: selectedBg,
        titleTextStyle: TextStyle(
            fontSize: 13.5, fontWeight: FontWeight.w500, color: primary),
        subtitleTextStyle: TextStyle(
            fontSize: AppTypography.chartLabelSize, height: 1.3, color: muted),
      );

  // Expansion tiles sit inside cards: no border of their own, so
  // nested surfaces do not stack outline on outline.
  static const _expansionTile = ExpansionTileThemeData(
    shape: RoundedRectangleBorder(borderRadius: AppRadii.card),
    collapsedShape: RoundedRectangleBorder(borderRadius: AppRadii.card),
  );

  static ThemeData get lightTheme {
    return ThemeData(
      brightness: Brightness.light,
      useMaterial3: true,
      visualDensity: VisualDensity.standard,
      materialTapTargetSize: MaterialTapTargetSize.padded,
      focusColor: const Color(0xFFE4EBF3),
      hoverColor: const Color(0xFFE9EEF4),
      disabledColor: const Color(0xFF526174),
      iconButtonTheme: _iconButton(
          const Color(0xFF1A283B),
          const Color(0xFF1A283B),
          const Color(0xFF526174),
          const Color(0xFFE9EEF4)),
      listTileTheme: _listTile(const Color(0xFF1A283B), const Color(0xFF526174),
          const Color(0xFFE4EBF3)),
      expansionTileTheme: _expansionTile,
      primaryColor: const Color(0xFF1A283B),
      scaffoldBackgroundColor: const Color(0xFFF2EFE9),
      cardColor: Colors.white,
      canvasColor: const Color(0xFFFAF8F3),
      dividerColor: const Color(0xFFD8DEE6),
      colorScheme: const ColorScheme.light(
        primary: Color(0xFF1A283B),
        onPrimary: Colors.white,
        secondary: Color(0xFF2C3E50),
        onSecondary: Colors.white,
        surface: Colors.white,
        onSurface: Color(0xFF1A283B),
        error: Color(0xFF8A2C2C),
        onError: Colors.white,
        surfaceContainerLow: Color(0xFFF7F5F0),
        surfaceContainer: Colors.white,
        surfaceContainerHigh: Color(0xFFEDE9E0),
      ),
      textTheme: _textTheme(const Color(0xFF1A283B), const Color(0xFF526174),
          dark: false),
      elevatedButtonTheme: _elevated(
          const Color(0xFF1A283B),
          Colors.white,
          const Color(0xFFEDE9E0),
          const Color(0xFF526174),
          const Color(0xFFE9EEF4),
          const Color(0xFF1A283B)),
      outlinedButtonTheme: _outlined(
          const Color(0xFF1A283B),
          const Color(0xFFB9C4D2),
          const Color(0xFF526174),
          const Color(0xFFE9EEF4),
          const Color(0xFF1A283B)),
      textButtonTheme: _textButton(
          const Color(0xFF1A283B),
          const Color(0xFF526174),
          const Color(0xFFE9EEF4),
          const Color(0xFF1A283B)),
      chipTheme: const ChipThemeData(
        backgroundColor: Color(0xFFF7F5F0),
        selectedColor: Color(0xFFE4EBF3),
        // Selected chip bg is pale: label/check must stay dark, not white.
        labelStyle: TextStyle(
            color: Color(0xFF1A283B), fontSize: AppTypography.metadataSize),
        secondaryLabelStyle: TextStyle(
            color: Color(0xFF1A283B), fontSize: AppTypography.metadataSize),
        checkmarkColor: Color(0xFF1A283B),
        side: BorderSide(color: Color(0xFFD8DEE6)),
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(6))),
      ),
      snackBarTheme: const SnackBarThemeData(
        backgroundColor: Color(0xFF1A283B),
        contentTextStyle: TextStyle(color: Colors.white, fontSize: 13),
        actionTextColor: Color(0xFF90CDF4),
      ),
      cardTheme: const CardThemeData(
        color: Colors.white,
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(6)),
          // Softer/thinner than the divider colour: cards nested
          // inside cards should read as surfaces, not outlines.
          side: BorderSide(color: Color(0xFFE6E0D2), width: 0.75),
        ),
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: Color(0xFFFAF8F3),
        foregroundColor: Color(0xFF1A283B),
        elevation: 0,
        titleTextStyle: TextStyle(
            fontFamily: 'Georgia',
            fontSize: 17,
            fontWeight: FontWeight.bold,
            color: Color(0xFF1A283B)),
        shape: Border(bottom: BorderSide(color: Color(0xFFD8DEE6))),
      ),
      bottomSheetTheme: const BottomSheetThemeData(
        backgroundColor: Colors.white,
        modalBackgroundColor: Colors.white,
        surfaceTintColor: Colors.transparent,
      ),
      dialogTheme: const DialogThemeData(
        backgroundColor: Colors.white,
        surfaceTintColor: Colors.transparent,
        titleTextStyle: TextStyle(
          color: Color(0xFF1A283B),
          fontSize: 18,
          fontWeight: FontWeight.bold,
        ),
        contentTextStyle: TextStyle(
          color: Color(0xFF526174),
          fontSize: 13.5,
          height: 1.45,
        ),
      ),
      popupMenuTheme: const PopupMenuThemeData(
        color: Colors.white,
        surfaceTintColor: Colors.transparent,
        textStyle: TextStyle(color: Color(0xFF1A283B), fontSize: 13),
      ),
      dividerTheme: const DividerThemeData(
        color: Color(0xFFE0DACE),
        thickness: 0.75,
      ),
      iconTheme: const IconThemeData(size: 20, color: Color(0xFF526174)),
      tooltipTheme: const TooltipThemeData(
        textStyle: TextStyle(
            color: Colors.white,
            fontSize: AppTypography.metadataSize,
            height: 1.35),
        decoration: BoxDecoration(
          color: Color(0xFF1A283B),
          borderRadius: BorderRadius.all(Radius.circular(6)),
        ),
        padding: EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      ),
      dataTableTheme: const DataTableThemeData(
        headingTextStyle: TextStyle(
            color: Color(0xFF1A283B),
            fontSize: AppTypography.metadataSize,
            fontWeight: FontWeight.w700),
        dataTextStyle: TextStyle(color: Color(0xFF1A283B), fontSize: 13),
        dividerThickness: 0.75,
      ),
      tabBarTheme: const TabBarThemeData(
        labelStyle: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
        unselectedLabelStyle: TextStyle(fontSize: 13),
      ),
      navigationRailTheme: const NavigationRailThemeData(
        selectedIconTheme: IconThemeData(size: 20, color: Color(0xFF1A283B)),
        unselectedIconTheme: IconThemeData(size: 20, color: Color(0xFF526174)),
        selectedLabelTextStyle: TextStyle(
            fontSize: AppTypography.chartLabelSize,
            fontWeight: FontWeight.w700),
        unselectedLabelTextStyle:
            TextStyle(fontSize: AppTypography.chartLabelSize),
      ),
      navigationDrawerTheme: const NavigationDrawerThemeData(
        iconTheme: WidgetStatePropertyAll(
            IconThemeData(size: 20, color: Color(0xFF526174))),
        labelTextStyle: WidgetStatePropertyAll(
            TextStyle(fontSize: 13.5, fontWeight: FontWeight.w500)),
      ),
      inputDecorationTheme: InputDecorationTheme(
        fillColor: const Color(0xFFF7F5F0),
        filled: true,
        labelStyle: const TextStyle(color: Color(0xFF526174), fontSize: 13),
        hintStyle: const TextStyle(color: Color(0xFF526174), fontSize: 13),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: Color(0xFFD8DEE6)),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: Color(0xFFD8DEE6)),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: Color(0xFF1A283B), width: 1.5),
        ),
      ),
    );
  }

  static ThemeData get darkTheme {
    return ThemeData(
      brightness: Brightness.dark,
      useMaterial3: true,
      visualDensity: VisualDensity.standard,
      materialTapTargetSize: MaterialTapTargetSize.padded,
      focusColor: const Color(0xFF243A56),
      hoverColor: const Color(0xFF1D2D42),
      disabledColor: const Color(0xFFA8B8CC),
      iconButtonTheme: _iconButton(const Color(0xFF60A5FA), Colors.white,
          const Color(0xFFA8B8CC), const Color(0xFF1D2D42)),
      listTileTheme: _listTile(
          Colors.white, const Color(0xFFA8B8CC), const Color(0xFF243A56)),
      expansionTileTheme: _expansionTile,
      primaryColor: const Color(0xFF4A6B82),
      scaffoldBackgroundColor: const Color(0xFF0D1521),
      cardColor: const Color(0xFF162335),
      canvasColor: const Color(0xFF162335),
      dividerColor: const Color(0xFF24364C),
      colorScheme: const ColorScheme.dark(
        primary: Color(0xFF60A5FA),
        secondary: Color(0xFFA8B8CC),
        surface: Color(0xFF162335),
        error: Color(0xFFFEB2B2),
        onPrimary: Color(0xFF0B1F3A),
        onSecondary: Color(0xFF0D1521),
        onSurface: Colors.white,
        onError: Color(0xFF3D1B1B),
        surfaceContainerLow: Color(0xFF111C2B),
        surfaceContainer: Color(0xFF162335),
        surfaceContainerHigh: Color(0xFF1D2D42),
      ),
      textTheme: _textTheme(Colors.white, const Color(0xFFA8B8CC), dark: true),
      elevatedButtonTheme: _elevated(
          const Color(0xFF2563EB),
          Colors.white,
          const Color(0xFF1D2D42),
          const Color(0xFFA8B8CC),
          const Color(0xFF1D2D42),
          const Color(0xFF60A5FA)),
      outlinedButtonTheme: _outlined(
          Colors.white,
          const Color(0xFF2C405A),
          const Color(0xFFA8B8CC),
          const Color(0xFF1D2D42),
          const Color(0xFF60A5FA)),
      textButtonTheme: _textButton(
          const Color(0xFF60A5FA),
          const Color(0xFFA8B8CC),
          const Color(0xFF1D2D42),
          const Color(0xFF60A5FA)),
      chipTheme: const ChipThemeData(
        backgroundColor: Color(0xFF1D2D42),
        selectedColor: Color(0xFF243A56),
        labelStyle: TextStyle(
            color: Colors.white, fontSize: AppTypography.metadataSize),
        secondaryLabelStyle: TextStyle(
            color: Colors.white, fontSize: AppTypography.metadataSize),
        checkmarkColor: Colors.white,
        side: BorderSide(color: Color(0xFF2C405A)),
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.all(Radius.circular(6))),
      ),
      snackBarTheme: const SnackBarThemeData(
        backgroundColor: Color(0xFF243A56),
        contentTextStyle: TextStyle(color: Colors.white, fontSize: 13),
        actionTextColor: Color(0xFF90CDF4),
      ),
      cardTheme: const CardThemeData(
        color: Color(0xFF162335),
        elevation: 0,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.all(Radius.circular(6)),
          side: BorderSide(color: Color(0xFF22364E), width: 0.75),
        ),
      ),
      appBarTheme: const AppBarTheme(
        backgroundColor: Color(0xFF111C2B),
        foregroundColor: Colors.white,
        elevation: 0,
        titleTextStyle: TextStyle(
            fontFamily: 'Georgia',
            fontSize: 17,
            fontWeight: FontWeight.bold,
            color: Colors.white),
        shape: Border(bottom: BorderSide(color: Color(0xFF24364C))),
      ),
      bottomSheetTheme: const BottomSheetThemeData(
        backgroundColor: Color(0xFF1A293D),
        modalBackgroundColor: Color(0xFF1A293D),
        surfaceTintColor: Colors.transparent,
      ),
      dialogTheme: const DialogThemeData(
        backgroundColor: Color(0xFF1A293D),
        surfaceTintColor: Colors.transparent,
        titleTextStyle: TextStyle(
          color: Colors.white,
          fontSize: 18,
          fontWeight: FontWeight.bold,
        ),
        contentTextStyle: TextStyle(
          color: Color(0xFFB9C4D2),
          fontSize: 13.5,
          height: 1.45,
        ),
      ),
      popupMenuTheme: const PopupMenuThemeData(
        color: Color(0xFF1A293D),
        surfaceTintColor: Colors.transparent,
        textStyle: TextStyle(color: Colors.white, fontSize: 13),
      ),
      dividerTheme: const DividerThemeData(
        color: Color(0xFF1E3049),
        thickness: 0.75,
      ),
      iconTheme: const IconThemeData(size: 20, color: Color(0xFFA8B8CC)),
      tooltipTheme: const TooltipThemeData(
        textStyle: TextStyle(
            color: Colors.white,
            fontSize: AppTypography.metadataSize,
            height: 1.35),
        decoration: BoxDecoration(
          color: Color(0xFF243A56),
          borderRadius: BorderRadius.all(Radius.circular(6)),
        ),
        padding: EdgeInsets.symmetric(horizontal: 10, vertical: 6),
      ),
      dataTableTheme: const DataTableThemeData(
        headingTextStyle: TextStyle(
            color: Colors.white,
            fontSize: AppTypography.metadataSize,
            fontWeight: FontWeight.w700),
        dataTextStyle: TextStyle(color: Colors.white, fontSize: 13),
        dividerThickness: 0.75,
      ),
      tabBarTheme: const TabBarThemeData(
        labelStyle: TextStyle(fontSize: 13, fontWeight: FontWeight.w600),
        unselectedLabelStyle: TextStyle(fontSize: 13),
      ),
      navigationRailTheme: const NavigationRailThemeData(
        selectedIconTheme: IconThemeData(size: 20, color: Color(0xFF60A5FA)),
        unselectedIconTheme: IconThemeData(size: 20, color: Color(0xFFA8B8CC)),
        selectedLabelTextStyle: TextStyle(
            fontSize: AppTypography.chartLabelSize,
            fontWeight: FontWeight.w700),
        unselectedLabelTextStyle:
            TextStyle(fontSize: AppTypography.chartLabelSize),
      ),
      navigationDrawerTheme: const NavigationDrawerThemeData(
        iconTheme: WidgetStatePropertyAll(
            IconThemeData(size: 20, color: Color(0xFFA8B8CC))),
        labelTextStyle: WidgetStatePropertyAll(
            TextStyle(fontSize: 13.5, fontWeight: FontWeight.w500)),
      ),
      inputDecorationTheme: InputDecorationTheme(
        fillColor: const Color(0xFF111C2B),
        filled: true,
        labelStyle: const TextStyle(color: Color(0xFFA8B8CC), fontSize: 13),
        hintStyle: const TextStyle(color: Color(0xFFA8B8CC), fontSize: 13),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: Color(0xFF2C405A)),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: Color(0xFF2C405A)),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: const BorderSide(color: Color(0xFF60A5FA), width: 1.5),
        ),
      ),
    );
  }
}
