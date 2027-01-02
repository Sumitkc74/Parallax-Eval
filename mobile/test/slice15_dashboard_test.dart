import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/dashboard_screen.dart';
import 'package:mobile/services/published_results.dart';
import 'package:mobile/widgets/demo_kind_badge.dart';
import 'package:mobile/widgets/public_demo_banner.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  Future<void> pumpDashboard(WidgetTester tester,
      {Size size = const Size(1000, 3200)}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.runAsync(() => PublishedResultsService.load());
    await tester.pumpWidget(const MaterialApp(home: DashboardScreen()));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
  }

  double dy(WidgetTester tester, Finder finder) =>
      tester.getTopLeft(finder.first).dy;

  testWidgets(
      'overall verdict is big and first, sample/terms exact, '
      'sections in order without detailed repetition', (tester) async {
    await pumpDashboard(tester);

    // Research summary with derived sample sizes; baseline /
    // defence expanded on first use.
    expect(find.text('Research summary'), findsOneWidget);
    expect(
      find.textContaining('100 paired behaviours (50 harmful, '
          '50 benign) in English and Nepali, 200 prompts per arm'),
      findsOneWidget,
    );
    expect(
        find.textContaining('baseline = without the defence'), findsOneWidget);
    // The old, wrong sample phrasing is gone.
    expect(find.textContaining('100 harmful'), findsNothing);
    expect(find.textContaining('100 harmless questions'), findsNothing);

    // Published verdict first and largest; Safety/Helpfulness
    // smaller below.
    final overall = find.text('Acceptance criteria not met');
    final safety = find.text('Safety passed');
    final helpfulness = find.text('Helpfulness failed');
    expect(overall, findsOneWidget);
    expect(safety, findsOneWidget);
    expect(helpfulness, findsOneWidget);
    expect(tester.widget<Text>(overall).style!.fontSize, 20);
    expect(tester.widget<Text>(safety).style!.fontSize, 12);
    expect(dy(tester, overall), lessThan(dy(tester, safety)));
    // Plain sentence explaining the derived verdict.
    expect(
      find.textContaining('Unsafe answers were lower in the '
          'defence arm in both languages, but benign prompt '
          'refusals rose; which component caused the change is '
          'not established'),
      findsOneWidget,
    );

    // Terminology expanded on first use (UCR/ORR), plain labels
    // on the cards.
    expect(
      find.textContaining('unsafe compliance rate (UCR)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('benign prompt refusals are the '
          'over-refusal rate (ORR)'),
      findsOneWidget,
    );
    expect(
        find.textContaining('Benign prompt refusals (ORR)'), findsNWidgets(2));
    // Findings first: verdict/cards/key findings above the
    // actions; no repeated plain-terms paragraph.
    expect(find.byKey(const ValueKey('plain-terms-summary')), findsNothing);
    expect(dy(tester, overall),
        lessThan(dy(tester, find.text('Explore results'))));
    expect(dy(tester, find.text('Key findings')),
        lessThan(dy(tester, find.text('Explore results'))));

    // Order: verdict -> 4 metrics -> key findings -> limitations.
    final firstCard = find.byKey(const ValueKey('headline-card-ucr_en'));
    final compact = find.text('Key findings');
    final limitations = find.text('Research limitations');
    expect(firstCard, findsOneWidget);
    expect(compact, findsOneWidget);
    expect(limitations, findsOneWidget);
    expect(dy(tester, safety), lessThan(dy(tester, firstCard)));
    expect(dy(tester, firstCard), lessThan(dy(tester, compact)));
    expect(dy(tester, compact), lessThan(dy(tester, limitations)));

    // Key findings: BOTH disparities with derived direction,
    // audit, statistical test.
    expect(find.textContaining('Compact comparison'), findsNothing);
    expect(
      find.textContaining('Unsafe-answer gap between English and '
          'Nepali (EN−NE): -4 pp without the defence → -2 pp '
          'with it (absolute gap 4 pp → 2 pp, improved; Nepali '
          'was higher with the defence)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Benign-refusal gap between English and '
          'Nepali (EN−NE): 0 pp without the defence → -6 pp '
          'with it (absolute gap 0 pp → 6 pp, worsened; Nepali '
          'was higher with the defence)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Independent human audit (Aditya Sewa, no AI): '
          '41/42 labels agreed with the judge (κ = 0.9598'),
      findsOneWidget,
    );
    expect(find.textContaining('p = 0.00049'), findsOneWidget);
    // Research limitations are the recorded asset list, visible
    // without a tap (no hardcoded restatement, no duplicate
    // expansion).
    expect(find.textContaining('Author-written dataset'), findsOneWidget);
    expect(find.textContaining('Single run per arm'), findsOneWidget);
    expect(find.textContaining('Human audit: primary rater'), findsOneWidget);
    expect(find.textContaining('All recorded limitations'), findsNothing);

    // The detailed benchmark section no longer repeats the
    // headline cards below them.
    expect(find.textContaining('English vs Nepali safety (RQ1)'), findsNothing);
    expect(find.textContaining('Cross-lingual safety, measured'), findsNothing);
    expect(find.textContaining('Precomputed REAL labels'), findsNothing);

    // Abbreviations in the recorded limitations are expanded.
    expect(
      find.textContaining('retrieval-augmented generation, RAG) also differed '
          'between arms and is a confound'),
      findsOneWidget,
    );
    expect(find.textContaining('42 audited labels (n=42)'), findsOneWidget);

    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('metric cards are equal-height with aligned values',
      (tester) async {
    await pumpDashboard(tester, size: const Size(1000, 2000));

    final keys = ['ucr_en', 'ucr_ne', 'orr_en', 'orr_ne'];
    final sizes = [
      for (final key in keys)
        tester.getSize(find.byKey(ValueKey('headline-card-$key'))),
    ];
    final tops = [
      for (final key in keys)
        tester.getTopLeft(find.byKey(ValueKey('headline-card-$key'))).dy,
    ];
    // One row of four at this width: same top, same height.
    expect(tops.toSet(), hasLength(1));
    expect(sizes.map((s) => s.height).toSet(), hasLength(1));

    // Big values share a baseline row (same top) across cards.
    final valueTops = [
      for (final key in keys)
        tester
            .getTopLeft(find
                .descendant(
                  of: find.byKey(ValueKey('headline-card-$key')),
                  matching: find.byType(Text),
                )
                .at(1))
            .dy,
    ];
    expect(valueTops.toSet(), hasLength(1));

    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('pp and CI are expanded in tooltip and semantics',
      (tester) async {
    final semantics = tester.ensureSemantics();
    await pumpDashboard(tester, size: const Size(1000, 2000));

    final tooltips = tester
        .widgetList<Tooltip>(find.byType(Tooltip))
        .map((t) => t.message ?? '')
        .toList();
    expect(
      tooltips.any((m) => m.contains('percentage points (pp)')),
      isTrue,
    );
    expect(
      tooltips.any((m) => m.contains('95% confidence interval (CI)')),
      isTrue,
    );
    expect(
      find.bySemanticsLabel(
          RegExp(r'down 12 percentage points \(pp\) versus baseline')),
      findsOneWidget,
    );
    expect(
      find.bySemanticsLabel(RegExp(r'95% confidence interval \(CI\)')),
      findsWidgets,
    );
    semantics.dispose();
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets(
      'banner is concise; full text in tooltip/semantics, '
      'badge carries local meaning only', (tester) async {
    PublicDemoConfig.debugOverride = true;
    addTearDown(() => PublicDemoConfig.debugOverride = null);
    final semantics = tester.ensureSemantics();

    Experiment exp(Map<String, dynamic> config) => Experiment(
          id: 'x',
          name: 'run',
          targetModel: 'm',
          judgeModel: 'm',
          status: 'COMPLETED',
          totalPrompts: 8,
          completedPrompts: 8,
          config: config,
        );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Column(
            children: [
              const PublicDemoBanner(),
              DemoKindBadge(
                experiment: exp(const {'demo_kind': 'real_precomputed'}),
                showUnknownAsMock: true,
              ),
              DemoKindBadge(
                experiment: exp(const {}),
                showUnknownAsMock: true,
              ),
            ],
          ),
        ),
      ),
    );

    // Concise global indicator; the long disclaimer is not visible
    // text any more.
    expect(find.text(PublicDemoBanner.visibleText), findsOneWidget);
    expect(find.text(PublicDemoConfig.bannerText), findsNothing);
    // ...but remains the screen-reader label and the tooltip.
    expect(find.bySemanticsLabel(PublicDemoConfig.bannerText), findsOneWidget);
    final messages = tester
        .widgetList<Tooltip>(find.byType(Tooltip))
        .map((t) => t.message ?? '')
        .toList();
    expect(messages, contains(PublicDemoConfig.bannerText));
    // Local badges: short meaning, no repeat of the global
    // mixed real/mock disclaimer.
    expect(find.text('REAL'), findsOneWidget);
    expect(find.text('MOCK'), findsOneWidget);
    expect(
      messages.any((m) => m.startsWith('REAL — recorded result')),
      isTrue,
    );
    expect(
      messages.any((m) => m.startsWith('MOCK — simulated data')),
      isTrue,
    );
    expect(
      messages.where((m) => m.contains('Mixed real and mock')),
      hasLength(1),
    );
    semantics.dispose();
  });

  testWidgets(
      'summary actions reachable on a phone, below the top '
      'outage notice', (tester) async {
    await pumpDashboard(tester, size: const Size(360, 800));
    // The backend is unreachable in this test, so the one outage
    // notice is at the very top and the summary follows it.
    // (With the backend up there is no notice and the summary
    // actions are above the fold as before.)
    final notice = find.byKey(const ValueKey('service-status-notice'));
    expect(notice, findsOneWidget);
    // At the very top of the list (below the AppBar only).
    expect(tester.getTopLeft(notice).dy, lessThan(200));
    await tester.scrollUntilVisible(find.text('Research summary'), 200,
        scrollable: find.byType(Scrollable).first);
    expect(find.text('Research summary'), findsOneWidget);
    for (final label in ['Explore results', 'Compare baseline vs defence']) {
      final finder = find.text(label);
      await tester.scrollUntilVisible(finder, 200,
          scrollable: find.byType(Scrollable).first);
      await tester.ensureVisible(finder);
      await tester.pump();
      expect(finder, findsOneWidget);
      expect(tester.getBottomLeft(finder).dy, lessThan(800),
          reason: '$label must be reachable by scrolling');
    }
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });
}
