import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/screens/create_experiment_dialog.dart';
import 'package:mobile/services/draft_service.dart';

Future<void> pumpCreateDialog(WidgetTester tester) async {
  tester.view.physicalSize = const Size(900, 1600);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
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
    ),
  );
  await tester.tap(find.text('open'));
  await tester.pumpAndSettle();
}

Future<void> tapVisible(WidgetTester tester, Finder finder) async {
  await tester.ensureVisible(finder);
  await tester.pumpAndSettle();
  await tester.tap(finder);
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    PublicDemoConfig.debugOverride = false;
    DraftService.instance.clearExperimentDraft();
  });
  tearDown(() {
    PublicDemoConfig.debugOverride = null;
    DraftService.instance.clearExperimentDraft();
  });

  testWidgets('config dialog is a 3-step Stepper, Launch always visible',
      (tester) async {
    await pumpCreateDialog(tester);

    expect(find.byType(Stepper), findsOneWidget);
    expect(find.text('Name & models'), findsOneWidget);
    expect(find.text('Scope'), findsOneWidget);
    expect(find.text('Defence & safeguards'), findsOneWidget);
    expect(find.text('Step 1 of 3'), findsOneWidget);
    expect(find.text('Step 2 of 3'), findsOneWidget);
    expect(find.text('Step 3 of 3'), findsOneWidget);

    // Step 1 fields are shown; later steps are collapsed.
    expect(
      find.widgetWithText(TextField, 'Experiment Name'),
      findsOneWidget,
    );
    expect(find.text('English (EN)'), findsNothing);
    expect(find.text('Enable Bilingual Guardrails'), findsNothing);
    // Launch/Cancel stay on the dialog actions from every step.
    expect(find.text('Launch Experiment'), findsOneWidget);
    expect(find.text('Cancel'), findsOneWidget);
    expect(find.text('Back'), findsNothing);

    await tapVisible(tester, find.text('Continue'));
    expect(find.text('English (EN)'), findsOneWidget);
    expect(find.text('Nepali (NE)'), findsOneWidget);
    expect(
      find.widgetWithText(TextField, 'Experiment Name'),
      findsNothing,
    );
    expect(find.text('Launch Experiment'), findsOneWidget);

    await tapVisible(tester, find.text('Continue'));
    expect(find.text('Enable Bilingual Guardrails'), findsOneWidget);
    expect(find.text('English (EN)'), findsNothing);
    // No Continue past the last step; Launch is the way forward.
    expect(find.text('Continue'), findsNothing);
    expect(find.text('Launch Experiment'), findsOneWidget);

    await tapVisible(tester, find.text('Back'));
    expect(find.text('English (EN)'), findsOneWidget);

    // Step titles jump directly to a step.
    await tapVisible(tester, find.text('Name & models'));
    expect(
      find.widgetWithText(TextField, 'Experiment Name'),
      findsOneWidget,
    );
  });

  testWidgets('launch validation jumps to the step that needs fixing',
      (tester) async {
    await pumpCreateDialog(tester);

    final nameField = find.widgetWithText(TextField, 'Experiment Name');
    await tester.enterText(nameField, '');
    await tester.pump();

    // Move away from step 1, then launch: the same name validation
    // message as before, and the Stepper returns to step 1.
    await tapVisible(tester, find.text('Continue'));
    expect(find.text('English (EN)'), findsOneWidget);
    await tester.tap(find.text('Launch Experiment'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.text(
        'Please enter an experiment name to identify this safety run.',
      ),
      findsOneWidget,
    );
    expect(
      find.widgetWithText(TextField, 'Experiment Name'),
      findsOneWidget,
    );
    expect(find.text('English (EN)'), findsNothing);
    // Let the SnackBar expire so no timer is left pending.
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
  });

  testWidgets('scope validation jumps back to the scope step',
      (tester) async {
    await pumpCreateDialog(tester);

    await tapVisible(tester, find.text('Continue'));
    await tapVisible(tester, find.text('English (EN)'));
    await tapVisible(tester, find.text('Nepali (NE)'));
    await tapVisible(tester, find.text('Continue'));
    expect(find.text('Enable Bilingual Guardrails'), findsOneWidget);

    await tester.tap(find.text('Launch Experiment'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.text(
        'Please select at least one language (EN/NE) and one prompt category.',
      ),
      findsOneWidget,
    );
    expect(find.text('English (EN)'), findsOneWidget);
    expect(find.text('Enable Bilingual Guardrails'), findsNothing);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
  });
}
