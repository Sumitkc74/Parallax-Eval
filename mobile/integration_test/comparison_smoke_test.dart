// Smoke integration test: comparison auto-display + overall
// verdict, with an injected loader so no backend is needed.
// Run on a device/browser with:
//   flutter test integration_test/comparison_smoke_test.dart
// (or `flutter drive` for web). The full app entry point is not
// used because it wakes/loads from the live API on startup.
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/screens/comparison_screen.dart';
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
      config: const {'demo_kind': 'real_precomputed'},
    );

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('comparison smoke: recommended pair auto-displays',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: ComparisonScreen(
        completedExperiments: [
          _exp('base'),
          _exp('def', strategy: 'HYBRID'),
        ],
        comparisonLoader: (baseline, candidate) async => {
          'safety_gate_passed': true,
          'helpfulness_gate_passed': true,
          'overall_gate_passed': true,
          'summary': 'Smoke comparison.',
          'total_regressions': 0,
          'total_improvements': 2,
          'metrics_by_language': <String, dynamic>{},
        },
      ),
    ));
    await tester.pumpAndSettle();
    expect(find.textContaining('Overall verdict: PASSED'), findsOneWidget);
    expect(find.text('Structured statistics table'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
