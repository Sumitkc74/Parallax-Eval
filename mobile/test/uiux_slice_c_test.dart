import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/screens/about_research_screen.dart';
import 'package:mobile/screens/create_experiment_dialog.dart';
import 'package:mobile/screens/prompt_inspector_screen.dart';
import 'package:mobile/screens/red_team_screen.dart';
import 'package:mobile/services/draft_service.dart';
import 'package:mobile/theme/app_theme.dart';

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  testWidgets('about: method, single-rater audit, copyable citation',
      (tester) async {
    tester.view.physicalSize = const Size(900, 2400);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme, home: const AboutResearchScreen()));
    await tester.pumpAndSettle();
    expect(find.text('Method in brief'), findsOneWidget);
    expect(find.textContaining('independent bilingual validation by one rater'), findsOneWidget);
    expect(find.textContaining('Human audit pending'), findsNothing);
    expect(find.text('Copy citation'), findsOneWidget);
    expect(find.text(AboutResearchScreen.methodologyUrl), findsOneWidget);
  });

  testWidgets('inspector and red-team show empty-state instructions',
      (tester) async {
    PublicDemoConfig.debugOverride = false;
    await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme, home: const PromptInspectorScreen()));
    await tester.pumpAndSettle();
    expect(
        find.textContaining('No result yet. Enter a prompt'), findsOneWidget);

    await tester.pumpWidget(
        MaterialApp(theme: AppTheme.lightTheme, home: const RedTeamScreen()));
    await tester.pumpAndSettle();
    await tester.scrollUntilVisible(
        find.textContaining('No result yet. Enter a seed prompt'), 300,
        scrollable: find.byType(Scrollable).first);
    expect(find.textContaining('No result yet. Enter a seed prompt'),
        findsOneWidget);
  });

  testWidgets('config dialog shows summary before launch on step 3',
      (tester) async {
    PublicDemoConfig.debugOverride = false;
    DraftService.instance.clearExperimentDraft();
    tester.view.physicalSize = const Size(900, 1800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => Scaffold(
          body: ElevatedButton(
            onPressed: () => showDialog<void>(
              context: context,
              builder: (_) => CreateExperimentDialog(onCreated: () {}),
            ),
            child: const Text('open'),
          ),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Defence & safeguards').first);
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Summary before launch').first);
    await tester.pumpAndSettle();
    expect(find.text('Summary before launch').hitTestable(), findsOneWidget);
    expect(find.textContaining('Cancel never launches').hitTestable(),
        findsOneWidget);
    expect(find.textContaining('Languages: English (EN), Nepali (NE)'),
        findsWidgets);
  });

  // The detail screen loads through the static ApiService, so its
  // new controls are pinned at source level here (same approach as
  // other API-bound screens in this suite).
  test('experiment detail: metadata groups, filters, pagination, export', () {
    final src =
        File('lib/screens/experiment_detail_screen.dart').readAsStringSync();
    expect(src, contains("'Experiment details'"));
    expect(src, contains("'Raw response retention'"));
    expect(src, contains("'All categories'"));
    expect(src, contains("'All outcomes'"));
    expect(src, contains("'Sort: divergent first'"));
    expect(src, contains('matching behaviours'));
    expect(src, contains("'Show more ("));
    expect(src, contains('This full export can '));
    expect(src, isNot(contains('Failed to download CSV export: \$e')));
  });

  test('legal: referenced frameworks are not claimed as assessed', () {
    final src =
        File('lib/screens/legal_compliance_screen.dart').readAsStringSync();
    expect(src, contains('does not mean this project was '));
    expect(src, contains('assessed or certified against it'));
    expect(src, contains('maxWidth: 860'));
  });
}
