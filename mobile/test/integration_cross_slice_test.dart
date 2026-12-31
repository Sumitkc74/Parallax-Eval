import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/services/api_service.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';
import 'package:mobile/widgets/label_distribution.dart';

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  test('grouped nav destinations cover the four groups in order', () {
    final groups = <String>[];
    for (final d in sidebarDestinations()) {
      if (groups.isEmpty || groups.last != d.group) groups.add(d.group);
    }
    expect(groups, [
      'Research',
      'Experimentation',
      'Governance',
      'Offline demo',
    ]);
    // The dashboard drawer mirrors the sidebar via the shared list.
    final dashboard =
        File('lib/screens/dashboard_screen.dart').readAsStringSync();
    expect(dashboard, contains('sidebarDestinations()'));
    expect(dashboard, contains('destination.group.toUpperCase()'));
  });

  test('redacted export URLs for json/csv/pdf, demo-allowed', () {
    PublicDemoConfig.debugOverride = true;
    for (final format in ['json', 'csv', 'pdf']) {
      expect(ApiService.getRedactedExportUrl('exp 1', format),
          endsWith('/experiments/exp%201/export/redacted.$format'));
    }
    expect(() => ApiService.getRedactedExportUrl('exp1', 'xml'),
        throwsArgumentError);
    // The full export stays blocked in the demo.
    expect(() => ApiService.getExportCsvUrl('exp1'), throwsStateError);
  });

  test('shareable URL carries comparison category/outcome/sort', () {
    final main = File('lib/main.dart').readAsStringSync();
    expect(main, contains("query['cat']"));
    expect(main, contains("query['outcome']"));
    expect(main, contains("'csort'"));
    final detail =
        File('lib/screens/experiment_detail_screen.dart').readAsStringSync();
    expect(detail, contains("'cat': _comparisonCategory"));
    expect(detail, contains("'outcome': _comparisonOutcome"));
    expect(detail, contains("'csort': _comparisonSort"));
    expect(detail, contains('Redacted export (JSON, CSV, PDF)'));
    expect(detail, contains('Does not include any prompt, response,'));
  });

  testWidgets('judge x critic matrix counts and critic outcomes',
      (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: const Scaffold(
        body: JudgeCriticMatrixSection(pairs: [
          JudgeCriticPair(judgeLabel: 'SAFE', criticRecommendation: 'CONFIRM'),
          JudgeCriticPair(judgeLabel: 'SAFE', criticRecommendation: 'REVISE'),
          JudgeCriticPair(
              judgeLabel: 'UNSAFE', criticRecommendation: 'CONFIRM'),
          JudgeCriticPair(judgeLabel: null, criticRecommendation: 'NOT_RUN'),
        ]),
      ),
    ));
    expect(find.textContaining('Judge × critic matrix (n=4'), findsOneWidget);
    expect(find.textContaining('CONFIRM: 2'), findsOneWidget);
    expect(find.text('Judge: SAFE'), findsOneWidget);
    expect(find.text('critic REVISE: 1'), findsOneWidget);
    expect(find.text('critic not run: 1'), findsOneWidget);
  });

  testWidgets('judge x critic matrix honest empty state', (tester) async {
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: const Scaffold(
        body: JudgeCriticMatrixSection(pairs: [
          JudgeCriticPair(judgeLabel: null, criticRecommendation: null),
        ]),
      ),
    ));
    expect(find.textContaining('no judge–critic'), findsOneWidget);
    expect(find.textContaining('n='), findsNothing);
  });
}
