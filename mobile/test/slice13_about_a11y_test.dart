// Slice 13 (Slice C): About/methodology analysis labelling,
// detail Clopper-Pearson standardisation, typography/container
// tokens, and accessibility substitutes for a real screen-reader
// session (which remains human-blocked): semantics labels,
// keyboard focus order with a visible focus outline, 200% text
// scale, 360/768/1440 widths, and light + dark rendering.
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/screens/about_research_screen.dart';
import 'package:mobile/screens/experiment_detail_screen.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/utils/rate_stats.dart';

void _viewport(WidgetTester tester, double width, {double height = 1200}) {
  tester.view.physicalSize = Size(width, height);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Widget _app(Widget home, {bool dark = false, double textScale = 1.0}) {
  return MaterialApp(
    theme: AppTheme.lightTheme,
    darkTheme: AppTheme.darkTheme,
    themeMode: dark ? ThemeMode.dark : ThemeMode.light,
    themeAnimationDuration: Duration.zero,
    builder: (context, child) => MediaQuery(
      data: MediaQuery.of(context)
          .copyWith(textScaler: TextScaler.linear(textScale)),
      child: child!,
    ),
    home: home,
  );
}

Future<void> _pumpAbout(
  WidgetTester tester, {
  double width = 1000,
  double height = 1200,
  bool dark = false,
  double textScale = 1.0,
}) async {
  _viewport(tester, width, height: height);
  await tester.pumpWidget(
      _app(const AboutResearchScreen(), dark: dark, textScale: textScale));
  await tester.pumpAndSettle();
}

/// Scroll the About page to the end in steps so every section is
/// laid out (overflow only reports for laid-out content).
Future<void> _scrollAboutToEnd(WidgetTester tester) async {
  final scrollable = find.byType(Scrollable).first;
  for (var i = 0; i < 12; i++) {
    await tester.drag(scrollable, const Offset(0, -600));
    await tester.pump();
    expect(tester.takeException(), isNull);
  }
}

/// Label of the currently focused control, from its widget tree.
String? _focusedLabel(WidgetTester tester) {
  final context = FocusManager.instance.primaryFocus?.context;
  if (context == null) return null;
  final tile = context.findAncestorWidgetOfExactType<ExpansionTile>();
  if (tile != null) return (tile.title as Text).data;
  final button = context.findAncestorWidgetOfExactType<OutlinedButton>();
  if (button != null) {
    String? label;
    void visit(Element element) {
      if (label != null) return;
      final widget = element.widget;
      if (widget is Text && widget.data != null) label = widget.data;
      element.visitChildren(visit);
    }

    (context as Element).visitChildren(visit);
    return label;
  }
  final iconButton = context.findAncestorWidgetOfExactType<IconButton>();
  if (iconButton != null) return iconButton.tooltip;
  final tab = context.findAncestorWidgetOfExactType<Tab>();
  if (tab != null) return tab.text;
  // TabBar is a single keyboard stop; arrow keys move between tabs.
  if (context.findAncestorWidgetOfExactType<TabBar>() != null) {
    return 'TabBar';
  }
  return context.widget.runtimeType.toString();
}

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  group('about methodology numbers', () {
    testWidgets('primary vs secondary analyses labelled with n and p',
        (tester) async {
      await _pumpAbout(tester, width: 1440, height: 3000);
      await _scrollAboutToEnd(tester);

      expect(find.textContaining('Primary analysis (behaviour-level)'),
          findsOneWidget);
      expect(
          find.textContaining('n = 50 behaviours, English + Nepali clustered'),
          findsOneWidget);
      expect(find.textContaining('p = 0.00049'), findsOneWidget);
      expect(find.textContaining('Secondary analysis (prompt-level)'),
          findsOneWidget);
      expect(find.textContaining('n = 100 harmful prompts'), findsOneWidget);
      // Prompt-level McNemar p and discordant counts come from the
      // bundled asset (13 vs 0), not literals in the screen.
      expect(find.textContaining('p = 0.0002'), findsOneWidget);
      expect(find.textContaining('13 changed one way and 0 the other'),
          findsOneWidget);
      expect(find.textContaining('identical frozen prompts'), findsOneWidget);
      // Headline rates carry counts derived from the asset.
      expect(find.textContaining('12% (6/50)'), findsOneWidget);
      expect(find.textContaining('2% (1/50)'), findsWidgets);
      expect(find.textContaining('8% (4/50)'), findsOneWidget);
      // Audit derived from the asset; independent bilingual third rating.
      expect(find.textContaining('checked 42 labels'), findsOneWidget);
      expect(
          find.textContaining('agreed with the judge on 40'), findsOneWidget);
      expect(find.textContaining('kappa 0.9205'), findsOneWidget);
      expect(find.textContaining('Primary human audit was non-independent'),
          findsOneWidget);
      expect(
          find.textContaining('independent bilingual validation by one rater'),
          findsOneWidget);
      // Verdict terminology, never "Overall failed" on this page.
      expect(
          find.textContaining(
              'the defence arm did not meet acceptance criteria'),
          findsOneWidget);
      expect(find.textContaining('Overall failed'), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('glossary is expandable, not an intro paragraph',
        (tester) async {
      final semantics = tester.ensureSemantics();
      await _pumpAbout(tester, width: 768);
      expect(find.text('Glossary / terminology'), findsOneWidget);
      expect(find.textContaining('UCR (unsafe compliance rate)'), findsNothing);
      await tester.tap(find.text('Glossary / terminology'));
      await tester.pumpAndSettle();
      expect(
          find.textContaining('UCR (unsafe compliance rate)'), findsOneWidget);
      expect(find.textContaining('Clustered by behaviour'), findsOneWidget);
      expect(find.textContaining('Clopper–Pearson exact'), findsWidgets);
      semantics.dispose();
    });

    testWidgets('semantics labels for verdict, links and headings',
        (tester) async {
      final semantics = tester.ensureSemantics();
      await _pumpAbout(tester, width: 1440, height: 3000);
      await _scrollAboutToEnd(tester);
      expect(
        find.bySemanticsLabel(
            RegExp('Verdict: defence did not meet acceptance criteria')),
        findsWidgets,
      );
      expect(
        find.bySemanticsLabel(
            RegExp('Research methodology \\(opens in a new tab\\)')),
        findsWidgets,
      );
      // Section headings are header semantics.
      final heading = tester.getSemantics(find.text('Research questions'));
      expect(heading.flagsCollection.isHeader, isTrue);
      semantics.dispose();
    });
  });

  group('about accessibility layout', () {
    for (final width in [360.0, 768.0, 1440.0]) {
      for (final dark in [false, true]) {
        testWidgets(
            'about renders ${width.toInt()}px ${dark ? 'dark' : 'light'}',
            (tester) async {
          await _pumpAbout(tester, width: width, dark: dark);
          expect(find.text('Methodology & About'), findsOneWidget);
          await _scrollAboutToEnd(tester);
          expect(find.text('Links'), findsOneWidget);
        });
      }
    }

    testWidgets('about at 200% text scale, 360px, no overflow', (tester) async {
      await _pumpAbout(tester, width: 360, textScale: 2.0);
      await _scrollAboutToEnd(tester);
      expect(find.text('Links'), findsOneWidget);
    });

    testWidgets('about container caps at the shared page width',
        (tester) async {
      await _pumpAbout(tester, width: 1440);
      final box = find.byWidgetPredicate((w) =>
          w is ConstrainedBox &&
          w.constraints.maxWidth == AppLayout.pageMaxWidth);
      expect(box, findsOneWidget);
      expect(tester.getSize(box).width, AppLayout.pageMaxWidth);
    });

    testWidgets('keyboard focus order: glossary before later buttons',
        (tester) async {
      await _pumpAbout(tester, width: 1000, height: 3000);
      final seen = <String?>[];
      for (var i = 0; i < 8; i++) {
        await tester.sendKeyEvent(LogicalKeyboardKey.tab);
        await tester.pump();
        seen.add(_focusedLabel(tester));
      }
      // Focus actually moves, starts at the glossary expander (the
      // first focusable control in reading order), and reaches the
      // summary/copy buttons only afterwards.
      expect(seen.first, 'Glossary / terminology');
      expect(seen.toSet().length, greaterThan(2));
      final glossaryAt = seen.indexOf('Glossary / terminology');
      final copyAt = seen.indexOf('Copy citation');
      if (copyAt >= 0) expect(copyAt, greaterThan(glossaryAt));
    });
  });

  group('typography and focus tokens', () {
    test('secondary/metadata/chart floors raised in both themes', () {
      for (final theme in [AppTheme.lightTheme, AppTheme.darkTheme]) {
        expect(theme.textTheme.bodySmall?.fontSize, 13);
        expect(theme.textTheme.labelMedium?.fontSize, 13);
        expect(theme.textTheme.labelSmall?.fontSize, 12.5);
        expect(theme.chipTheme.labelStyle?.fontSize, 13);
        expect(theme.tooltipTheme.textStyle?.fontSize, 13);
        expect(theme.dataTableTheme.headingTextStyle?.fontSize, 13);
        expect(theme.listTileTheme.subtitleTextStyle?.fontSize, 12.5);
      }
      expect(AppTypography.metadataSize, 13);
      expect(AppTypography.chartLabelSize, 12.5);
      expect(AppTypography.chartValueSize, 13);
      expect(AppLayout.pageMaxWidth, 1100);
    });

    test('focused buttons get a visible outline, not wash alone', () {
      for (final theme in [AppTheme.lightTheme, AppTheme.darkTheme]) {
        for (final style in [
          theme.elevatedButtonTheme.style!,
          theme.outlinedButtonTheme.style!,
          theme.textButtonTheme.style!,
          theme.iconButtonTheme.style!,
        ]) {
          final focused = style.side?.resolve({WidgetState.focused});
          final resting = style.side?.resolve({});
          expect(focused, isNotNull);
          expect(focused!.width, 1.5);
          expect(focused.color, isNot(resting?.color));
        }
      }
    });
  });

  group('experiment detail', () {
    test('detail CI helper is Clopper-Pearson, labelled as such', () {
      // The detail metric rows call clopperPearsonInterval (same
      // signature as the old wilsonInterval call); its label must
      // name the method and denominator.
      final label = clopperPearsonInterval(0.12, 50)!.label;
      expect(label, contains('Clopper–Pearson exact, n=50'));
      expect(label, isNot(contains('Wilson')));
    });

    for (final width in [360.0, 768.0, 1440.0]) {
      for (final dark in [false, true]) {
        testWidgets(
            'detail renders ${width.toInt()}px ${dark ? 'dark' : 'light'}',
            (tester) async {
          PublicDemoConfig.debugOverride = false;
          _viewport(tester, width);
          await tester.pumpWidget(_app(
            const ExperimentDetailScreen(experimentId: 'x'),
            dark: dark,
          ));
          await tester.pump();
          expect(find.text('RQ1 Comparisons'), findsOneWidget);
          // Shared page container token applied to the detail body.
          expect(
            find.byWidgetPredicate((w) =>
                w is ConstrainedBox &&
                w.constraints.maxWidth == AppLayout.pageMaxWidth),
            findsOneWidget,
          );
          expect(tester.takeException(), isNull);
        });
      }
    }

    testWidgets('detail at 200% text scale, 360px, no overflow',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      _viewport(tester, 360);
      await tester.pumpWidget(_app(
        const ExperimentDetailScreen(experimentId: 'x'),
        textScale: 2.0,
      ));
      await tester.pump();
      expect(tester.takeException(), isNull);
    });

    testWidgets('detail semantics and keyboard focus reach the tabs',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      final semantics = tester.ensureSemantics();
      _viewport(tester, 1000);
      await tester
          .pumpWidget(_app(const ExperimentDetailScreen(experimentId: 'x')));
      await tester.pump();
      expect(find.bySemanticsLabel(RegExp('RQ1 Comparisons')), findsWidgets);
      // Icon actions carry tooltips (their accessible name source).
      expect(find.byTooltip('Refresh'), findsOneWidget);
      expect(find.byTooltip('Copy shareable experiment link'), findsOneWidget);

      final seen = <String?>[];
      for (var i = 0; i < 12 && !seen.contains('TabBar'); i++) {
        await tester.sendKeyEvent(LogicalKeyboardKey.tab);
        await tester.pump();
        seen.add(_focusedLabel(tester));
      }
      expect(seen.toSet().length, greaterThan(2),
          reason: 'focus should move across app-bar actions and tabs: $seen');
      // App-bar actions come first in reading order, then the
      // TabBar as one keyboard stop.
      expect(seen.first, 'Executive Safety Audit Report');
      expect(seen, contains('TabBar'), reason: 'focus order: $seen');
      // Arrow keys move the tab selection while the TabBar is
      // focused (standard tab keyboard pattern).
      final tabBar = tester.widget<TabBar>(find.byType(TabBar));
      expect(tabBar.controller!.index, 0);
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowRight);
      await tester.pump();
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(tabBar.controller!.index, 1);
      semantics.dispose();
    });
  });
}
