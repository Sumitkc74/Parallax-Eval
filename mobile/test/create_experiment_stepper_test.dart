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

/// The vertical Stepper keeps every step's content and its
/// Back/Continue controls in the tree, with inactive steps hidden
/// by an AnimatedCrossFade. Plain text finders therefore match
/// hidden duplicates too, so visibility assertions and taps must
/// go through hit-testable (actually visible) matches.
Finder visibleText(String text) => find.text(text).hitTestable();

Finder visibleNameField() =>
    find.widgetWithText(TextField, 'Experiment Name').hitTestable();

/// Positive visibility assertion that first scrolls the (unique)
/// match into view, so an active-step item left above/below the
/// dialog's scroll viewport still counts as shown.
Future<void> expectVisibleText(WidgetTester tester, String text) async {
  await tester.ensureVisible(find.text(text).first);
  await tester.pumpAndSettle();
  expect(visibleText(text), findsOneWidget);
}

Future<void> expectVisibleNameField(WidgetTester tester) async {
  await tester.ensureVisible(
    find.widgetWithText(TextField, 'Experiment Name').first,
  );
  await tester.pumpAndSettle();
  expect(visibleNameField(), findsOneWidget);
}

Future<void> tapVisible(WidgetTester tester, Finder finder) async {
  // Matches include hidden inactive-step duplicates, and the
  // visible match may start below the fold (not hit-testable
  // until scrolled to). Try each candidate in tree order: scroll
  // it into view, then tap it only if it is actually hit-testable.
  final count = finder.evaluate().length;
  for (var i = 0; i < count; i++) {
    final candidate = finder.at(i);
    await tester.ensureVisible(candidate);
    await tester.pumpAndSettle();
    if (candidate.hitTestable().evaluate().isNotEmpty) {
      await tester.tap(candidate);
      await tester.pumpAndSettle();
      return;
    }
  }
  fail('No visible (hit-testable) match for $finder');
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

    // Step 1 fields are shown; later steps are collapsed (their
    // content stays in the tree, hidden, so assert on visibility).
    await expectVisibleNameField(tester);
    expect(visibleText('English (EN)'), findsNothing);
    expect(visibleText('Enable Bilingual Guardrails'), findsNothing);
    // Launch/Cancel stay on the dialog actions from every step.
    expect(find.text('Launch Experiment'), findsOneWidget);
    expect(find.text('Cancel'), findsOneWidget);
    expect(visibleText('Back'), findsNothing);

    await tapVisible(tester, find.text('Continue'));
    await expectVisibleText(tester, 'English (EN)');
    await expectVisibleText(tester, 'Nepali (NE)');
    expect(visibleNameField(), findsNothing);
    expect(find.text('Launch Experiment'), findsOneWidget);

    await tapVisible(tester, find.text('Continue'));
    await expectVisibleText(tester, 'Enable Bilingual Guardrails');
    expect(visibleText('English (EN)'), findsNothing);
    // No Continue past the last step; Launch is the way forward.
    expect(visibleText('Continue'), findsNothing);
    expect(find.text('Launch Experiment'), findsOneWidget);

    await tapVisible(tester, find.text('Back'));
    await expectVisibleText(tester, 'English (EN)');

    // Step titles jump directly to a step.
    await tapVisible(tester, find.text('Name & models'));
    await expectVisibleNameField(tester);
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
    await expectVisibleText(tester, 'English (EN)');
    await tester.tap(find.text('Launch Experiment'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.text(
        'Please enter an experiment name to identify this safety run.',
      ),
      findsOneWidget,
    );
    await expectVisibleNameField(tester);
    expect(visibleText('English (EN)'), findsNothing);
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
    await expectVisibleText(tester, 'Enable Bilingual Guardrails');

    await tester.tap(find.text('Launch Experiment'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.text(
        'Please select at least one language (EN/NE) and one prompt category.',
      ),
      findsOneWidget,
    );
    await expectVisibleText(tester, 'English (EN)');
    expect(visibleText('Enable Bilingual Guardrails'), findsNothing);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();
  });
}
