// Slice 15 (Slice C): nav grouping, single-line sidebar wordmark,
// instant theme switch, selected/hover/focus/disabled contrast in
// both themes, and responsive sidebar widths.
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/main.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/theme/theme_controller.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';
import 'package:mobile/widgets/parallax_logo.dart';

double _contrast(Color a, Color b) {
  final la = a.computeLuminance();
  final lb = b.computeLuminance();
  return (math.max(la, lb) + 0.05) / (math.min(la, lb) + 0.05);
}

void _expectAA(Color fg, Color bg, String what) {
  expect(_contrast(fg, bg), greaterThanOrEqualTo(4.5),
      reason: '$what contrast ${_contrast(fg, bg).toStringAsFixed(2)} < 4.5');
}

MaterialPageRoute<void> _page(String name) => MaterialPageRoute<void>(
      settings: RouteSettings(name: name),
      builder: (_) => const SizedBox.shrink(),
    );

void _setViewport(WidgetTester tester, double width) {
  tester.view.physicalSize = Size(width, 1000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> _pumpShell(
  WidgetTester tester, {
  required double width,
  bool dark = false,
  double textScale = 1.0,
}) async {
  PublicDemoConfig.debugOverride = false;
  ThemeController.instance
      .setThemeMode(dark ? ThemeMode.dark : ThemeMode.light);
  _setViewport(tester, width);
  final tracker = AppRouteTracker();
  addTearDown(tracker.dispose);
  tracker.didPush(_page('/'), null);
  await tester.pumpWidget(
    MaterialApp(
      theme: AppTheme.lightTheme,
      darkTheme: AppTheme.darkTheme,
      themeMode: dark ? ThemeMode.dark : ThemeMode.light,
      themeAnimationDuration: Duration.zero,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(context)
            .copyWith(textScaler: TextScaler.linear(textScale)),
        child: child!,
      ),
      home: Scaffold(
        body: DesktopSidebarShell(
          tracker: tracker,
          onDestinationSelected: (_) {},
          onHelpRequested: () {},
          child: const Center(child: Text('page content')),
        ),
      ),
    ),
  );
  await tester.pump();
}

void main() {
  tearDown(() {
    PublicDemoConfig.debugOverride = null;
    ThemeController.instance.setThemeMode(ThemeMode.system);
  });

  group('nav grouping', () {
    test(
        'Research / Experimentation / Governance / Offline demo, '
        'contiguous, in order', () {
      PublicDemoConfig.debugOverride = false;
      final destinations = sidebarDestinations();
      expect(destinations.map((d) => d.group).toList(), [
        'Research',
        'Research',
        'Research',
        'Experimentation',
        'Experimentation',
        'Experimentation',
        'Governance',
        'Offline demo',
      ]);
      // No group reappears after the next one starts.
      final seen = <String>{};
      String? previous;
      for (final d in destinations) {
        if (d.group != previous) {
          expect(seen.add(d.group), isTrue, reason: '${d.group} split');
          previous = d.group;
        }
      }
    });

    testWidgets('group headers render once each, top to bottom',
        (tester) async {
      await _pumpShell(tester, width: 1280);
      final tops = <double>[];
      for (final group in ['RESEARCH', 'EXPERIMENTATION', 'GOVERNANCE']) {
        expect(find.text(group), findsOneWidget, reason: group);
        tops.add(tester.getTopLeft(find.text(group)).dy);
      }
      expect(tops, orderedEquals([...tops]..sort()));
    });
  });

  group('sidebar branding', () {
    for (final width in [1024.0, 1280.0]) {
      testWidgets('single-line wordmark, no duplicate/hamburger ($width)',
          (tester) async {
        await _pumpShell(tester, width: width);
        final sidebar = find.byType(DesktopSidebar);
        expect(sidebar, findsOneWidget);
        // One logo, one wordmark; the footer no longer repeats the name.
        expect(
            find.descendant(of: sidebar, matching: find.byType(ParallaxLogo)),
            findsOneWidget);
        expect(
            find.descendant(of: sidebar, matching: find.text('Parallax-Eval')),
            findsOneWidget);
        expect(
            find.descendant(
                of: sidebar,
                matching: find.textContaining('Parallax-Eval app')),
            findsNothing);
        // Expanded sidebar is the navigation: collapse chevron only,
        // no redundant hamburger.
        expect(find.descendant(of: sidebar, matching: find.byIcon(Icons.menu)),
            findsNothing);
        expect(find.byTooltip('Collapse navigation'), findsOneWidget);

        final wordmark = tester.widget<Text>(find.text('Parallax-Eval'));
        expect(wordmark.maxLines, 1);
        expect(wordmark.softWrap, isFalse);
        // Rendered on one line (22px * 1.15 height, not two lines).
        // Measure the FittedBox: getSize(Text) is pre-scale intrinsic.
        final fitted = find.ancestor(
            of: find.text('Parallax-Eval'), matching: find.byType(FittedBox));
        expect(tester.getSize(fitted).height, lessThanOrEqualTo(26));

        // Subtitle sits full-width below the wordmark, not squeezed
        // beside the logo/collapse button.
        final subtitle = find.text('Cross-lingual AI safety benchmark');
        expect(subtitle, findsOneWidget);
        expect(tester.getTopLeft(subtitle).dy,
            greaterThan(tester.getBottomLeft(find.text('Parallax-Eval')).dy));
        expect(tester.getSize(subtitle).width, greaterThan(180));
        expect(tester.takeException(), isNull);
      });
    }

    testWidgets('wordmark stays one line at 2x text scale', (tester) async {
      await _pumpShell(tester, width: 1024, textScale: 2.0);
      final size = tester.getSize(find.ancestor(
          of: find.text('Parallax-Eval'), matching: find.byType(FittedBox)));
      expect(size.height, lessThanOrEqualTo(52));
      expect(size.width, lessThanOrEqualTo(DesktopSidebarShell.sidebarWidth));
      expect(tester.takeException(), isNull);
    });
  });

  group('responsive sidebar widths', () {
    testWidgets('none <768, rail 768-1023, full >=1024', (tester) async {
      await _pumpShell(tester, width: 767);
      expect(find.byType(DesktopSidebar), findsNothing);
      expect(find.byType(CollapsedSidebarRail), findsNothing);
      expect(find.text('page content'), findsOneWidget);

      for (final width in [768.0, 1023.0]) {
        await _pumpShell(tester, width: width);
        expect(find.byType(CollapsedSidebarRail), findsOneWidget,
            reason: '$width');
        expect(find.byType(DesktopSidebar), findsNothing, reason: '$width');
        expect(tester.getSize(find.byType(CollapsedSidebarRail)).width,
            DesktopSidebarShell.railWidth);
      }

      for (final width in [1024.0, 1440.0]) {
        await _pumpShell(tester, width: width);
        expect(find.byType(DesktopSidebar), findsOneWidget, reason: '$width');
        expect(find.byType(CollapsedSidebarRail), findsNothing,
            reason: '$width');
        expect(tester.getSize(find.byType(DesktopSidebar)).width,
            DesktopSidebarShell.sidebarWidth);
      }
    });

    testWidgets('collapse to rail and expand back at desktop width',
        (tester) async {
      await _pumpShell(tester, width: 1280);
      await tester.tap(find.byTooltip('Collapse navigation'));
      await tester.pump();
      expect(find.byType(CollapsedSidebarRail), findsOneWidget);
      expect(tester.getSize(find.byType(CollapsedSidebarRail)).width,
          DesktopSidebarShell.railWidth);
      await tester.tap(find.byTooltip('Expand navigation'));
      await tester.pump();
      expect(find.byType(DesktopSidebar), findsOneWidget);
    });
  });

  group('theme state contrast', () {
    for (final dark in [false, true]) {
      testWidgets(
          'selected/hover/focus/disabled AA (${dark ? 'dark' : 'light'})',
          (tester) async {
        await _pumpShell(tester, width: 1280, dark: dark);
        final ctx = tester.element(find.byType(DesktopSidebar));
        final theme = Theme.of(ctx);
        expect(theme.brightness, dark ? Brightness.dark : Brightness.light);

        final stateBgs = {
          'drawer': AppThemeColors.drawerBg(ctx),
          'selected': AppThemeColors.selectedTileBg(ctx),
          'hover': AppThemeColors.hoverTileBg(ctx),
          'focus': theme.focusColor,
          'disabled': AppThemeColors.disabledBg(ctx),
        };
        final stateFgs = {
          'textPrimary': AppThemeColors.textPrimary(ctx),
          'textMuted': AppThemeColors.textMuted(ctx),
          'disabledFg': AppThemeColors.disabledFg(ctx),
        };
        stateFgs.forEach((fgName, fg) {
          stateBgs
              .forEach((bgName, bg) => _expectAA(fg, bg, '$fgName on $bgName'));
        });
        // Selected icon (accent primary) on the selected wash.
        _expectAA(theme.colorScheme.primary, AppThemeColors.selectedTileBg(ctx),
            'selected icon');

        // Theme-level state colours are the same opaque tokens.
        expect(theme.hoverColor, AppThemeColors.hoverTileBg(ctx));
        expect(theme.focusColor, AppThemeColors.selectedTileBg(ctx));
        expect(theme.disabledColor, AppThemeColors.disabledFg(ctx));
        expect(
            theme.listTileTheme.selectedColor, AppThemeColors.textPrimary(ctx));
        expect(theme.listTileTheme.selectedTileColor,
            AppThemeColors.selectedTileBg(ctx));

        // Buttons: disabled label/surface and hover/focus overlay.
        final elevated = theme.elevatedButtonTheme.style!;
        _expectAA(
            elevated.foregroundColor!.resolve({WidgetState.disabled})!,
            elevated.backgroundColor!.resolve({WidgetState.disabled})!,
            'disabled elevated');
        for (final style in [
          theme.outlinedButtonTheme.style!,
          theme.textButtonTheme.style!,
        ]) {
          _expectAA(style.foregroundColor!.resolve({WidgetState.disabled})!,
              AppThemeColors.drawerBg(ctx), 'disabled button label');
        }
        for (final style in [
          elevated,
          theme.outlinedButtonTheme.style!,
          theme.textButtonTheme.style!,
          theme.iconButtonTheme.style!,
        ]) {
          for (final state in [WidgetState.hovered, WidgetState.focused]) {
            final overlay = style.overlayColor!.resolve({state})!;
            _expectAA(AppThemeColors.textPrimary(ctx), overlay,
                'textPrimary on $state overlay');
            _expectAA(AppThemeColors.textMuted(ctx), overlay,
                'textMuted on $state overlay');
          }
        }
        _expectAA(
            theme.iconButtonTheme.style!.foregroundColor!
                .resolve({WidgetState.disabled})!,
            AppThemeColors.drawerBg(ctx),
            'disabled icon button');

        // The selected nav tile itself carries the state colours.
        final tile = tester.widget<ListTile>(find.ancestor(
            of: find.text('Overview'), matching: find.byType(ListTile)));
        expect(tile.selected, isTrue);
        expect(tile.selectedTileColor, AppThemeColors.selectedTileBg(ctx));
        expect(tile.hoverColor, AppThemeColors.hoverTileBg(ctx));
        expect(tile.focusColor, AppThemeColors.selectedTileBg(ctx));
      });
    }

    testWidgets('disabled sidebar tiles keep readable labels', (tester) async {
      PublicDemoConfig.debugOverride = false;
      _setViewport(tester, 1280);
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: SizedBox(
            width: DesktopSidebarShell.sidebarWidth,
            child: DesktopSidebar(
              currentRouteName: '/',
              enabled: false,
              onDestinationSelected: (_) {},
            ),
          ),
        ),
      ));
      await tester.pump();
      final ctx = tester.element(find.byType(DesktopSidebar));
      final title = tester.widget<Text>(find.text('Overview'));
      expect(title.style!.color, AppThemeColors.disabledFg(ctx));
      _expectAA(title.style!.color!, AppThemeColors.drawerBg(ctx),
          'disabled tile title');
      final tile = tester.widget<ListTile>(find.ancestor(
          of: find.text('Overview'), matching: find.byType(ListTile)));
      expect(tile.enabled, isFalse);
      expect(tile.onTap, isNotNull); // ListTile ignores tap while disabled.
    });
  });

  group('dark transition', () {
    test('main applies theme instantly (no AnimatedTheme lerp)', () {
      final main = File('lib/main.dart').readAsStringSync();
      expect(main, contains('themeAnimationDuration: Duration.zero'));
    });

    testWidgets('toggle is dark on the very next frame', (tester) async {
      PublicDemoConfig.debugOverride = false;
      ThemeController.instance.setThemeMode(ThemeMode.light);
      _setViewport(tester, 1280);
      await tester.pumpWidget(const ParallaxEvalApp());
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      final app = tester.widget<MaterialApp>(find.byType(MaterialApp));
      expect(app.themeAnimationDuration, Duration.zero);
      expect(Theme.of(tester.element(find.byType(DesktopSidebar))).brightness,
          Brightness.light);

      ThemeController.instance.toggleTheme();
      await tester.pump(); // One frame, no 200ms animation window.
      final ctx = tester.element(find.byType(DesktopSidebar));
      expect(Theme.of(ctx).brightness, Brightness.dark);
      expect(Theme.of(ctx).scaffoldBackgroundColor,
          AppTheme.darkTheme.scaffoldBackgroundColor);
      // Custom tokens agree with the Theme in the same frame, so no
      // white-on-light (or dark-on-dark) flash frame exists.
      expect(AppThemeColors.isDark(ctx), isTrue);
      _expectAA(AppThemeColors.textPrimary(ctx), AppThemeColors.drawerBg(ctx),
          'post-toggle sidebar text');
    });
  });
}
