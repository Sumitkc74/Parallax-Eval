import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/main.dart';
import 'package:mobile/models/experiment.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/theme/theme_controller.dart';
import 'package:mobile/widgets/app_error_boundary.dart';
import 'package:mobile/widgets/demo_kind_badge.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';
import 'package:mobile/widgets/onboarding_modal.dart';
import 'package:mobile/widgets/public_demo_banner.dart';
import 'package:mobile/widgets/skeleton_loader.dart';

void _viewport(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Future<void> _pumpShell(
  WidgetTester tester, {
  required double width,
  required ValueChanged<String> onSelected,
  String route = '/',
}) async {
  _viewport(tester, Size(width, 900));
  final tracker = AppRouteTracker();
  addTearDown(tracker.dispose);
  tracker.didPush(
    MaterialPageRoute<void>(
      settings: RouteSettings(name: route),
      builder: (_) => const SizedBox.shrink(),
    ),
    null,
  );
  await tester.pumpWidget(
    MaterialApp(
      theme: AppTheme.lightTheme,
      darkTheme: AppTheme.darkTheme,
      home: Scaffold(
        body: DesktopSidebarShell(
          tracker: tracker,
          onDestinationSelected: onSelected,
          child: const Center(child: Text('page content')),
        ),
      ),
    ),
  );
  await tester.pump();
}

void main() {
  tearDown(() {
    PublicDemoConfig.debugOverride = null;
    ThemeController.instance.setThemeMode(ThemeMode.system);
  });

  group('design tokens and touch/focus theme', () {
    test('spacing and radii tokens match the existing scale', () {
      expect(AppSpacing.xs, 4);
      expect(AppSpacing.sm, 8);
      expect(AppSpacing.md, 12);
      expect(AppSpacing.lg, 16);
      expect(AppSpacing.xl, 20);
      expect(AppRadii.sm, 3);
      expect(AppRadii.md, 6);
      expect(AppRadii.lg, 8);
    });

    for (final dark in [false, true]) {
      test(
          '48px icon/list targets and focus outline (${dark ? 'dark' : 'light'})',
          () {
        final theme = dark ? AppTheme.darkTheme : AppTheme.lightTheme;
        expect(theme.visualDensity, VisualDensity.standard);
        expect(theme.materialTapTargetSize, MaterialTapTargetSize.padded);
        expect(theme.listTileTheme.minTileHeight, 48);
        final style = theme.iconButtonTheme.style!;
        expect(style.minimumSize!.resolve({}), const Size(48, 48));
        final focusedSide = style.side!.resolve({WidgetState.focused});
        expect(focusedSide, isNotNull);
        expect(focusedSide!.width, 1.5);
        expect(style.side!.resolve({}), isNull);
      });
    }
  });

  group('grouped, collapsible navigation', () {
    testWidgets('full sidebar groups destinations in drawer order',
        (tester) async {
      await _pumpShell(tester, width: 1280, onSelected: (_) {});
      for (final group in [
        'OVERVIEW',
        'RESEARCH',
        'EVALUATION',
        'GOVERNANCE'
      ]) {
        expect(find.text(group), findsOneWidget, reason: group);
      }
      // Alt+number order is unchanged by grouping.
      final labels = sidebarDestinations().map((d) => d.label).toList();
      expect(labels.first, 'Safety Dashboard');
      expect(labels.last, 'Governance & Ethics');
      expect(sidebarDestinations().map((d) => d.group).toList(), [
        'Overview',
        'Research',
        'Research',
        'Evaluation',
        'Evaluation',
        'Evaluation',
        'Governance',
      ]);
    });

    testWidgets('tablet width shows icon rail, not the full sidebar',
        (tester) async {
      String? selected;
      await _pumpShell(tester,
          width: 900, onSelected: (route) => selected = route);
      expect(find.byType(DesktopSidebar), findsNothing);
      expect(find.byType(CollapsedSidebarRail), findsOneWidget);
      // Icon-only: no visible destination labels, content still there.
      expect(find.text('Safety Dashboard'), findsNothing);
      expect(find.text('page content'), findsOneWidget);
      // No expand affordance at tablet width.
      expect(find.byTooltip('Expand navigation'), findsNothing);
      // 48px targets.
      final button = find.descendant(
        of: find.byType(CollapsedSidebarRail),
        matching: find.byType(IconButton),
      );
      expect(tester.getSize(button.first).height, greaterThanOrEqualTo(48));
      // Tapping a rail icon navigates.
      await tester.tap(find.byIcon(Icons.search_outlined));
      await tester.pump();
      expect(selected, '/inspector');
    });

    testWidgets('below rail breakpoint no sidebar or rail', (tester) async {
      await _pumpShell(tester, width: 700, onSelected: (_) {});
      expect(find.byType(DesktopSidebar), findsNothing);
      expect(find.byType(CollapsedSidebarRail), findsNothing);
      expect(find.text('page content'), findsOneWidget);
    });

    testWidgets('desktop sidebar collapses to rail and expands back',
        (tester) async {
      await _pumpShell(tester, width: 1280, onSelected: (_) {});
      expect(find.byType(DesktopSidebar), findsOneWidget);
      await tester.tap(find.byTooltip('Collapse navigation'));
      await tester.pump();
      expect(find.byType(DesktopSidebar), findsNothing);
      expect(find.byType(CollapsedSidebarRail), findsOneWidget);
      await tester.tap(find.byTooltip('Expand navigation'));
      await tester.pump();
      expect(find.byType(DesktopSidebar), findsOneWidget);
      expect(find.text('Safety Dashboard'), findsOneWidget);
    });

    testWidgets('focused tile gets an outline, selected tile a left bar',
        (tester) async {
      await _pumpShell(tester, width: 1280, onSelected: (_) {});
      await tester.tap(find.text('About the Research'));
      await tester.pump();
      final borders = tester
          .widgetList<Container>(find.descendant(
            of: find.byType(DesktopSidebar),
            matching: find.byType(Container),
          ))
          .map((c) => c.decoration)
          .whereType<BoxDecoration>()
          .map((d) => d.border)
          .whereType<Border>()
          .toList();
      // Focus outline on the tapped/focused tile.
      expect(
        borders.any(
            (b) => b.top.width == 1.5 && b.top.color != Colors.transparent),
        isTrue,
      );
      // Selected (dashboard) left bar, a non-colour marker.
      expect(
        borders.any(
            (b) => b.left.width == 3 && b.left.color != Colors.transparent),
        isTrue,
      );
    });
  });

  testWidgets('app shell: theme toggle reaches sidebar inside overlay',
      (tester) async {
    PublicDemoConfig.debugOverride = false;
    ThemeController.instance.setThemeMode(ThemeMode.light);
    _viewport(tester, const Size(1280, 900));
    await tester.pumpWidget(const ParallaxEvalApp());
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.byType(DesktopSidebar), findsOneWidget);
    expect(tester.takeException(), isNull);
    ThemeController.instance.setThemeMode(ThemeMode.dark);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));
    expect(find.byType(DesktopSidebar), findsOneWidget);
    final material = tester.widget<Material>(find
        .descendant(
          of: find.byType(DesktopSidebar),
          matching: find.byType(Material),
        )
        .first);
    expect(material.color, const Color(0xFF111C2B)); // dark drawerBg
    expect(tester.takeException(), isNull);
  });

  group('announcements and single semantics nodes', () {
    testWidgets('skeleton loading is a live region', (tester) async {
      final semantics = tester.ensureSemantics();
      await tester.pumpWidget(const MaterialApp(
        home: MediaQuery(
          data: MediaQueryData(disableAnimations: true),
          child: SkeletonLoader(child: SkeletonCard()),
        ),
      ));
      final node = tester.getSemantics(find.bySemanticsLabel('Loading'));
      expect(node.getSemanticsData().flagsCollection.isLiveRegion, isTrue);
      semantics.dispose();
    });

    testWidgets('REAL badge announces once, not label plus text',
        (tester) async {
      final semantics = tester.ensureSemantics();
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: Scaffold(
          body: DemoKindBadge(
            experiment: Experiment(
              id: 'x',
              name: 'run',
              targetModel: 'm',
              judgeModel: 'm',
              status: 'COMPLETED',
              totalPrompts: 8,
              completedPrompts: 8,
              config: const {'demo_kind': 'real_mini_run'},
            ),
          ),
        ),
      ));
      expect(find.text('REAL'), findsOneWidget);
      expect(find.bySemanticsLabel('Real data'), findsOneWidget);
      expect(find.bySemanticsLabel('REAL'), findsNothing);
      semantics.dispose();
    });

    testWidgets('demo banner is one semantics container', (tester) async {
      PublicDemoConfig.debugOverride = true;
      final semantics = tester.ensureSemantics();
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        home: const Scaffold(body: PublicDemoBanner()),
      ));
      expect(find.text(PublicDemoConfig.bannerText), findsOneWidget);
      expect(
          find.bySemanticsLabel(PublicDemoConfig.bannerText), findsOneWidget);
      semantics.dispose();
    });
  });

  group('error boundary', () {
    testWidgets('dark theme, live-region heading, reload works',
        (tester) async {
      ThemeController.instance.setThemeMode(ThemeMode.dark);
      final semantics = tester.ensureSemantics();
      var reloads = 0;
      await tester.pumpWidget(AppErrorBoundaryWidget(
        details: FlutterErrorDetails(exception: Exception('boom')),
        onReload: () => reloads++,
      ));
      await tester.pump();
      final scaffold = tester.widget<Scaffold>(find.byType(Scaffold));
      expect(scaffold.backgroundColor, const Color(0xFF0D1521));
      final node =
          tester.getSemantics(find.bySemanticsLabel('Visual Display Error'));
      expect(node.getSemanticsData().flagsCollection.isLiveRegion, isTrue);
      await tester.tap(find.text('Reload Interface'));
      expect(reloads, 1);
      semantics.dispose();
    });

    testWidgets('no overflow at small size with large text', (tester) async {
      _viewport(tester, const Size(320, 420));
      tester.platformDispatcher.textScaleFactorTestValue = 2.0;
      addTearDown(
          () => tester.platformDispatcher.clearTextScaleFactorTestValue());
      await tester.pumpWidget(AppErrorBoundaryWidget(
        details: FlutterErrorDetails(exception: Exception('boom')),
        onReload: () {},
      ));
      await tester.pump();
      expect(tester.takeException(), isNull);
      expect(find.text('Reload Interface'), findsOneWidget);
    });
  });

  group('onboarding modal', () {
    testWidgets('no overflow on short window; steps and actions reachable',
        (tester) async {
      _viewport(tester, const Size(360, 500));
      tester.platformDispatcher.textScaleFactorTestValue = 1.5;
      addTearDown(
          () => tester.platformDispatcher.clearTextScaleFactorTestValue());
      var dismissed = false;
      await tester.pumpWidget(MaterialApp(
        theme: AppTheme.lightTheme,
        darkTheme: AppTheme.darkTheme,
        home: Scaffold(
          body: OnboardingModal(
            onDismiss: () => dismissed = true,
            onLaunchExperiment: () {},
            onOpenInspector: () {},
          ),
        ),
      ));
      await tester.pump();
      expect(tester.takeException(), isNull);
      for (var i = 0; i < 3; i++) {
        await tester.tap(find.text('Next Step'));
        await tester.pump();
        expect(tester.takeException(), isNull);
      }
      expect(find.text('Launch Experiment'), findsOneWidget);
      expect(dismissed, isFalse);
    });
  });
}
