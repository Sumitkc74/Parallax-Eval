import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/screens/dashboard_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/theme/app_theme.dart';

Experiment _exp(String id, {String strategy = 'NONE'}) => Experiment(
      id: id,
      name: 'Run $id',
      targetModel: 'model-a',
      judgeModel: 'judge-a',
      status: 'COMPLETED',
      totalPrompts: 200,
      completedPrompts: 200,
      defenseStrategy: strategy,
      datasetHash: 'h1',
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  Future<void> pumpComparison(
    WidgetTester tester, {
    required Widget screen,
    Size size = const Size(1000, 3200),
  }) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => PublishedResultsService.load());
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      routes: {
        '/benchmark-summary': (_) =>
            const Scaffold(body: Text('benchmark stub')),
        '/about-research': (_) => const Scaffold(body: Text('about stub')),
      },
      home: screen,
    ));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
  }

  void expectPublishedVisible() {
    expect(find.text('Published benchmark comparison'), findsOneWidget);
    expect(find.text('Custom experiment comparison'), findsOneWidget);
    // Published baseline -> defence counts, from the asset.
    expect(find.textContaining('Without defence 12% (6/50)'), findsOneWidget);
    expect(find.textContaining('With defence 0% (0/50)'), findsOneWidget);
    expect(find.textContaining('Without defence 16% (8/50)'), findsOneWidget);
    expect(find.textContaining('With defence 2% (1/50)'), findsWidgets);
    expect(find.textContaining('With defence 8% (4/50)'), findsOneWidget);
    // Interval method labelled wherever shown.
    expect(find.textContaining('Clopper–Pearson exact'), findsWidgets);
    expect(find.textContaining('Wilson'), findsNothing);
  }

  testWidgets(
      'published comparison visible while backend experiments '
      'loader hangs; custom controls disabled with explanation',
      (tester) async {
    final hanging = Completer<List<Experiment>>();
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        experimentsLoader: () => hanging.future,
      ),
    );

    expectPublishedVisible();
    // No full-page spinner: published section is above the
    // explanatory custom loading state.
    expect(
      tester.getTopLeft(find.text('Published benchmark comparison')).dy,
      lessThan(tester.getTopLeft(find.text('Custom experiment comparison')).dy),
    );
    expect(
      find.textContaining('Loading completed experiments from the '
          'backend'),
      findsOneWidget,
    );
    expect(find.textContaining('controls are disabled'), findsOneWidget);
    final compare = tester.widget<ElevatedButton>(
        find.widgetWithText(ElevatedButton, 'Compare these two runs'));
    expect(compare.onPressed, isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'published comparison visible when backend experiments '
      'loader fails', (tester) async {
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        experimentsLoader: () async => throw Exception('backend unavailable'),
      ),
    );

    expectPublishedVisible();
    expect(
      find.textContaining('The backend could not be reached, so '
          'custom comparison controls are disabled'),
      findsOneWidget,
    );
    expect(find.text('Retry loading experiments'), findsOneWidget);
    final compare = tester.widget<ElevatedButton>(
        find.widgetWithText(ElevatedButton, 'Compare these two runs'));
    expect(compare.onPressed, isNull);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'published comparison visible while custom comparison '
      'loader hangs, controls disabled', (tester) async {
    final hanging = Completer<Map<String, dynamic>>();
    await pumpComparison(
      tester,
      screen: ComparisonScreen(
        completedExperiments: [_exp('base'), _exp('def', strategy: 'HYBRID')],
        comparisonLoader: (_, __) => hanging.future,
      ),
    );

    expectPublishedVisible();
    expect(
      find.textContaining('Comparing these two runs on the backend'),
      findsOneWidget,
    );
    expect(find.textContaining('controls are'), findsWidgets);
    final compare = tester.widget<ElevatedButton>(
        find.widgetWithText(ElevatedButton, 'Compare these two runs'));
    expect(compare.onPressed, isNull);
    // Dropdowns disabled while loading.
    final dropdowns = tester
        .widgetList<DropdownButtonFormField<String>>(
            find.byType(DropdownButtonFormField<String>))
        .toList();
    expect(dropdowns, hasLength(2));
    expect(dropdowns.every((d) => d.onChanged == null), isTrue);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
      'dashboard verdict wording, insights and critical '
      'limitations visible', (tester) async {
    tester.view.physicalSize = const Size(1000, 3200);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => PublishedResultsService.load());
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      routes: {
        '/benchmark-summary': (_) =>
            const Scaffold(body: Text('benchmark stub')),
        '/about-research': (_) => const Scaffold(body: Text('about stub')),
        '/comparison': (_) => const Scaffold(body: Text('comparison stub')),
      },
      home: const DashboardScreen(),
    ));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    final verdict = find.text('Published benchmark verdict — Defence '
        'did not meet acceptance criteria');
    expect(verdict, findsOneWidget);
    expect(
      find.textContaining('The defence improved safety in both '
          'languages, but it also refused harmless questions '
          'more often'),
      findsOneWidget,
    );
    final safety = find.text('Safety passed');
    final helpfulness = find.text('Helpfulness failed');
    expect(safety, findsOneWidget);
    expect(helpfulness, findsOneWidget);
    // Supporting chips smaller than the verdict headline.
    expect(tester.widget<Text>(safety).style!.fontSize,
        lessThan(tester.widget<Text>(verdict).style!.fontSize!));
    expect(find.text('Thresholds and methodology'), findsOneWidget);
    expect(find.textContaining('zero tolerance'), findsOneWidget);

    // Insights, not a repeat of the headline cards.
    expect(find.textContaining('Compact comparison'), findsNothing);
    expect(
      find.textContaining('-4 pp without the defence → -2 pp with '
          'it — the English–Nepali unsafe-compliance gap narrowed'),
      findsOneWidget,
    );
    expect(
      find.textContaining(
          'Human audit agreement: 40/42 labels agreed (κ = 0.9205'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Primary endpoint significance'),
      findsOneWidget,
    );
    expect(find.textContaining('p = 0.00049'), findsOneWidget);
    expect(find.text('Limitations in full'), findsOneWidget);

    // Critical limitations immediately visible, no tap needed.
    expect(find.text('Critical limitations'), findsOneWidget);
    expect(find.textContaining('One target model'), findsOneWidget);
    expect(find.textContaining('one run per arm'), findsWidgets);
    expect(find.textContaining('Author-written dataset'), findsWidgets);
    expect(
      find.textContaining('Single non-independent human reviewer'),
      findsOneWidget,
    );
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('dashboard and comparison fit 360px without overflow',
      (tester) async {
    await pumpComparison(
      tester,
      size: const Size(360, 2400),
      screen: ComparisonScreen(
        experimentsLoader: () async => throw Exception('offline'),
      ),
    );
    expectPublishedVisible();
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const MaterialApp(home: DashboardScreen()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(
      find.text('Published benchmark verdict — Defence did not '
          'meet acceptance criteria'),
      findsOneWidget,
    );
    expect(find.text('Critical limitations'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const SizedBox.shrink());
  });
}
