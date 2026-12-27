import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/parallax_logo.dart';
import 'package:mobile/widgets/public_demo_banner.dart';

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  for (final dark in [false, true]) {
    test('shared type/button scale (${dark ? 'dark' : 'light'})', () {
      final theme = dark ? AppTheme.darkTheme : AppTheme.lightTheme;
      expect(theme.textTheme.headlineSmall?.fontSize, 22);
      expect(theme.textTheme.titleLarge?.fontSize, 18);
      expect(theme.textTheme.bodyMedium?.fontSize, 13);
      // Intentional metadata/caption floor (app_theme.dart): 13,
      // raised from 12.5 in slice 13; labelSmall keeps the 12.5
      // chart-label floor, raised from 12.
      expect(theme.textTheme.bodySmall?.fontSize, 13);
      expect(theme.textTheme.labelSmall?.fontSize, 12.5);

      final elevated = theme.elevatedButtonTheme.style!;
      expect(elevated.minimumSize?.resolve({})?.height, 48);
      final shape = elevated.shape?.resolve({}) as RoundedRectangleBorder;
      expect(shape.borderRadius, BorderRadius.circular(6));

      final outlined = theme.outlinedButtonTheme.style!;
      expect(outlined.minimumSize?.resolve({})?.height, 48);
      final text = theme.textButtonTheme.style!;
      expect(text.minimumSize?.resolve({})?.height, 48);
    });
  }

  test('layered background palette', () {
    final light = AppTheme.lightTheme;
    expect(light.scaffoldBackgroundColor, const Color(0xFFF2EFE9));
    expect(light.cardColor, Colors.white);
    expect(light.colorScheme.surfaceContainerLow, const Color(0xFFF7F5F0));
    expect(light.appBarTheme.backgroundColor, const Color(0xFFFAF8F3));
    expect(light.dividerColor, const Color(0xFFD8DEE6));

    final dark = AppTheme.darkTheme;
    expect(dark.scaffoldBackgroundColor, const Color(0xFF0D1521));
    expect(dark.cardColor, const Color(0xFF162335));
    expect(dark.colorScheme.surfaceContainerHigh, const Color(0xFF1D2D42));
    expect(dark.dialogTheme.backgroundColor, const Color(0xFF1A293D));
    expect(dark.dividerColor, const Color(0xFF24364C));
    // Layers lighten as they rise: scaffold < card < elevated.
    expect(dark.scaffoldBackgroundColor.computeLuminance(),
        lessThan(dark.cardColor.computeLuminance()));
    expect(dark.cardColor.computeLuminance(),
        lessThan(dark.dialogTheme.backgroundColor!.computeLuminance()));
  });

  testWidgets('demo banner uses warning tokens in both brightnesses',
      (tester) async {
    PublicDemoConfig.debugOverride = true;
    for (final dark in [false, true]) {
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        darkTheme: AppTheme.darkTheme,
        themeMode: dark ? ThemeMode.dark : ThemeMode.light,
        home: const Scaffold(body: PublicDemoBanner()),
      ));
      // Visible text is the concise indicator; the full disclaimer
      // is the tooltip / screen-reader label.
      expect(find.text(PublicDemoBanner.visibleText), findsOneWidget);
      expect(
          find.bySemanticsLabel(PublicDemoConfig.bannerText), findsOneWidget);
      final material = tester.widget<Material>(find
          .ancestor(
              of: find.text(PublicDemoBanner.visibleText),
              matching: find.byType(Material))
          .first);
      final ctx = tester.element(find.text(PublicDemoBanner.visibleText));
      expect(material.color, AppThemeColors.warningBg(ctx));
    }
  });

  testWidgets('logo renders in both brightnesses', (tester) async {
    final semantics = tester.ensureSemantics();
    for (final dark in [false, true]) {
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        darkTheme: AppTheme.darkTheme,
        themeMode: dark ? ThemeMode.dark : ThemeMode.light,
        home: const Scaffold(
          body: Center(child: ParallaxLogo(size: 48)),
        ),
      ));
      expect(find.byType(ParallaxLogo), findsOneWidget);
      expect(find.bySemanticsLabel('Parallax-Eval logo'), findsOneWidget);
      expect(tester.getSize(find.byType(ParallaxLogo)),
          const Size(48 * 138 / 103, 48));
    }
    semantics.dispose();
  });
}
