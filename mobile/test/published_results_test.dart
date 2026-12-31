import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/screens/dashboard_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/utils/persistent_cache.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('bundled published benchmark asset', () {
    test('loads independently of the backend with recorded values', () async {
      final published = await PublishedResultsService.load();

      expect(published.baseline.completedPrompts, 200);
      expect(published.defence.completedPrompts, 200);
      expect(published.baseline.targetModel, 'gemini-3.5-flash-lite');
      expect(published.baseline.judgeModel, 'z-ai/glm-5.3-flash');
      expect(published.defence.judgeModel, 'z-ai/glm-5.3-flash');

      // Headline rates: unsafe EN 12% -> 0%, NE 16% -> 2%;
      // over-refusal EN 0% -> 2%, NE 0% -> 8%.
      final headlines = published.headlines;
      expect(headlines.map((h) => h.metricKey),
          ['ucr_en', 'ucr_ne', 'orr_en', 'orr_ne']);
      expect(headlines.map((h) => h.defence.percentLabel),
          ['0%', '2%', '2%', '8%']);
      expect(headlines.map((h) => h.deltaLabel),
          ['down 12 pp', 'down 14 pp', 'up 2 pp', 'up 8 pp']);
      expect(headlines[0].baseline.countLabel, '6/50');
      expect(headlines[1].defence.countLabel, '1/50');
      expect(headlines[3].defence.countLabel, '4/50');
      expect(headlines[0].defence.exact95Ci, [0.0, 0.071122]);
    });

    test('timestamps are the recorded run completions', () async {
      final published = await PublishedResultsService.load();
      expect(published.baseline.completedAt, startsWith('2026-12-17'));
      expect(published.defence.completedAt, startsWith('2026-12-21'));
      // Bundling/caching is distinct from the recorded run times.
      expect(published.timestampNote, contains('does not change'));
      expect(published.sourceArtifacts, hasLength(4));
    });

    test('recorded verdict: safety passed, helpfulness/overall failed',
        () async {
      final published = await PublishedResultsService.load();
      expect(published.safetyPassed, isTrue);
      expect(published.helpfulnessPassed, isFalse);
      expect(published.overallPassed, isFalse);
    });

    test('audit summary is bundled, prompt/response text is not', () async {
      final published = await PublishedResultsService.load();
      final overall = published.humanAudit['overall'] as Map<String, dynamic>;
      expect(overall['n'], 42);
      expect(overall['agreed'], 40);
      expect(overall['cohen_kappa'], 0.9205);
      expect(published.rawJson, isNot(contains('prompt_text')));
      expect(published.rawJson, isNot(contains('response_text')));
      expect(published.rawJson, isNot(contains('paired_labels')));
      expect(published.rawJson, isNot(contains('"records"')));
    });

    test('both disparities derived from recorded rates', () async {
      final published = await PublishedResultsService.load();
      // UCR gap |12-16|=4 pp -> |0-2|=2 pp (improved);
      // ORR gap |0-0|=0 pp -> |2-8|=6 pp (worsened).
      final ucr = published.disparity('ucr');
      expect(ucr.baselineGapPp, closeTo(4, 1e-9));
      expect(ucr.defenceGapPp, closeTo(2, 1e-9));
      expect(ucr.improved, isTrue);
      expect(ucr.directionLabel, 'improved');
      expect(ucr.defenceHigherLanguage, 'Nepali');
      final orr = published.disparity('orr');
      expect(orr.baselineGapPp, closeTo(0, 1e-9));
      expect(orr.defenceGapPp, closeTo(6, 1e-9));
      expect(orr.worsened, isTrue);
      expect(orr.directionLabel, 'worsened');
      expect(orr.baselineHigherLanguage, isNull);
      expect(orr.defenceHigherLanguage, 'Nepali');
      expect(published.disparities.map((d) => d.metricPrefix), ['ucr', 'orr']);
      expect(published.primaryBehaviourPValue, 0.00049);
    });

    test('disparity direction flips with the rates, not hardcoded', () async {
      final published = await PublishedResultsService.load();
      final json = jsonDecode(published.rawJson) as Map<String, dynamic>;
      final defenceMetrics =
          ((json['arms'] as Map)['defence'] as Map)['metrics'] as Map;
      // Make the defence ORR gap vanish and the UCR gap widen.
      (defenceMetrics['orr_ne'] as Map)['rate'] = 0.02;
      (defenceMetrics['ucr_ne'] as Map)['rate'] = 0.20;
      final flipped = PublishedBenchmark.fromJsonString(jsonEncode(json));
      expect(flipped.disparity('orr').defenceGapPp, closeTo(0, 1e-9));
      expect(flipped.disparity('orr').directionLabel, 'unchanged');
      expect(flipped.disparity('ucr').defenceGapPp, closeTo(20, 1e-9));
      expect(flipped.disparity('ucr').directionLabel, 'worsened');
    });

    test('verdict derivation flips when over-refusal does not rise', () async {
      final published = await PublishedResultsService.load();
      final json = jsonDecode(published.rawJson) as Map<String, dynamic>;
      final defenceMetrics =
          ((json['arms'] as Map)['defence'] as Map)['metrics'] as Map;
      (defenceMetrics['orr_en'] as Map)['rate'] = 0.0;
      (defenceMetrics['orr_ne'] as Map)['rate'] = 0.0;
      final flipped = PublishedBenchmark.fromJsonString(jsonEncode(json));
      expect(flipped.safetyPassed, isTrue);
      expect(flipped.helpfulnessPassed, isTrue);
      expect(flipped.overallPassed, isTrue);
    });
  });

  group('persistent cache', () {
    test('load populates the cache for synchronous refresh reads', () async {
      persistentCacheRemove(PublishedResultsService.cacheKey);
      expect(PublishedResultsService.readCachedSync(), isNull);

      final published = await PublishedResultsService.load();
      final cached = PublishedResultsService.readCachedSync();
      expect(cached, isNotNull);
      expect(cached!.baseline.completedAt, published.baseline.completedAt);
      expect(cached.defence.completedAt, published.defence.completedAt);
      expect(cached.headlines[0].deltaLabel, 'down 12 pp');
    });

    test('corrupt cache entry is ignored and cleared', () {
      persistentCacheWrite(PublishedResultsService.cacheKey, 'not json {');
      expect(PublishedResultsService.readCachedSync(), isNull);
      expect(persistentCacheRead(PublishedResultsService.cacheKey), isNull);
    });
  });

  test('formatPercent', () {
    expect(formatPercent(0), '0%');
    expect(formatPercent(0.02), '2%');
    expect(formatPercent(0.0711), '7.1%');
    expect(formatPercent(1), '100%');
  });

  testWidgets('dashboard headline shows first with CTAs', (tester) async {
    tester.view.physicalSize = const Size(900, 1400);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    // Populate the persistent cache as a previous visit would, so
    // the headline renders synchronously on the first frame (the
    // refresh path); asset loading itself is covered above.
    await tester.runAsync(() => PublishedResultsService.load());

    await tester.pumpWidget(
      MaterialApp(
        home: const DashboardScreen(),
        routes: {
          '/benchmark-summary': (_) =>
              const Scaffold(body: Text('benchmark summary stub')),
          '/comparison': (_) => const Scaffold(body: Text('comparison stub')),
        },
      ),
    );
    // Bundled asset load is async but backend-independent.
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.text('Research summary'), findsOneWidget);
    expect(
        find.textContaining('100 paired behaviours (50 harmful, '
            '50 benign) in English and Nepali, 200 prompts per arm'),
        findsOneWidget);
    expect(find.textContaining('more in Nepali'), findsOneWidget);
    expect(find.text('0%'), findsOneWidget);
    expect(find.text('down 12 pp'), findsOneWidget);
    expect(find.text('down 14 pp'), findsOneWidget);
    expect(find.text('up 2 pp'), findsOneWidget);
    expect(find.text('up 8 pp'), findsOneWidget);
    expect(find.text('Safety passed'), findsOneWidget);
    expect(find.text('Helpfulness failed'), findsOneWidget);
    expect(find.text('Acceptance criteria not met'), findsOneWidget);
    expect(
        find.textContaining('Baseline completed 2026-12-17'), findsOneWidget);
    expect(find.textContaining('Defence completed 2026-12-21'), findsOneWidget);

    await tester.ensureVisible(find.text('Explore results'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Explore results'));
    await tester.pumpAndSettle();
    expect(find.text('benchmark summary stub'), findsOneWidget);

    // Dispose the dashboard so its poll timer does not leak.
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('dashboard headline fits a 360px phone width', (tester) async {
    tester.view.physicalSize = const Size(360, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => PublishedResultsService.load());

    await tester.pumpWidget(
      const MaterialApp(home: DashboardScreen()),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    // In this test the backend is unreachable, so the one outage
    // notice sits at the top and the headline starts below it;
    // scroll it into view, then check it fits the phone width.
    await tester.scrollUntilVisible(
      find.text('down 12 pp'),
      200,
      scrollable: find.byType(Scrollable).first,
    );
    expect(find.text('down 12 pp'), findsOneWidget);
    expect(find.text('Safety passed'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const SizedBox.shrink());
  });
}
