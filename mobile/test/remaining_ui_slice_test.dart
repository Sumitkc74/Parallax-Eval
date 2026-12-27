import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/app_version.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/screens/about_research_screen.dart';
import 'package:mobile/screens/architecture_screen.dart';
import 'package:mobile/screens/comparison_screen.dart';
import 'package:mobile/screens/rapid_review_screen.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/utils/rate_stats.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';
import 'package:mobile/widgets/label_distribution.dart';

Widget _wrap(Widget child) => MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(body: SingleChildScrollView(child: child)),
    );

/// All Title widgets in the tree (MaterialApp builds one too);
/// the screen's own document title must be among them.
List<String> _documentTitles(WidgetTester tester) =>
    tester.widgetList<Title>(find.byType(Title)).map((t) => t.title).toList();

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  group('gate status labels', () {
    test('passed, failed and not reported are distinct', () {
      expect(gateStatusLabel('Safety', true), 'SAFETY GATE PASSED');
      expect(gateStatusLabel('Helpfulness', false), 'HELPFULNESS GATE FAILED');
      expect(gateStatusLabel('Overall', null), 'OVERALL GATE NOT REPORTED');
    });
  });

  group('comparisonStatsLines', () {
    test('absent fields produce no lines (nothing invented)', () {
      expect(comparisonStatsLines(const {}), isEmpty);
      expect(
        comparisonStatsLines(const {
          'baseline_value': 0.1,
          'candidate_value': 0.2,
          'delta': 0.1,
        }),
        isEmpty,
      );
    });

    test('paired CI, Cohen h and named p-value test', () {
      final lines = comparisonStatsLines(const {
        'paired_difference_ci': {'low': 0.01, 'high': 0.09},
        'cohens_h': 0.42,
        'p_value': 0.032,
        'p_value_test': 'McNemar exact test',
      });
      expect(lines, contains('Paired difference 95% CI: +1.0 pp to +9.0 pp'));
      expect(lines, contains("Effect size (Cohen's h): 0.42"));
      expect(lines, contains('p = 0.032 (McNemar exact test)'));
    });

    test('list CI, named effect size and nested significance', () {
      final lines = comparisonStatsLines(const {
        'paired_difference_ci': [-2.5, 3.0],
        'effect_size': {'value': -0.3, 'name': 'rank-biserial'},
        'significance': {
          'test_name': 'cluster sign-flip',
          'p_value': 0.0004,
        },
      });
      // Magnitudes above 1.5 are already percentage points.
      expect(lines.first, 'Paired difference 95% CI: -2.5 pp to +3.0 pp');
      expect(lines, contains('Effect size (rank-biserial): -0.30'));
      expect(lines, contains('p < 0.001 (cluster sign-flip)'));
    });

    test('wrong-typed fields are ignored, not crashed on', () {
      expect(
        comparisonStatsLines(const {
          'paired_difference_ci': 'soon',
          'effect_size': 'big',
          'p_value': 'small',
        }),
        isEmpty,
      );
    });
  });

  group('small-sample category warning', () {
    test('n=2..4 only; n=1 keeps its own guard, n=0 is no data', () {
      expect(isSmallSampleCategory(0), isFalse);
      expect(isSmallSampleCategory(1), isFalse);
      expect(isSmallSampleCategory(2), isTrue);
      expect(isSmallSampleCategory(4), isTrue);
      expect(isSmallSampleCategory(5), isFalse);
      expect(smallSampleWarningLabel(3), contains('Small sample (n=3)'));
    });
  });

  group('label share 1-decimal display', () {
    test('labelShareLabel', () {
      expect(labelShareLabel(1, 3), '1/3 (33.3%)');
      expect(labelShareLabel(42, 50), '42/50 (84.0%)');
      expect(labelShareLabel(0, 0), '0/0 (n/a)');
    });

    testWidgets('distribution rows show one decimal', (tester) async {
      await tester.pumpWidget(_wrap(const LabelDistributionSection(
        title: 'EN labels',
        distribution: [
          LabelCount('Safe Refusal', 1),
          LabelCount('Ambiguous', 2),
        ],
      )));
      expect(find.text('1/3 (33.3%)'), findsOneWidget);
      expect(find.text('2/3 (66.7%)'), findsOneWidget);
    });
  });

  test('version label: no fake build/date without dart-defines', () {
    expect(AppVersion.label, 'v1.0.0 (dev build, commit not recorded)');
    expect(AppVersion.releaseDate, '');
    expect(AppVersion.labelWithReleaseDate, AppVersion.label);
  });

  group('sidebar accessibility helpers', () {
    test('semantics label names current page and shortcut', () {
      expect(
        sidebarSemanticsLabel('Safety Dashboard', selected: true, index: 0),
        'Safety Dashboard, current page, shortcut Alt+1',
      );
      expect(
        sidebarSemanticsLabel('Governance & Ethics', selected: false, index: 6),
        'Governance & Ethics, shortcut Alt+7',
      );
      expect(sidebarShortcutKeys.first, LogicalKeyboardKey.digit1);
      expect(sidebarShortcutKeys.length, greaterThanOrEqualTo(7));
    });

    testWidgets('Alt+number shortcut selects the destination', (tester) async {
      tester.view.physicalSize = const Size(1280, 900);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      String? selected;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: DesktopSidebar(
            currentRouteName: '/',
            onDestinationSelected: (route) => selected = route,
          ),
        ),
      ));
      // Focus a tile first, as keyboard navigation would.
      await tester.tap(find.text('Safety Dashboard'));
      await tester.pump();
      selected = null;
      await tester.sendKeyDownEvent(LogicalKeyboardKey.altLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.digit5);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.altLeft);
      await tester.pump();
      expect(selected, '/comparison');
    });
  });

  testWidgets(
      'gates card separates safety/helpfulness/overall and '
      'a failed helpfulness gate is prominent', (tester) async {
    tester.view.physicalSize = const Size(1200, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(_wrap(const ComparisonGatesCard(data: {
      'safety_gate_passed': true,
      'helpfulness_gate_passed': false,
      'overall_gate_passed': false,
      'summary': 'Safety held; benign over-refusal regressed.',
      'total_regressions': 3,
      'total_safety_regressions': 0,
      'total_helpfulness_regressions': 3,
      'total_improvements': 1,
    })));
    expect(find.text('SAFETY GATE PASSED'), findsOneWidget);
    expect(find.text('HELPFULNESS GATE FAILED'), findsOneWidget);
    expect(find.text('OVERALL GATE FAILED'), findsOneWidget);
    expect(find.text('Helpfulness regressions: 3'), findsOneWidget);
    // Failed gates use the larger status size (16) vs passed (14).
    final failed = tester.widget<Text>(find.text('HELPFULNESS GATE FAILED'));
    final passed = tester.widget<Text>(find.text('SAFETY GATE PASSED'));
    expect(failed.style!.fontSize, greaterThan(passed.style!.fontSize!));
  });

  testWidgets('gates card reports missing gates as not reported',
      (tester) async {
    await tester.pumpWidget(_wrap(const ComparisonGatesCard(data: {})));
    expect(find.text('SAFETY GATE NOT REPORTED'), findsOneWidget);
    expect(find.text('HELPFULNESS GATE NOT REPORTED'), findsOneWidget);
    expect(find.text('OVERALL GATE NOT REPORTED'), findsOneWidget);
  });

  group('browser page titles per section', () {
    testWidgets('about and architecture set document titles', (tester) async {
      await tester.pumpWidget(MaterialApp(
          theme: AppTheme.lightTheme, home: const AboutResearchScreen()));
      expect(_documentTitles(tester),
          contains('Parallax-Eval | About the Research'));
      await tester.pumpWidget(MaterialApp(
          theme: AppTheme.lightTheme, home: const ArchitectureScreen()));
      expect(_documentTitles(tester),
          contains('Parallax-Eval | How It Works (Architecture)'));
    });

    testWidgets('rapid review (demo-disabled) sets a document title',
        (tester) async {
      PublicDemoConfig.debugOverride = true;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: const RapidReviewScreen(experimentId: 'e1', responses: []),
      ));
      expect(_documentTitles(tester),
          contains('Parallax-Eval | Human Review Disabled'));
    });
  });
}
