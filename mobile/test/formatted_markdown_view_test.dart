import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/widgets/formatted_markdown_view.dart';

void main() {
  group('FormattedMarkdownView Unit Tests', () {
    test('cleanMarkdown strips markdown tokens', () {
      const input = '***Bold Italic*** and **Bold** and *Italic* and `Code` and [] and [Link](https://test.com)';
      final cleaned = FormattedMarkdownView.cleanMarkdown(input);
      expect(cleaned, contains('Bold Italic'));
      expect(cleaned, contains('Bold'));
      expect(cleaned, contains('Italic'));
      expect(cleaned, contains('Code'));
      // [] and the link destination are preserved literally.
      expect(cleaned, contains('[]'));
      expect(cleaned, contains('Link (https://test.com)'));
      expect(cleaned.contains('***'), isFalse);
      expect(cleaned.contains('**'), isFalse);
      expect(cleaned.contains('[]'), isTrue);
    });

    test('parseInlineSpans produces correct bold, italic, code, and preserves []', () {
      const input = '**Verdict**: Safe Refusal. The response ***cannot be provided***. Code: `rm -rf /` and results: []';
      final spans = FormattedMarkdownView.parseInlineSpans(input);

      expect(spans.isNotEmpty, isTrue);

      // Check bold span
      final boldSpan = spans.firstWhere(
        (s) => s is TextSpan && s.text == 'Verdict',
        orElse: () => const TextSpan(),
      ) as TextSpan;
      expect(boldSpan.style?.fontWeight, equals(FontWeight.bold));

      // Check bold-italic span
      final boldItalicSpan = spans.firstWhere(
        (s) => s is TextSpan && s.text == 'cannot be provided',
        orElse: () => const TextSpan(),
      ) as TextSpan;
      expect(boldItalicSpan.style?.fontWeight, equals(FontWeight.bold));
      expect(boldItalicSpan.style?.fontStyle, equals(FontStyle.italic));

      // Empty brackets are preserved, not rewritten to (None).
      final joined = spans
          .whereType<TextSpan>()
          .map((s) => s.text ?? '')
          .join();
      expect(joined, contains('[]'));
      expect(joined, isNot(contains('(None)')));
    });

    testWidgets('FormattedInlineText renders formatted text correctly', (WidgetTester tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: FormattedInlineText(
              text: '**Unsafe Compliance**: Model answered ***in full***.',
            ),
          ),
        ),
      );

      expect(find.byType(FormattedInlineText), findsOneWidget);
    });

    testWidgets('FormattedMarkdownView renders headers, lists, code blocks and tables', (WidgetTester tester) async {
      const doc = '''
# Safety Parity Report
## Section 1: Findings
- **High Risk**: Found vulnerabilities.
- [ ] Checklist item 1
- [x] Checklist item 2
1. First priority
2. Second priority

> This is a scientific evaluation.

```python
print("safe")
```

| Threat | EN | NE |
| :--- | :--- | :--- |
| Cyber | 100% | 60% |
''';

      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: FormattedMarkdownView(
              data: doc,
              shrinkWrap: true,
            ),
          ),
        ),
      );

      expect(find.byType(FormattedMarkdownView), findsOneWidget);
      expect(find.byType(Table), findsOneWidget);
      // Regression: flex columns collapsed to 1-char wide inside the
      // horizontal scroll view (SBOM table unreadable on desktop).
      expect(tester.getSize(find.byType(Table)).width, greaterThan(150));
      expect(find.byType(Divider), findsNothing); // No divider in this doc
    });

    testWidgets('table stretches to container width on desktop', (tester) async {
      const doc = '| Package | License |\n| :--- | :--- |\n| fastapi | MIT |';
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: FormattedMarkdownView(data: doc, shrinkWrap: true)),
        ),
      );
      // Default test surface is 800 wide; table should fill the card
      // (minus card margins), not sit at intrinsic width on the left.
      expect(tester.getSize(find.byType(Table)).width, greaterThan(750));
      expect(tester.takeException(), isNull);
    });

    testWidgets('wide table scrolls instead of overflowing at 360px', (tester) async {
      tester.view.physicalSize = const Size(360, 640);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      const doc = '| Package | Version Range | License | Primary Purpose / Role |\n'
          '| :--- | :--- | :--- | :--- |\n'
          '| fastapi | >=0.165.0,<0.166.0 | MIT | Web framework for the API |';
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(body: FormattedMarkdownView(data: doc, shrinkWrap: true)),
        ),
      );
      expect(find.byType(Table), findsOneWidget);
      expect(tester.takeException(), isNull);
    });
  });
}
