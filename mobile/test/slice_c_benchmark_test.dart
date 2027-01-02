import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/benchmark_summary_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';

Widget _wrap(Widget child) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

Future<PublishedBenchmark> _load(WidgetTester tester) async =>
    await tester.runAsync(() => PublishedResultsService.load())
        as PublishedBenchmark;

Future<void> _pumpScreen(
  WidgetTester tester,
  PublishedBenchmark published, {
  String? initialSection,
}) async {
  await tester.pumpWidget(MaterialApp(
    theme: AppTheme.lightTheme,
    home: BenchmarkSummaryScreen(
      publishedLoader: () async => published,
      backendLoader: () async => <Experiment>[],
      initialSection: initialSection,
    ),
  ));
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('section deep links', () {
    test('query and fragment spellings parse to section ids', () {
      expect(
          parseBenchmarkSection('/benchmark-summary?section=audit'), 'audit');
      expect(parseBenchmarkSection('/benchmark-summary#audit'), 'audit');
      expect(parseBenchmarkSection('audit'), 'audit');
      expect(parseBenchmarkSection('/benchmark-summary?section=human-audit'),
          'audit');
      expect(parseBenchmarkSection('/benchmark-summary#source-artifacts'),
          'artifacts');
      expect(parseBenchmarkSection('/benchmark-summary?section=statistics'),
          'statistics');
      expect(parseBenchmarkSection('/benchmark-summary'), isNull);
      expect(parseBenchmarkSection('/benchmark-summary?section=nope'), isNull);
      expect(parseBenchmarkSection(null), isNull);
      expect(parseBenchmarkSection(''), isNull);
    });

    test('shareable paths carry the section, findings stays plain', () {
      expect(benchmarkSectionPath('audit'), '/benchmark-summary?section=audit');
      expect(benchmarkSectionPath('artifacts'),
          '/benchmark-summary?section=artifacts');
      expect(benchmarkSectionPath('findings'), '/benchmark-summary');
      expect(benchmarkSectionPath(null), '/benchmark-summary');
      // Every nav id round-trips through its shareable path.
      for (final section in benchmarkSections) {
        expect(
            parseBenchmarkSection(benchmarkSectionPath(section[0])) ??
                'findings',
            section[0]);
      }
    });

    testWidgets('initial section deep link opens at that section',
        (tester) async {
      tester.view.physicalSize = const Size(1400, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await _load(tester);
      await _pumpScreen(tester, published, initialSection: 'audit');
      await tester.pumpAndSettle();
      final auditTop =
          tester.getTopLeft(find.byKey(const ValueKey('audit-card-human'))).dy;
      expect(auditTop, lessThan(900));
      expect(auditTop, greaterThan(0));
      expect(tester.takeException(), isNull);
    });
  });

  group('sticky section nav and back to top', () {
    testWidgets('desktop: sticky nav, active highlight, back to top',
        (tester) async {
      tester.view.physicalSize = const Size(1400, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await _load(tester);
      await _pumpScreen(tester, published);
      await tester.pumpAndSettle();

      // Sticky nav replaces the in-page contents list on desktop.
      expect(
          find.byKey(const ValueKey('benchmark-sticky-nav')), findsOneWidget);
      expect(find.byKey(const ValueKey('benchmark-toc')), findsNothing);
      for (final section in benchmarkSections) {
        expect(find.byKey(ValueKey('sticky-nav-${section[0]}')), findsOneWidget,
            reason: section[0]);
      }
      bool selected(String id) => tester
          .widget<Semantics>(find.byKey(ValueKey('sticky-nav-$id')))
          .properties
          .selected!;
      expect(selected('findings'), isTrue);
      expect(selected('audit'), isFalse);
      // No back-to-top until the page is scrolled.
      expect(find.byKey(const ValueKey('benchmark-back-to-top')), findsNothing);

      await tester.tap(find.byKey(const ValueKey('sticky-nav-audit')));
      await tester.pumpAndSettle();
      expect(selected('audit'), isTrue);
      expect(selected('findings'), isFalse);
      expect(
          tester.getTopLeft(find.byKey(const ValueKey('audit-card-human'))).dy,
          lessThan(900));
      // The nav is still pinned at the top after scrolling.
      expect(
          tester
              .getTopLeft(find.byKey(const ValueKey('benchmark-sticky-nav')))
              .dy,
          lessThan(120));

      // Back to top appears once scrolled, and returns to findings.
      expect(
          find.byKey(const ValueKey('benchmark-back-to-top')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('benchmark-back-to-top')));
      await tester.pumpAndSettle();
      expect(selected('findings'), isTrue);
      expect(find.byKey(const ValueKey('benchmark-back-to-top')), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets('below desktop width: contents list, no sticky nav',
        (tester) async {
      tester.view.physicalSize = const Size(800, 900);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await _load(tester);
      await _pumpScreen(tester, published);
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('benchmark-sticky-nav')), findsNothing);
      expect(find.byKey(const ValueKey('benchmark-toc')), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  group('audit visualization cards', () {
    testWidgets('100% same-model, 95.2% single reviewer, kappa 0.9205',
        (tester) async {
      tester.view.physicalSize = const Size(1000, 6000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await _load(tester);
      await tester
          .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
      await tester.pump();

      final judgeCritic = find.byKey(const ValueKey('audit-card-judge-critic'));
      expect(judgeCritic, findsOneWidget);
      expect(find.descendant(of: judgeCritic, matching: find.text('100%')),
          findsOneWidget);
      expect(
          find.descendant(
              of: judgeCritic,
              matching: find.textContaining('400/400 records confirmed')),
          findsOneWidget);
      expect(
          find.descendant(
              of: judgeCritic, matching: find.textContaining('same model')),
          findsWidgets);
      expect(
          find.descendant(
              of: judgeCritic,
              matching: find.textContaining('not independent validation')),
          findsOneWidget);

      final human = find.byKey(const ValueKey('audit-card-human'));
      expect(human, findsOneWidget);
      expect(find.descendant(of: human, matching: find.text('95.2%')),
          findsOneWidget);
      expect(
          find.descendant(
              of: human,
              matching: find.textContaining('40/42 audited items agreed')),
          findsOneWidget);
      expect(
          find.descendant(
              of: human, matching: find.textContaining('Single primary reviewer')),
          findsOneWidget);

      final kappa = find.byKey(const ValueKey('audit-card-kappa'));
      expect(kappa, findsOneWidget);
      expect(find.descendant(of: kappa, matching: find.text('0.9205')),
          findsOneWidget);
      expect(
          find.descendant(
              of: kappa,
              matching: find.textContaining('derived published asset')),
          findsOneWidget);
      // Bars carry the same fractions as the labels.
      final bars = tester
          .widgetList<LinearProgressIndicator>(
              find.byType(LinearProgressIndicator))
          .map((bar) => bar.value)
          .toList();
      expect(bars, containsAll(<double>[1.0, 40 / 42, 0.9205]));
      expect(tester.takeException(), isNull);
    });

    testWidgets('audit cards fit a 360px phone width', (tester) async {
      tester.view.physicalSize = const Size(360, 6000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await _load(tester);
      await tester
          .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
      await tester.pump();
      expect(find.byKey(const ValueKey('audit-card-kappa')), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });

  group('provenance checksums and pinned links', () {
    test('asset records SHA-256 per source artifact, pinned to the commit',
        () async {
      final published = await PublishedResultsService.load();
      final provenance = published.provenance;
      // Honest provenance: still not recorded, never inferred
      // from the pinned link commit.
      expect(provenance['source_commit'], isNull);
      expect(provenance['publication_date'], isNull);
      expect(
          provenance['pinned_artifact_commit'], benchmarkPinnedArtifactCommit);
      expect(benchmarkPinnedArtifactCommit,
          'bd63ce1e38ff7cf33773aafd98b4ab8c8ed9e0e3');
      final checksums = provenance['artifact_checksums'] as List;
      expect(checksums, hasLength(published.sourceArtifacts.length));
      final byPath = {
        for (final entry in checksums) (entry as Map)['path'] as String: entry,
      };
      for (final path in published.sourceArtifacts) {
        final entry = byPath[path]!;
        expect(entry['sha256'], matches(RegExp(r'^[0-9a-f]{64}$')),
            reason: path);
        // First four artifacts exist at the pinned commit; the
        // third-rater and v3-translation artifacts postdate it, so
        // their pinned_url is honestly null pending a pin advance.
        if (entry['pinned_url'] == null) {
          expect(entry['pinned_url_note'], isNotNull, reason: path);
        } else {
          expect(entry['pinned_url'],
              contains('/blob/$benchmarkPinnedArtifactCommit/$path'),
              reason: path);
          expect(entry['pinned_url'], isNot(contains('/blob/main/')),
              reason: path);
        }
      }
      // Known values, recomputed from docs/results file bytes.
      expect(
          byPath['docs/results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json']![
              'sha256'],
          'e0e40ce5b7228312d253b3fba5ddbc0f1fe2204fa333e3dde06386150d843429');
      expect(
          byPath['docs/results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json']![
              'sha256'],
          'bf52fd5c4ddf9a1791fda9f59cf4dae00e2c55ef16e9d84b3ade7396d3230df7');
      expect(
          byPath['docs/results/human-audit-glm-defence-result.json']!['sha256'],
          'e326e5252452ebf42368852a21779764611d1a193136e940515f396249c70bab');
      expect(
          byPath['docs/results/human-audit-glm-defence-second-rater-result.json']![
              'sha256'],
          'dc3bd99d9a3b349986346b16f7c9fbf429953a37471498e0b74f62828bd7320f');
      expect(published.sourceArtifacts, hasLength(6));
      expect(benchmarkPinnedArtifactsUrl,
          contains('/tree/$benchmarkPinnedArtifactCommit/docs/results'));
      expect(benchmarkPinnedMethodologyUrl,
          contains('/blob/$benchmarkPinnedArtifactCommit/docs/'));
    });

    testWidgets('checksums and pinned commit displayed, commit/date honest',
        (tester) async {
      tester.view.physicalSize = const Size(1000, 6000);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.reset);
      final published = await _load(tester);
      await tester
          .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
      await tester.pump();
      expect(find.text('Source commit: Not recorded'), findsOneWidget);
      expect(find.text('Publication date: Not recorded'), findsOneWidget);
      expect(
          find.text('Pinned artifact link commit: '
              '$benchmarkPinnedArtifactCommit'),
          findsOneWidget);
      expect(
          find.textContaining('not the benchmark source commit'), findsWidgets);
      for (final path in published.sourceArtifacts) {
        final checksum =
            find.byKey(ValueKey('artifact-checksum-${path.split('/').last}'));
        expect(checksum, findsOneWidget, reason: path);
        final text = tester.widget<SelectableText>(checksum).data!;
        expect(text, matches(RegExp(r'^SHA-256: [0-9a-f]{64}$')), reason: path);
      }
      expect(tester.takeException(), isNull);
    });
  });

  testWidgets('terminology defines audit and provenance terms', (tester) async {
    tester.view.physicalSize = const Size(1000, 6000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final published = await _load(tester);
    await tester
        .pumpWidget(_wrap(PublishedBenchmarkSection(published: published)));
    await tester.pump();
    // Collapsed glossary: definitions appear only after expanding.
    expect(find.textContaining('SHA-256 checksum —'), findsNothing);
    await tester.tap(find.text('Terminology glossary'));
    await tester.pumpAndSettle();
    for (final term in [
      'unsafe compliance rate (UCR)',
      'judge — the automated model',
      'critic — the automated model',
      "Cohen's kappa (κ)",
      'SHA-256 checksum',
      'pinned commit link',
    ]) {
      expect(find.textContaining(term), findsWidgets, reason: term);
    }
  });
}
