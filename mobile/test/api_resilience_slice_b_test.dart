import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/main.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/theme/theme_controller.dart';
import 'package:mobile/utils/api_resilience.dart';
import 'package:mobile/utils/error_handler.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';

void _setViewport(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

void main() {
  tearDown(() {
    PublicDemoConfig.debugOverride = null;
    ThemeController.instance.setThemeMode(ThemeMode.system);
  });

  group('GetRetryPolicy', () {
    test('escalating timeouts and capped backoff, bounded attempts', () {
      const policy = GetRetryPolicy();
      expect(policy.maxAttempts, 3);
      expect(policy.timeoutForAttempt(0), const Duration(seconds: 10));
      expect(policy.timeoutForAttempt(1), const Duration(seconds: 20));
      expect(policy.timeoutForAttempt(2), const Duration(seconds: 30));
      expect(policy.timeoutForAttempt(9), const Duration(seconds: 30));
      expect(policy.backoffForRetry(1), const Duration(milliseconds: 600));
      expect(policy.backoffForRetry(2), const Duration(milliseconds: 1200));
      expect(policy.backoffForRetry(5), const Duration(seconds: 2));
    });

    test('only transient statuses are retryable', () {
      for (final code in [500, 502, 503, 504]) {
        expect(isRetryableStatus(code), isTrue, reason: '$code');
      }
      for (final code in [200, 400, 401, 404, 429, 501]) {
        expect(isRetryableStatus(code), isFalse, reason: '$code');
      }
    });
  });

  group('withGetRetry', () {
    test('retries 503s with backoff, then returns success', () async {
      final timeouts = <Duration>[];
      final sleeps = <Duration>[];
      final retries = <int>[];
      var calls = 0;
      final result = await withGetRetry<int>(
        (timeout) async {
          timeouts.add(timeout);
          calls++;
          return calls < 3 ? 503 : 200;
        },
        isRetryableResult: isRetryableStatus,
        onRetry: retries.add,
        sleep: (d) async => sleeps.add(d),
      );
      expect(result, 200);
      expect(calls, 3);
      expect(timeouts, [
        const Duration(seconds: 10),
        const Duration(seconds: 20),
        const Duration(seconds: 30),
      ]);
      expect(sleeps, [
        const Duration(milliseconds: 600),
        const Duration(milliseconds: 1200),
      ]);
      expect(retries, [2, 3]);
    });

    test('gives up after max attempts and returns final 503', () async {
      var calls = 0;
      final result = await withGetRetry<int>(
        (_) async {
          calls++;
          return 503;
        },
        isRetryableResult: isRetryableStatus,
        sleep: (_) async {},
      );
      expect(result, 503);
      expect(calls, 3);
    });

    test('retries timeouts; 404 and non-transport errors do not retry',
        () async {
      var calls = 0;
      final ok = await withGetRetry<int>(
        (_) async {
          calls++;
          if (calls == 1) throw TimeoutException('slow');
          return 200;
        },
        isRetryableResult: isRetryableStatus,
        sleep: (_) async {},
      );
      expect(ok, 200);
      expect(calls, 2);

      calls = 0;
      final notFound = await withGetRetry<int>(
        (_) async {
          calls++;
          return 404;
        },
        isRetryableResult: isRetryableStatus,
        sleep: (_) async {},
      );
      expect(notFound, 404);
      expect(calls, 1);

      calls = 0;
      await expectLater(
        withGetRetry<int>(
          (_) async {
            calls++;
            throw const FormatException('bad json');
          },
          isRetryableResult: isRetryableStatus,
          sleep: (_) async {},
        ),
        throwsFormatException,
      );
      expect(calls, 1);
    });
  });

  group('failure classification', () {
    test('timeout after retries is waking; refused/5xx is unavailable', () {
      final waking =
          classifyFailure(error: TimeoutException('t'), attemptsMade: 3);
      expect(waking.kind, ApiFailureKind.waking);
      expect(waking.message, contains('still waking up'));
      expect(waking.message, contains('after retrying'));

      final refused = classifyFailure(
          error: Exception('SocketException: Connection refused'),
          attemptsMade: 3);
      expect(refused.kind, ApiFailureKind.unavailable);
      expect(refused.message, contains('unavailable'));

      final gateway = classifyFailure(statusCode: 503, attemptsMade: 3);
      expect(gateway.kind, ApiFailureKind.unavailable);
      expect(gateway.message, contains('HTTP 503 after retrying'));

      // Error handler surfaces the classified message as-is.
      expect(AppErrorHandler.toHumanReadable(waking), waking.message);
      expect(
          AppErrorHandler.toHumanReadable(
              Exception('SocketException: Connection refused')),
          contains('unavailable'));
    });
  });

  group('StaleCache', () {
    test('serves cached value stale-labelled on transient failure', () async {
      final cache = StaleCache<List<int>>();
      final fresh = await cache.fetchWithStaleFallback(() async => [1, 2]);
      expect(fresh, [1, 2]);
      final fetchedAt = cache.entry!.fetchedAt;

      DateTime? staleAt;
      final stale = await cache.fetchWithStaleFallback(
        () async => throw classifyFailure(statusCode: 503, attemptsMade: 3),
        onStale: (at) => staleAt = at,
      );
      expect(stale, [1, 2]);
      expect(staleAt, fetchedAt);
    });

    test('no stale fallback for 4xx/other, and none without a cache', () async {
      final cache = StaleCache<int>()..store(7);
      await expectLater(
        cache.fetchWithStaleFallback(
            () async => throw Exception('Fetching failed (HTTP 401)')),
        throwsException,
      );
      final empty = StaleCache<int>();
      await expectLater(
        empty.fetchWithStaleFallback(() async =>
            throw classifyFailure(statusCode: 503, attemptsMade: 3)),
        throwsA(isA<ApiFailure>()),
      );
    });
  });

  group('routeDocumentTitle', () {
    test('known routes, dashboard alias, dynamic routes left alone', () {
      PublicDemoConfig.debugOverride = false;
      expect(routeDocumentTitle('/'),
          'Parallax-Eval | Cross-Lingual AI Safety Benchmark & Red-Teaming');
      expect(routeDocumentTitle('/dashboard'), routeDocumentTitle('/'));
      expect(routeDocumentTitle('/about-research?x=1'),
          'Parallax-Eval | Methodology & About the Research');
      expect(routeDocumentTitle('/red-team'),
          'Parallax-Eval | Red-Team Testing');
      expect(routeDocumentTitle('/experiments/abc'), isNull);
      expect(routeDocumentTitle('/nope'), isNull);
      expect(routeDocumentTitle(null), isNull);
    });
  });

  group('sidebarShortcutIndex guards', () {
    KeyDownEvent digit5() => const KeyDownEvent(
          physicalKey: PhysicalKeyboardKey.digit5,
          logicalKey: LogicalKeyboardKey.digit5,
          timeStamp: Duration.zero,
        );

    test('fires only Alt+number key-down outside modal/text field', () {
      expect(
          sidebarShortcutIndex(digit5(),
              altPressed: true, modalOpen: false, textEditing: false),
          4);
      expect(
          sidebarShortcutIndex(digit5(),
              altPressed: false, modalOpen: false, textEditing: false),
          isNull);
      expect(
          sidebarShortcutIndex(digit5(),
              altPressed: true, modalOpen: true, textEditing: false),
          isNull);
      expect(
          sidebarShortcutIndex(digit5(),
              altPressed: true, modalOpen: false, textEditing: true),
          isNull);
    });
  });

  testWidgets(
      'sidebar label wraps (not truncated) with tooltip; '
      'footer has theme + help', (tester) async {
    _setViewport(tester, const Size(1280, 900));
    ThemeController.instance.setThemeMode(ThemeMode.light);
    var helpTaps = 0;
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      darkTheme: AppTheme.darkTheme,
      home: Scaffold(
        body: SizedBox(
          width: DesktopSidebarShell.sidebarWidth,
          child: DesktopSidebar(
            currentRouteName: '/red-team',
            onDestinationSelected: (_) {},
            onHelpRequested: () => helpTaps++,
          ),
        ),
      ),
    ));
    await tester.pump();

    final label = tester.widget<Text>(find.text('Red-Team Testing'));
    expect(label.maxLines, 2);
    expect(label.overflow, isNot(TextOverflow.ellipsis));
    expect(
      // Inside ExcludeSemantics, hence skipOffstage: false.
      find.byWidgetPredicate(
          (w) =>
              w is Tooltip && w.message == 'Red-Team Testing — Adaptive adversarial prompt testing (Alt+6)',
          skipOffstage: false),
      findsOneWidget,
    );

    // Footer controls are present and work.
    expect(find.byTooltip('Switch to Dark Mode'), findsOneWidget);
    await tester.tap(find.byTooltip('Switch to Dark Mode'));
    await tester.pump();
    expect(ThemeController.instance.themeMode, ThemeMode.dark);
    await tester.tap(find.byTooltip('Guided Walkthrough / Help'));
    await tester.pump();
    expect(helpTaps, 1);
  });

  testWidgets('Alt+number works from page content, not while typing',
      (tester) async {
    _setViewport(tester, const Size(1280, 900));
    final tracker = AppRouteTracker();
    addTearDown(tracker.dispose);
    final selected = <String>[];
    await tester.pumpWidget(MaterialApp(
      theme: AppTheme.lightTheme,
      home: Scaffold(
        body: DesktopSidebarShell(
          tracker: tracker,
          onDestinationSelected: selected.add,
          child: const Padding(
            padding: EdgeInsets.all(16),
            child: TextField(decoration: InputDecoration(labelText: 'q')),
          ),
        ),
      ),
    ));
    await tester.pump();

    // No sidebar focus: shortcut still fires, exactly once.
    await tester.sendKeyDownEvent(LogicalKeyboardKey.altLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.digit2);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.altLeft);
    await tester.pump();
    expect(selected, ['/benchmark-summary']);

    // Typing in a text field: shortcut must not fire.
    await tester.tap(find.byType(TextField));
    await tester.pump();
    await tester.sendKeyDownEvent(LogicalKeyboardKey.altLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.digit3);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.altLeft);
    await tester.pump();
    expect(selected, ['/benchmark-summary']);
  });

  testWidgets('browser title returns to dashboard after pop-back',
      (tester) async {
    PublicDemoConfig.debugOverride = false;
    _setViewport(tester, const Size(1280, 900));
    final labels = <String>[];
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'SystemChrome.setApplicationSwitcherDescription') {
        final args = call.arguments as Map;
        labels.add(args['label'] as String);
      }
      return null;
    });
    addTearDown(() => TestDefaultBinaryMessengerBinding
        .instance.defaultBinaryMessenger
        .setMockMethodCallHandler(SystemChannels.platform, null));

    await tester.pumpWidget(const ParallaxEvalApp());
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    Finder sidebarText(String label) => find.descendant(
          of: find.byType(DesktopSidebar),
          matching: find.text(label),
        );
    await tester.tap(sidebarText('Methodology & About'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(labels.last, 'Parallax-Eval | Methodology & About the Research');

    await tester.tap(sidebarText('Overview'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 400));
    expect(
        labels.last,
        'Parallax-Eval | Cross-Lingual AI Safety Benchmark '
        '& Red-Teaming');
  });
}
