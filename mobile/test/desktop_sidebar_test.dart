import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile/config/public_demo.dart';
import 'package:mobile/main.dart';
import 'package:mobile/screens/about_research_screen.dart';
import 'package:mobile/theme/app_theme.dart';
import 'package:mobile/widgets/desktop_sidebar.dart';

MaterialPageRoute<void> _page(String name) => MaterialPageRoute<void>(
      settings: RouteSettings(name: name),
      builder: (_) => const SizedBox.shrink(),
    );

class _FakePopupRoute extends PopupRoute<void> {
  @override
  Color? get barrierColor => null;

  @override
  bool get barrierDismissible => true;

  @override
  String? get barrierLabel => null;

  @override
  Duration get transitionDuration => Duration.zero;

  @override
  Widget buildPage(
    BuildContext context,
    Animation<double> animation,
    Animation<double> secondaryAnimation,
  ) =>
      const SizedBox.shrink();
}

void _setViewport(WidgetTester tester, Size size) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

void main() {
  tearDown(() => PublicDemoConfig.debugOverride = null);

  group('AppRouteTracker', () {
    test('tracks current route, stack membership and dashboard aliases', () {
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      final dashboard = _page('/');
      final inspector = _page('/inspector');

      tracker.didPush(dashboard, null);
      expect(tracker.currentRouteName, '/');
      expect(tracker.containsRoute('/'), isTrue);
      // '/dashboard' is the same destination as '/'.
      expect(sidebarRouteMatches('/dashboard', '/'), isTrue);
      expect(sidebarRouteMatches('/inspector', '/'), isFalse);

      tracker.didPush(inspector, dashboard);
      expect(tracker.currentRouteName, '/inspector');
      expect(tracker.containsRoute('/'), isTrue);
      expect(tracker.containsRoute('/legal'), isFalse);

      tracker.didPop(inspector, dashboard);
      expect(tracker.currentRouteName, '/');
      expect(tracker.containsRoute('/inspector'), isFalse);
    });

    test('popup routes disable the sidebar without clearing selection', () {
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      final dashboard = _page('/');
      final dialog = _FakePopupRoute();

      tracker.didPush(dashboard, null);
      tracker.didPush(dialog, dashboard);
      expect(tracker.hasModalRoute, isTrue);
      expect(tracker.currentRouteName, '/');

      tracker.didPop(dialog, dashboard);
      expect(tracker.hasModalRoute, isFalse);
      expect(tracker.currentRouteName, '/');
    });

    test('replace and remove keep the stack accurate', () {
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      final dashboard = _page('/');
      final legal = _page('/legal');
      final comparison = _page('/comparison');

      tracker.didPush(dashboard, null);
      tracker.didPush(legal, dashboard);
      tracker.didReplace(newRoute: comparison, oldRoute: legal);
      expect(tracker.currentRouteName, '/comparison');
      expect(tracker.containsRoute('/legal'), isFalse);
      expect(tracker.containsRoute('/comparison'), isTrue);

      tracker.didRemove(comparison, dashboard);
      expect(tracker.currentRouteName, '/');
      expect(tracker.containsRoute('/comparison'), isFalse);
    });
  });

  group('DesktopSidebarShell', () {
    Future<void> pumpShell(
      WidgetTester tester, {
      required double width,
      required AppRouteTracker tracker,
      required ValueChanged<String> onSelected,
    }) async {
      _setViewport(tester, Size(width, 900));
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

    testWidgets('hidden below 1024px, shown at 1024px with all routes',
        (tester) async {
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      tracker.didPush(_page('/'), null);

      await pumpShell(tester,
          width: 1023, tracker: tracker, onSelected: (_) {});
      expect(find.byType(DesktopSidebar), findsNothing);
      expect(find.text('Safety Dashboard'), findsNothing);
      expect(find.text('page content'), findsOneWidget);

      await pumpShell(tester,
          width: 1024, tracker: tracker, onSelected: (_) {});
      expect(find.byType(DesktopSidebar), findsOneWidget);
      for (final label in [
        'Safety Dashboard',
        'Real Benchmark Results',
        'About the Research',
        'Live Safety Inspector',
        'Experiment Diff & Gates',
        'Adaptive Red-Team Mutator',
        'Governance & Ethics',
      ]) {
        expect(find.text(label), findsOneWidget, reason: label);
      }
      // Current destination is the selected tile.
      final dashboardTile = tester.widget<ListTile>(
        find.ancestor(
          of: find.text('Safety Dashboard'),
          matching: find.byType(ListTile),
        ),
      );
      expect(dashboardTile.selected, isTrue);
    });

    testWidgets('tapping a destination reports its route', (tester) async {
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      tracker.didPush(_page('/'), null);
      String? selected;

      await pumpShell(tester,
          width: 1280,
          tracker: tracker,
          onSelected: (route) => selected = route);
      await tester.tap(find.text('Live Safety Inspector'));
      await tester.pump();
      expect(selected, '/inspector');
    });

    testWidgets('tiles are disabled while a modal route is open',
        (tester) async {
      final tracker = AppRouteTracker();
      addTearDown(tracker.dispose);
      tracker.didPush(_page('/'), null);
      tracker.didPush(_FakePopupRoute(), null);

      await pumpShell(tester,
          width: 1280, tracker: tracker, onSelected: (_) {});
      final tile = tester.widget<ListTile>(
        find.ancestor(
          of: find.text('Governance & Ethics'),
          matching: find.byType(ListTile),
        ),
      );
      expect(tile.enabled, isFalse);
    });
  });

  group('ParallaxEvalApp sidebar integration', () {
    testWidgets('desktop: sidebar persists across navigation and pops back',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      _setViewport(tester, const Size(1280, 900));
      await tester.pumpWidget(const ParallaxEvalApp());
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));

      // Scope label finders to the sidebar: 'About the Research'
      // also appears as the pushed screen's AppBar title (and on
      // the dashboard itself), so unscoped text counts vary with
      // which route is in the tree.
      Finder sidebarText(String label) => find.descendant(
            of: find.byType(DesktopSidebar),
            matching: find.text(label),
          );

      expect(find.byType(DesktopSidebar), findsOneWidget);
      expect(sidebarText('Safety Dashboard'), findsOneWidget);
      expect(sidebarText('About the Research'), findsOneWidget);

      await tester.tap(sidebarText('About the Research'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      // Sidebar is still there beside the pushed screen.
      expect(find.byType(DesktopSidebar), findsOneWidget);
      expect(find.byType(AboutResearchScreen), findsOneWidget);
      expect(sidebarText('About the Research'), findsOneWidget);
      expect(sidebarText('Safety Dashboard'), findsOneWidget);

      // Selecting the dashboard pops back to the existing dashboard
      // route instead of stacking a second one.
      await tester.tap(sidebarText('Safety Dashboard'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(sidebarText('About the Research'), findsOneWidget);
      expect(find.byType(DesktopSidebar), findsOneWidget);
      final dashboardTile = tester.widget<ListTile>(
        find.ancestor(
          of: sidebarText('Safety Dashboard'),
          matching: find.byType(ListTile),
        ),
      );
      expect(dashboardTile.selected, isTrue);
    });

    testWidgets('mobile width: no sidebar, drawer navigation unchanged',
        (tester) async {
      PublicDemoConfig.debugOverride = false;
      _setViewport(tester, const Size(800, 900));
      await tester.pumpWidget(const ParallaxEvalApp());
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));

      expect(find.byType(DesktopSidebar), findsNothing);
      expect(find.text('Safety Dashboard'), findsNothing);
      // Dashboard drawer affordance is still the mobile navigation.
      expect(find.byIcon(Icons.menu), findsOneWidget);
    });
  });
}
