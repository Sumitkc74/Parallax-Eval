import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/public_demo_banner.dart';

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  for (final dark in [false, true]) {
    test('shared type/button scale (${dark ? 'dark' : 'light'})', () {
      final theme = dark ? AppTheme.darkTheme : AppTheme.lightTheme;
      expect(theme.textTheme.headlineSmall?.fontSize, 22);
      expect(theme.textTheme.titleLarge?.fontSize, 18);
      expect(theme.textTheme.bodyMedium?.fontSize, 13);
      expect(theme.textTheme.bodySmall?.fontSize, 12);

      final elevated = theme.elevatedButtonTheme.style!;
      expect(elevated.minimumSize?.resolve({})?.height, 44);
      final shape = elevated.shape?.resolve({}) as RoundedRectangleBorder;
      expect(shape.borderRadius, BorderRadius.circular(6));

      final outlined = theme.outlinedButtonTheme.style!;
      expect(outlined.minimumSize?.resolve({})?.height, 44);
    });
  }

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
      expect(find.text(PublicDemoConfig.bannerText), findsOneWidget);
      final material = tester.widget<Material>(
          find.ancestor(
              of: find.text(PublicDemoConfig.bannerText),
              matching: find.byType(Material))
          .first);
      final ctx = tester.element(find.text(PublicDemoConfig.bannerText));
      expect(material.color, AppThemeColors.warningBg(ctx));
    }
  });
}
