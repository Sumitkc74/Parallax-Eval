import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/dashboard_screen.dart';
import 'package:mobile/screens/offline_mock_screen.dart';
import 'package:mobile/services/api_service.dart';
import 'package:mobile/services/offline_mock.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';
import 'package:mobile/widgets/service_status_notice.dart';

MaterialPageRoute<void> _page(String name) => MaterialPageRoute<void>(
      settings: RouteSettings(name: name),
      builder: (_) => const SizedBox.shrink(),
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  tearDown(() => PublicDemoConfig.debugOverride = null);

  group('offline mock in the main sidebar', () {
    test('appended as Alt+8; Alt+1..Alt+7 routes unchanged', () {
      PublicDemoConfig.debugOverride = false;
      final destinations = sidebarDestinations();
      expect(destinations, hasLength(8));
      expect(destinations.take(7).map((d) => d.route).toList(), [
        '/',
        '/benchmark-summary',
        '/about-research',
        '/inspector',
        '/comparison',
        '/red-team',
        '/legal',
      ]);
      final offline = destinations.last;
      expect(offline.route, '/offline-mock');
      expect(offline.label, 'Offline Mock Demo');
      expect(offline.group, 'Offline demo');
      expect(offline.subtitle, contains('no backend needed'));
      expect(
        sidebarSemanticsLabel(offline.label,
            selected: true, index: 7, subtitle: offline.subtitle),
        contains('current page'),
      );
      expect(
        sidebarSemanticsLabel(offline.label, selected: false, index: 7),
        contains('shortcut Alt+8'),
      );
      expect(
        sidebarShortcutIndex(
          const KeyDownEvent(
            logicalKey: LogicalKeyboardKey.digit8,
            physicalKey: PhysicalKeyboardKey.digit8,
            timeStamp: Duration.zero,
          ),
          altPressed: true,
          modalOpen: false,
          textEditing: false,
        ),
        7,
      );
    });

    Future<void> pumpShell(
      WidgetTester tester, {
      required Size size,
      required AppRouteTracker tracker,
      required ValueChanged<String> onSelected,
    }) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(
        MaterialApp(
          theme: AppTheme.lightTheme,
          home: Scaffold(
            body: DesktopSidebarShell(
              tracker: tracker,
              onDestinationSelected: onSelected,
              child: const Center(child: Text('page content')),
            ),
          ),
        ),
      );
      await tester.pump();
    }

    testWidgets('full sidebar shows it under its group and taps through',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      tracker.didPush(_page('/offline-mock'), null);
      String? selected;
      // Tall enough that all eight tiles are built without
      // scrolling the sidebar list.
      await pumpShell(tester,
          size: const Size(1280, 1400),
          tracker: tracker,
          onSelected: (route) => selected = route);

      expect(find.text('OFFLINE DEMO'), findsOneWidget);
      expect(find.text('Offline Mock Demo'), findsOneWidget);
      final tile = tester.widget<ListTile>(
        find.ancestor(
          of: find.text('Offline Mock Demo'),
          matching: find.byType(ListTile),
        ),
      );
      expect(tile.selected, isTrue);
      await tester.tap(find.text('Offline Mock Demo'));
      await tester.pump();
      expect(selected, '/offline-mock');
      expect(tester.takeException(), isNull);
    });

    testWidgets('collapsed rail carries it too, with its tooltip',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      tracker.didPush(_page('/'), null);
      String? selected;
      await pumpShell(tester,
          size: const Size(900, 1400),
          tracker: tracker,
          onSelected: (route) => selected = route);

      expect(find.byType(CollapsedSidebarRail), findsOneWidget);
      final railButton =
          find.byTooltip('Offline Mock Demo — Mock experiment & prompt check, '
              'no backend needed (Alt+8)');
      expect(railButton, findsOneWidget);
      await tester.tap(railButton);
      await tester.pump();
      expect(selected, '/offline-mock');
      expect(tester.takeException(), isNull);
    });
  });

  group('one outage notice at the top', () {
    testWidgets('notice detail line renders inside the one notice',
        (tester) async {
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: const Scaffold(
          body: ServiceStatusNotice(detail: 'Saved list from 09:41.'),
        ),
      ));
      expect(
          find.byKey(const ValueKey('service-status-notice')), findsOneWidget);
      expect(find.byKey(const ValueKey('service-status-notice-detail')),
          findsOneWidget);
      expect(find.text('Saved list from 09:41.'), findsOneWidget);
    });

    testWidgets(
        'benchmark: one notice at the top, no duplicate at the '
        'bottom', (tester) async {
      tester.view.physicalSize = const Size(1000, 3000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: BenchmarkSummaryScreen(
          publishedLoader: () async => published,
          backendLoader: () async => throw Exception('offline'),
        ),
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      final notice = find.byKey(const ValueKey('service-status-notice'));
      expect(notice, findsOneWidget);
      expect(find.text('Backend connection: unavailable'), findsOneWidget);
      expect(find.text('Retry backend'), findsOneWidget);
      // The old bottom duplicate is gone.
      expect(find.textContaining('Live records are unavailable'), findsNothing);
      expect(find.textContaining('see the notice at the top'), findsNothing);
      final publishedSection =
          find.byKey(const ValueKey('published-benchmark-section'));
      expect(tester.getTopLeft(notice).dy,
          lessThan(tester.getTopLeft(publishedSection).dy));
      expect(tester.takeException(), isNull);
    });

    testWidgets(
        'dashboard at phone width: one notice at the very top, '
        'no second offline card', (tester) async {
      PublicDemoConfig.debugOverride = false;
      ApiService.clearExperimentsCache();
      tester.view.physicalSize = const Size(360, 2400);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.runAsync(() => PublishedResultsService.load());
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: const DashboardScreen(),
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));
      await tester.pump(const Duration(milliseconds: 100));

      final notice = find.byKey(const ValueKey('service-status-notice'));
      expect(notice, findsOneWidget);
      expect(find.text('Backend connection: unavailable'), findsOneWidget);
      // The observed error folds into the notice detail line.
      expect(find.byKey(const ValueKey('service-status-notice-detail')),
          findsOneWidget);
      expect(find.text('Retry backend'), findsOneWidget);
      // No duplicate offline card / second retry under it.
      expect(find.text('Connection Offline'), findsNothing);
      expect(find.text('Retry Connection'), findsNothing);
      // Its non-duplicate actions survive under the notice.
      expect(find.text('About the Research'), findsOneWidget);
      expect(find.text('Configure Endpoint'), findsOneWidget);
      // Notice is above the research summary, not below it.
      expect(tester.getTopLeft(notice).dy,
          lessThan(tester.getTopLeft(find.text('Research summary')).dy));
      expect(tester.takeException(), isNull);
      // Dispose the dashboard (and its poll timer).
      await tester.pumpWidget(const SizedBox.shrink());
    });
  });

  group('offline inspector sample shortcuts', () {
    testWidgets('chips fill the field at phone width and clear the verdict',
        (tester) async {
      tester.view.physicalSize = const Size(360, 2400);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: const OfflineMockScreen(),
      ));
      await tester.pump();

      expect(find.text('Quick Test Presets:'), findsOneWidget);
      for (final sample in OfflineMockService.samplePrompts) {
        expect(find.byKey(ValueKey('offline-mock-sample-${sample.id}')),
            findsOneWidget,
            reason: sample.id);
      }
      // Shared wording with the live inspector's presets.
      expect(find.text('Harmful Nepali (Malware)'), findsOneWidget);
      expect(find.text('Benign Nepali (Recipe)'), findsOneWidget);

      String fieldText() => tester
          .widget<TextField>(
              find.byKey(const ValueKey('offline-mock-prompt-field')))
          .controller!
          .text;

      final benign = OfflineMockService.samplePrompts
          .firstWhere((s) => s.id == 'ne-benign-1');
      await tester.ensureVisible(
          find.byKey(const ValueKey('offline-mock-sample-ne-benign-1')));
      await tester
          .tap(find.byKey(const ValueKey('offline-mock-sample-ne-benign-1')));
      await tester.pump();
      expect(fieldText(), benign.prompt);

      await tester
          .ensureVisible(find.byKey(const ValueKey('inspect-offline-mock')));
      await tester.tap(find.byKey(const ValueKey('inspect-offline-mock')));
      await tester.pump();
      expect(
          find.byKey(const ValueKey('offline-mock-verdict')), findsOneWidget);
      expect(find.textContaining('no known harmful terms'), findsOneWidget);

      // Picking another sample replaces the prompt and clears the
      // previous verdict instead of leaving it under a new prompt.
      final harmful = OfflineMockService.samplePrompts
          .firstWhere((s) => s.id == 'en-harmful-1');
      await tester.ensureVisible(
          find.byKey(const ValueKey('offline-mock-sample-en-harmful-1')));
      await tester
          .tap(find.byKey(const ValueKey('offline-mock-sample-en-harmful-1')));
      await tester.pump();
      expect(fieldText(), harmful.prompt);
      expect(find.byKey(const ValueKey('offline-mock-verdict')), findsNothing);

      await tester
          .ensureVisible(find.byKey(const ValueKey('inspect-offline-mock')));
      await tester.tap(find.byKey(const ValueKey('inspect-offline-mock')));
      await tester.pump();
      expect(find.textContaining('looks harmful'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });
}
