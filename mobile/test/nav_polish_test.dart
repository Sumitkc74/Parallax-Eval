import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';
import 'package:mobile/widgets/parallax_logo.dart';

MaterialPageRoute<void> _page(String name) => MaterialPageRoute<void>(
      settings: RouteSettings(name: name),
      builder: (_) => const SizedBox.shrink(),
    );

void _setViewport(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> _pumpShell(
  WidgetTester tester, {
  required double width,
  required AppRouteTracker tracker,
  required ValueChanged<String> onSelected,
  VoidCallback? onHelp,
}) async {
  _setViewport(tester, Size(width, 1000));
  await tester.pumpWidget(
    MaterialApp(
      theme: AppTheme.lightTheme,
      darkTheme: AppTheme.darkTheme,
      home: Scaffold(
        body: DesktopSidebarShell(
          tracker: tracker,
          onDestinationSelected: onSelected,
          onHelpRequested: onHelp,
          child: const Center(child: Text('page content')),
        ),
      ),
    ),
  );
  await tester.pump();
}

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  group('nav groups and plain labels', () {
    test(
        'Research / Experimentation / Governance / Offline demo, '
        'routes and Alt order kept', () {
      PublicDemoConfig.debugOverride = false;
      final destinations = sidebarDestinations();
      // First seven routes in the same order (Alt+1..Alt+7
      // unchanged); the offline mock demo is appended as Alt+8.
      expect(destinations.map((d) => d.route).toList(), [
        '/',
        '/benchmark-summary',
        '/about-research',
        '/inspector',
        '/comparison',
        '/red-team',
        '/legal',
        '/offline-mock',
      ]);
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
      expect(destinations.map((d) => d.label).toList(), [
        'Overview',
        'Benchmark Results',
        'Methodology & About',
        'Live Prompt Inspector',
        'Compare Experiments',
        'Red-Team Testing',
        'Governance & Ethics',
        'Offline Mock Demo',
      ]);
      // Concepts without their own route are named in subtitles,
      // not given fake destinations.
      final subtitles = destinations.map((d) => d.subtitle).join(' ');
      expect(subtitles, contains('experiment history'));
      expect(subtitles, contains('cross-lingual'));
      expect(subtitles, contains('Verification'));
      for (final d in destinations) {
        expect(d.subtitle, isNotEmpty, reason: d.label);
      }
    });

    test('demo mode keeps the mock inspector honest in label and subtitle', () {
      PublicDemoConfig.debugOverride = true;
      final inspector =
          sidebarDestinations().firstWhere((d) => d.route == '/inspector');
      expect(inspector.label, contains('Mock'));
      expect(inspector.subtitle, contains('mock'));
    });

    test('document titles use the plain wording', () {
      PublicDemoConfig.debugOverride = false;
      expect(routeDocumentTitle('/comparison'),
          'Parallax-Eval | Compare Experiments & Safety Gates');
      expect(
          routeDocumentTitle('/red-team'), 'Parallax-Eval | Red-Team Testing');
      expect(routeDocumentTitle('/benchmark-summary'),
          'Parallax-Eval | Benchmark Results');
      expect(routeDocumentTitle('/experiments/abc'), isNull);
    });
  });

  group('sidebar rendering', () {
    testWidgets('group headers, wrapped labels, subtitles, branding, footer',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      tracker.didPush(_page('/'), null);
      var helpTaps = 0;
      await _pumpShell(tester,
          width: 1280,
          tracker: tracker,
          onSelected: (_) {},
          onHelp: () => helpTaps++);

      for (final group in ['RESEARCH', 'EXPERIMENTATION', 'GOVERNANCE']) {
        expect(find.text(group), findsOneWidget, reason: group);
      }
      // Stronger branding header: logo + name + wrapped tagline.
      expect(
          find.descendant(
              of: find.byType(DesktopSidebar),
              matching: find.byType(ParallaxLogo)),
          findsOneWidget);
      expect(find.text('Parallax-Eval'), findsOneWidget);
      final tagline =
          tester.widget<Text>(find.text('Cross-lingual AI safety benchmark'));
      expect(tagline.overflow, isNot(TextOverflow.ellipsis));
      expect(tagline.softWrap, isTrue);

      // Labels wrap (no ellipsis) and carry a subtitle + tooltip.
      final title = tester.widget<Text>(find.text('Methodology & About'));
      expect(title.softWrap, isTrue);
      expect(title.maxLines, 2);
      expect(title.overflow, isNot(TextOverflow.ellipsis));
      expect(find.text('Verification, limits & research questions'),
          findsOneWidget);
      expect(
        find.byWidgetPredicate((w) =>
            w is Tooltip &&
            (w.message ?? '').startsWith('Methodology & About —') &&
            (w.message ?? '').contains('(Alt+3)')),
        findsOneWidget,
      );

      // Standardized destination icons: outlined, 20px.
      final icons = tester
          .widgetList<Icon>(find.descendant(
              of: find.byType(DesktopSidebar), matching: find.byType(Icon)))
          .where((i) => i.size == 20)
          .length;
      expect(icons, greaterThanOrEqualTo(7));

      // Theme + help are global footer controls.
      expect(find.text('Dark mode'), findsOneWidget);
      expect(find.text('Help'), findsOneWidget);
      await tester.tap(find.text('Help'));
      await tester.pump();
      expect(helpTaps, 1);
    });

    testWidgets('rail keeps theme/help and tooltips with subtitles',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      tracker.didPush(_page('/inspector'), null);
      String? selected;
      await _pumpShell(tester,
          width: 900,
          tracker: tracker,
          onSelected: (r) => selected = r,
          onHelp: () {});
      expect(find.byType(CollapsedSidebarRail), findsOneWidget);
      expect(find.byTooltip('Switch to Dark Mode'), findsOneWidget);
      expect(find.byTooltip('Guided Walkthrough / Help'), findsOneWidget);
      expect(
        find.byWidgetPredicate((w) =>
            w is Tooltip &&
            (w.message ?? '').contains('Compare Experiments') &&
            (w.message ?? '').contains('(Alt+5)')),
        findsOneWidget,
      );
      await tester.tap(find.byIcon(Icons.compare_arrows_outlined));
      await tester.pump();
      expect(selected, '/comparison');
    });
  });

  group('theme typography and borders', () {
    for (final theme in [AppTheme.lightTheme, AppTheme.darkTheme]) {
      test('metadata/chart sizes up, card borders soft (${theme.brightness})',
          () {
        final text = theme.textTheme;
        expect(text.bodySmall!.fontSize, greaterThanOrEqualTo(12.5));
        expect(text.labelSmall!.fontSize, greaterThanOrEqualTo(12));
        expect(text.labelMedium!.fontSize, greaterThanOrEqualTo(12.5));
        expect(
            theme.tooltipTheme.textStyle!.fontSize, greaterThanOrEqualTo(12.5));
        expect(theme.dataTableTheme.headingTextStyle!.fontSize,
            greaterThanOrEqualTo(12.5));
        expect(theme.listTileTheme.subtitleTextStyle!.fontSize,
            greaterThanOrEqualTo(12));
        expect(
            theme.chipTheme.labelStyle!.fontSize, greaterThanOrEqualTo(12.5));
        // Nested-card outlines are thinner than a divider and
        // expansion tiles add no border of their own.
        final cardShape = theme.cardTheme.shape! as RoundedRectangleBorder;
        expect(cardShape.side.width, lessThan(1));
        expect(theme.dividerTheme.thickness, lessThan(1));
        final expansionShape =
            theme.expansionTileTheme.shape! as RoundedRectangleBorder;
        expect(expansionShape.side, BorderSide.none);
        // Standardized icon size.
        expect(theme.iconTheme.size, 20);
      });
    }

    testWidgets('AppTypography helpers carry the raised sizes', (tester) async {
      late BuildContext ctx;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Builder(builder: (context) {
          ctx = context;
          return const SizedBox.shrink();
        }),
      ));
      expect(AppTypography.metadata(ctx).fontSize, 13);
      expect(AppTypography.chartLabel(ctx).fontSize, 12.5);
      expect(AppTypography.chartValue(ctx).fontSize, 13);
    });
  });
}
