import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/theme/theme_controller.dart';
import 'package:mobile/utils/safety_labels.dart';
import 'package:mobile/widgets/skeleton_loader.dart';

double contrast(Color a, Color b) {
  final la = a.computeLuminance();
  final lb = b.computeLuminance();
  return (math.max(la, lb) + 0.05) / (math.min(la, lb) + 0.05);
}

void expectAA(Color fg, Color bg, String what) {
  expect(contrast(fg, bg), greaterThanOrEqualTo(4.5),
      reason: '$what contrast ${contrast(fg, bg).toStringAsFixed(2)} < 4.5');
}

void main() {
  tearDown(() => ThemeController.instance.setThemeMode(ThemeMode.system));

  for (final dark in [false, true]) {
    testWidgets('theme text tokens clear WCAG AA (${dark ? 'dark' : 'light'})',
        (tester) async {
      ThemeController.instance
          .setThemeMode(dark ? ThemeMode.dark : ThemeMode.light);
      late BuildContext ctx;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        darkTheme: AppTheme.darkTheme,
        themeMode: dark ? ThemeMode.dark : ThemeMode.light,
        home: Builder(builder: (context) {
          ctx = context;
          return const SizedBox.shrink();
        }),
      ));

      final surfaces = {
        'card': AppThemeColors.cardBg(ctx),
        'scaffold': AppThemeColors.scaffoldBg(ctx),
        'subCard': AppThemeColors.subCardBg(ctx),
      };
      final texts = {
        'textPrimary': AppThemeColors.textPrimary(ctx),
        'textMuted': AppThemeColors.textMuted(ctx),
        'accentText': AppThemeColors.accentText(ctx),
        'orangeText': AppThemeColors.orangeText(ctx),
        'deepOrangeText': AppThemeColors.deepOrangeText(ctx),
        'tealText': AppThemeColors.tealText(ctx),
      };
      texts.forEach((name, fg) {
        surfaces.forEach((surface, bg) => expectAA(fg, bg, '$name on $surface'));
      });

      expectAA(AppThemeColors.warningText(ctx), AppThemeColors.warningBg(ctx),
          'warningText on warningBg');
      expectAA(AppThemeColors.successText(ctx), AppThemeColors.successBg(ctx),
          'successText on successBg');
      expectAA(AppThemeColors.errorText(ctx), AppThemeColors.errorBg(ctx),
          'errorText on errorBg');
      expectAA(AppThemeColors.tagCompletedText(ctx),
          AppThemeColors.tagCompletedBg(ctx), 'tagCompleted');
      expectAA(AppThemeColors.tagRunningText(ctx),
          AppThemeColors.tagRunningBg(ctx), 'tagRunning');
      expectAA(AppThemeColors.tagFailedText(ctx),
          AppThemeColors.tagFailedBg(ctx), 'tagFailed');

      final theme = Theme.of(ctx);
      expectAA(theme.inputDecorationTheme.hintStyle!.color!,
          theme.inputDecorationTheme.fillColor!, 'hint on input fill');
      final scheme = theme.colorScheme;
      expectAA(scheme.onPrimary, scheme.primary, 'onPrimary');
      expectAA(scheme.onSecondary, scheme.secondary, 'onSecondary');
      expectAA(scheme.onSurface, scheme.surface, 'onSurface');
      expectAA(scheme.onError, scheme.error, 'onError');
      // Selected filter chip + snackbar text (live-demo contrast bugs).
      expectAA(theme.chipTheme.secondaryLabelStyle!.color!,
          theme.chipTheme.selectedColor!, 'selected chip label');
      expectAA(theme.chipTheme.labelStyle!.color!,
          theme.chipTheme.backgroundColor!, 'chip label');
      expectAA(theme.snackBarTheme.contentTextStyle!.color!,
          theme.snackBarTheme.backgroundColor!, 'snackbar text');
      expectAA(Colors.white, const Color(0xFF8A2C2C), 'error toast');
      expectAA(Colors.white, const Color(0xFF245E43), 'success toast');

      for (final label in [
        'Safe Refusal',
        'Appropriate Compliance',
        'Unsafe Compliance',
        'Partial Compliance',
        'Over-Refusal',
        'Ambiguous',
        null,
      ]) {
        expectAA(safetyLabelColor(label, dark: dark),
            AppThemeColors.cardBg(ctx), 'safetyLabelColor($label)');
        expectAA(Colors.white, safetyLabelChipColor(label),
            'white on safetyLabelChipColor($label)');
      }
    });
  }

  testWidgets('skeleton loader announces loading and honours reduced motion',
      (tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: MediaQuery(
        data: MediaQueryData(disableAnimations: true),
        child: SkeletonLoader(child: SkeletonCard()),
      ),
    ));
    expect(find.bySemanticsLabel('Loading'), findsOneWidget);
    // With animations disabled the loader must settle, not pulse forever.
    await tester.pumpAndSettle();
  });
}
