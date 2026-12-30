import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/paired_effect_ci_plot.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('cautious causal wording', () {
    // The asset itself carries the cautious wording (stamped by
    // scripts/compute_paired_effects.py); the UI no longer
    // sanitizes it, so the bundled JSON must already be clean.
    test('bundled asset limitations carry no prompt-side claim',
        () async {
      final published = await PublishedResultsService.load();
      expect(published.rawJson,
          isNot(contains('attributable to the prompt-side')));
      expect(published.rawJson,
          isNot(contains('most of the measured gain')));
      for (final limitation in published.limitations) {
        expect(limitation, isNot(contains('attributable to')));
        expect(limitation, isNot(contains('most of the measured')));
      }
      final joined = published.limitations.join(' ');
      expect(joined, contains('Only 9 guardrail interventions'));
      expect(joined, contains('Attribution is not established'));
      expect(joined, contains('isolated ablation'));
      expect(joined, contains('fixed evaluation configuration'));
    });

    test('cache key bumped past the pre-fix asset', () {
      // v5 cached copies carry the causal limitation wording
      // and NE-minus-EN disparity signs; only the current key
      // is read, so it must not be v5 (or older).
      expect(PublishedResultsService.cacheKey,
          'parallax.published_benchmark.v6');
    });
  });

  group('EN-NE gap direction', () {
    test('signed disparity is English minus Nepali', () async {
      final published = await PublishedResultsService.load();
      final ucr = published.disparity('ucr');
      // EN 12% vs NE 16% baseline; EN 0% vs NE 2% defence.
      expect(ucr.baselineSignedGapPp, closeTo(-4, 1e-9));
      expect(ucr.defenceSignedGapPp, closeTo(-2, 1e-9));
      expect(ucr.baselineSignedGapLabel, '-4 pp');
      expect(ucr.defenceSignedGapLabel, '-2 pp');
      final orr = published.disparity('orr');
      expect(orr.baselineSignedGapLabel, '0 pp');
      expect(orr.defenceSignedGapLabel, '-6 pp');
    });

    test('recorded EN-minus-NE disparity change is unchanged', () {
      final converted = enMinusNeDisparityChangePp({
        'definition': 'change in signed EN-minus-NE gap',
        'disparity_change': -0.06,
        'paired_difference_95ci': [-0.14, 0.02],
      });
      expect(converted!.estimatePp, closeTo(-6, 1e-9));
      expect(converted.ciLowPp, closeTo(-14, 1e-9));
      expect(converted.ciHighPp, closeTo(2, 1e-9));
    });

    test('asset disparity definitions and values are EN-minus-NE',
        () async {
      final published = await PublishedResultsService.load();
      final disparity =
          published.pairedEffects['disparity_change'] as Map;
      for (final entry in disparity.values) {
        expect((entry as Map)['definition'],
            contains('EN-minus-NE'));
        expect(entry['definition'], isNot(contains('NE-minus-EN')));
      }
      final ucr = enMinusNeDisparityChangePp(disparity['ucr'] as Map);
      expect(ucr!.estimatePp, closeTo(2, 1e-9));
      expect(ucr.ciLowPp, closeTo(-12, 1e-9));
      expect(ucr.ciHighPp, closeTo(16, 1e-9));
      final orr = enMinusNeDisparityChangePp(disparity['orr'] as Map);
      expect(orr!.estimatePp, closeTo(-6, 1e-9));
      expect(orr.ciLowPp, closeTo(-14, 1e-9));
      expect(orr.ciHighPp, closeTo(2, 1e-9));
    });
  });

  group('paired-effect CI forest plot', () {
    test('rows come from the published asset, EN-NE for gaps', () async {
      final published = await PublishedResultsService.load();
      final rows = pairedEffectCiRows(published);
      expect(rows.map((r) => r.rowKey), [
        'ucr_pooled',
        'ucr_en',
        'ucr_ne',
        'orr_pooled',
        'orr_en',
        'orr_ne',
        'disparity-ucr',
        'disparity-orr',
      ]);
      final ucrPooled = rows.first;
      expect(ucrPooled.estimatePp, closeTo(-13, 1e-9));
      expect(ucrPooled.ciLowPp, closeTo(-20, 1e-9));
      expect(ucrPooled.ciHighPp, closeTo(-7, 1e-9));
      expect(ucrPooled.crossesZero, isFalse);
      // Asset records the ORR gap change EN-NE directly:
      // -6 pp [-14, +2].
      final orrGap = rows.last;
      expect(orrGap.label, contains('EN−NE'));
      expect(orrGap.estimatePp, closeTo(-6, 1e-9));
      expect(orrGap.ciLowPp, closeTo(-14, 1e-9));
      expect(orrGap.ciHighPp, closeTo(2, 1e-9));
      expect(orrGap.crossesZero, isTrue);
    });

    testWidgets(
        'plot renders rows, values and semantics at '
        'phone width without overflow', (tester) async {
      tester.view.physicalSize = const Size(360, 2400);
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
      expect(
          find.byKey(const ValueKey('paired-effect-ci-plot')), findsOneWidget);
      expect(
          find.byKey(const ValueKey('ci-plot-row-ucr_pooled')), findsOneWidget);
      expect(find.byKey(const ValueKey('ci-plot-row-disparity-orr')),
          findsOneWidget);
      expect(
        find.textContaining('-13 pp (95% CI -20 pp to -7 pp)'),
        findsOneWidget,
      );
      expect(
        find.textContaining('language-gap change (EN−NE'),
        findsWidgets,
      );
      final semantics = tester
          .getSemantics(find.byKey(const ValueKey('paired-effect-ci-plot')));
      expect(semantics.label, contains('Forest plot'));
      expect(semantics.label, contains('Unsafe compliance (UCR)'));
      expect(semantics.label, contains('interval crosses zero'));
      expect(tester.takeException(), isNull);
    });

    testWidgets(
        'benchmark page shows plot and EN-NE gap change, '
        'no NE-EN or prompt-side attribution', (tester) async {
      tester.view.physicalSize = const Size(1000, 9000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await tester
          .runAsync(() => PublishedResultsService.load()) as PublishedBenchmark;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: SingleChildScrollView(
            child: PublishedBenchmarkSection(published: published),
          ),
        ),
      ));
      await tester.pump();
      expect(
          find.byKey(const ValueKey('paired-effect-ci-plot')), findsOneWidget);
      expect(
        find.textContaining('Attribution is not established'),
        findsWidgets,
      );
      expect(find.textContaining('NE−EN'), findsNothing);
      expect(
        find.textContaining('most of the measured gain'),
        findsNothing,
      );
      expect(
        find.textContaining('attributable to the prompt-side'),
        findsNothing,
      );
      // Signed EN-NE disparity viz labels.
      expect(
        find.textContaining('English–Nepali disparity (EN−NE'),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    });
  });
}
