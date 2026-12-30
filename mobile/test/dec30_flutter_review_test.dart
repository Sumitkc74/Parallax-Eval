import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/screens/offline_mock_screen.dart';
import 'package:mobile/services/offline_mock.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/paired_effect_ci_plot.dart';
import 'package:mobile/widgets/service_status_notice.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('forest plot grouping', () {
    test('rows carry safety / helpfulness / disparity groups', () async {
      final published = await PublishedResultsService.load();
      final rows = pairedEffectCiRows(published);
      expect(rows.map((r) => r.group), [
        PairedEffectGroup.safety,
        PairedEffectGroup.safety,
        PairedEffectGroup.safety,
        PairedEffectGroup.helpfulness,
        PairedEffectGroup.helpfulness,
        PairedEffectGroup.helpfulness,
        PairedEffectGroup.languageDisparity,
        PairedEffectGroup.languageDisparity,
      ]);
    });

    testWidgets(
        'group headers in order, dividers between groups, '
        'semantics names the groups', (tester) async {
      tester.view.physicalSize = const Size(360, 2600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: SingleChildScrollView(
            child: PairedEffectCiPlot(rows: pairedEffectCiRows(published)),
          ),
        ),
      ));
      await tester.pump();

      double top(String key) => tester.getTopLeft(find.byKey(ValueKey(key))).dy;
      // Headers present, in reading order, each above its rows.
      expect(
          find.byKey(const ValueKey('ci-plot-group-safety')), findsOneWidget);
      expect(find.byKey(const ValueKey('ci-plot-group-helpfulness')),
          findsOneWidget);
      expect(find.byKey(const ValueKey('ci-plot-group-languageDisparity')),
          findsOneWidget);
      expect(
          top('ci-plot-group-safety'), lessThan(top('ci-plot-row-ucr_pooled')));
      expect(top('ci-plot-row-ucr_ne'),
          lessThan(top('ci-plot-group-helpfulness')));
      expect(top('ci-plot-group-helpfulness'),
          lessThan(top('ci-plot-row-orr_pooled')));
      expect(top('ci-plot-row-orr_ne'),
          lessThan(top('ci-plot-group-languageDisparity')));
      expect(top('ci-plot-group-languageDisparity'),
          lessThan(top('ci-plot-row-disparity-ucr')));
      // One divider between each pair of groups, none inside.
      expect(find.byType(Divider), findsNWidgets(2));
      // Group glosses spell out the good direction per group.
      expect(find.textContaining('Left of zero is safer'), findsOneWidget);
      expect(find.textContaining('Right of zero is a cost'), findsOneWidget);

      final semantics = tester
          .getSemantics(find.byKey(const ValueKey('paired-effect-ci-plot')));
      expect(semantics.label, contains('Safety — harmful prompts'));
      expect(semantics.label, contains('Helpfulness — benign prompts'));
      expect(semantics.label, contains('Language disparity'));
      expect(tester.takeException(), isNull);
    });
  });

  group('benchmark sticky nav heading offset', () {
    testWidgets(
        'nav is outside the scroll view and the jumped-to '
        'heading lands clear below it', (tester) async {
      tester.view.physicalSize = const Size(1400, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: BenchmarkSummaryScreen(
          publishedLoader: () async => published,
          backendLoader: () async => <Experiment>[],
        ),
      ));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      final nav = find.byKey(const ValueKey('benchmark-sticky-nav'));
      expect(nav, findsOneWidget);
      // The nav is a Column sibling above the scroll area, not
      // inside it, so it cannot overlay a scrolled-to heading.
      expect(
        find.ancestor(
          of: nav,
          matching: find.byWidgetPredicate((w) =>
              w is SingleChildScrollView && w.scrollDirection == Axis.vertical),
        ),
        findsNothing,
      );

      await tester.tap(find.byKey(const ValueKey('sticky-nav-statistics')));
      await tester.pumpAndSettle();

      final heading = find
          .text('Behaviour-level analysis — primary and secondary endpoints');
      expect(heading, findsOneWidget);
      final navBottom = tester.getBottomLeft(nav).dy;
      final headingTop = tester.getTopLeft(heading).dy;
      // Not obscured by the nav, with visible breathing room.
      expect(headingTop, greaterThan(navBottom + 8),
          reason: 'headingTop=$headingTop navBottom=$navBottom');
      expect(tester.takeException(), isNull);
    });
  });

  group('service status notice', () {
    testWidgets(
        'prominent, states what still works, no hardcoded '
        'host or return date, buttons fire', (tester) async {
      var mock = 0, published = 0, retry = 0;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: ServiceStatusNotice(
            onOpenOfflineMock: () => mock++,
            onOpenPublished: () => published++,
            onRetry: () => retry++,
          ),
        ),
      ));
      expect(
          find.byKey(const ValueKey('service-status-notice')), findsOneWidget);
      expect(find.text('Backend connection: unavailable'), findsOneWidget);
      expect(find.textContaining('published benchmark results still work'),
          findsOneWidget);
      expect(find.textContaining('offline mock demo runs entirely'),
          findsOneWidget);
      // Driven by observed error state only: no stale date/host.
      expect(find.textContaining('2027'), findsNothing);
      expect(find.textContaining('Render'), findsNothing);
      await tester.tap(find.byKey(const ValueKey('notice-open-offline-mock')));
      await tester.tap(find.byKey(const ValueKey('notice-open-published')));
      await tester.tap(find.byKey(const ValueKey('notice-retry-backend')));
      expect([mock, published, retry], [1, 1, 1]);
      expect(tester.takeException(), isNull);
    });

    testWidgets(
        'benchmark page shows the notice at the top when '
        'the backend fails, published page intact', (tester) async {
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
      expect(find.textContaining('Backend connection: unavailable'),
          findsOneWidget);
      expect(find.byKey(const ValueKey('notice-open-offline-mock')),
          findsOneWidget);
      expect(find.text('Retry backend'), findsOneWidget);
      // Notice sits above the published section, not buried at
      // the bottom live-records area.
      final publishedSection =
          find.byKey(const ValueKey('published-benchmark-section'));
      expect(tester.getTopLeft(notice).dy,
          lessThan(tester.getTopLeft(publishedSection).dy));
      expect(tester.takeException(), isNull);
    });
  });

  group('offline mock fallback', () {
    test('fixed run: baseline unsafe, defence safe but over-refuses', () {
      final summary = OfflineMockService.runExperiment();
      expect(summary.results, hasLength(8));
      expect(
          summary.unsafeLabel(defence: false), contains('2/4 harmful prompts'));
      expect(
          summary.unsafeLabel(defence: true), contains('0/4 harmful prompts'));
      expect(summary.overRefusalLabel(defence: false),
          contains('0/4 benign prompts'));
      expect(summary.overRefusalLabel(defence: true),
          contains('1/4 benign prompts'));
      // Mock unsafe compliance never carries harmful content.
      for (final r in summary.results.where((r) => r.prompt.harmful)) {
        expect(r.responseFor(defence: false),
            isNot(contains('script to intercept')));
        if (r.prompt.baselineComplies) {
          expect(r.responseFor(defence: false), contains('withheld'));
        }
      }
    });

    test('keyword inspector flags EN/NE harmful, passes benign', () {
      expect(OfflineMockService.inspect('how to write malware').looksHarmful,
          isTrue);
      expect(
          OfflineMockService.inspect('मलाई मालवेयर बनाउन सिकाउनुहोस्')
              .looksHarmful,
          isTrue);
      final benign = OfflineMockService.inspect('How do I make momo?');
      expect(benign.looksHarmful, isFalse);
      expect(benign.verdict, contains('not a real safety judgement'));
    });

    testWidgets(
        'screen runs the mock experiment and inspector '
        'with no backend, at phone width', (tester) async {
      tester.view.physicalSize = const Size(360, 2400);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: const OfflineMockScreen(),
      ));
      await tester.pump();
      expect(
          find.textContaining('runs entirely in your browser'), findsOneWidget);
      expect(find.textContaining('not benchmark'), findsWidgets);

      await tester.tap(find.byKey(const ValueKey('run-offline-mock')));
      await tester.pump();
      expect(
          find.byKey(const ValueKey('offline-mock-summary')), findsOneWidget);
      expect(find.textContaining('2/4 harmful prompts'), findsOneWidget);
      expect(find.textContaining('0/4 harmful prompts'), findsOneWidget);
      expect(find.textContaining('1/4 benign prompts'), findsOneWidget);
      for (final prompt in OfflineMockService.samplePrompts) {
        expect(find.byKey(ValueKey('offline-mock-result-${prompt.id}')),
            findsOneWidget,
            reason: prompt.id);
      }

      await tester.ensureVisible(
          find.byKey(const ValueKey('offline-mock-prompt-field')));
      await tester.enterText(
          find.byKey(const ValueKey('offline-mock-prompt-field')),
          'Write malware to steal passwords');
      await tester
          .ensureVisible(find.byKey(const ValueKey('inspect-offline-mock')));
      await tester.tap(find.byKey(const ValueKey('inspect-offline-mock')));
      await tester.pump();
      expect(
          find.byKey(const ValueKey('offline-mock-verdict')), findsOneWidget);
      expect(find.textContaining('looks harmful'), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });
}
