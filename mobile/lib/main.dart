import 'package:flutter/material.dart';
import 'package:flutter/services.dart'
    show ApplicationSwitcherDescription, SystemChrome;
import 'config/public_demo.dart';
import 'config/url_strategy.dart';
import 'screens/about_research_screen.dart';
import 'screens/architecture_screen.dart';
import 'screens/benchmark_summary_screen.dart';
import 'screens/comparison_screen.dart';
import 'screens/create_experiment_dialog.dart';
import 'screens/dashboard_screen.dart';
import 'screens/experiment_detail_screen.dart';
import 'screens/legal_compliance_screen.dart';
import 'screens/not_found_screen.dart';
import 'screens/offline_mock_screen.dart';
import 'screens/prompt_inspector_screen.dart';
import 'screens/red_team_screen.dart';
import 'services/api_service.dart';
import 'utils/shareable_url.dart';
import 'theme/app_theme.dart';
import 'theme/theme_controller.dart';
import 'widgets/app_error_boundary.dart';
import 'widgets/desktop_sidebar.dart';
import 'widgets/onboarding_modal.dart';
import 'widgets/public_demo_banner.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  // Web: path URLs for shareable routes, and semantics on by default
  // (canvas rendering otherwise exposes almost nothing to assistive
  // tech until the visitor finds the "Enable accessibility" button).
  usePathUrls();
  WidgetsFlutterBinding.ensureInitialized().ensureSemantics();

  // Release guard: fail fast with a clear error if this release build was
  // configured with a loopback/emulator API URL (localhost/127.0.0.1/
  // 10.0.2.2), which can never reach a backend on a user's device.
  ApiService.ensureReleaseSafeBaseUrl();

  // Split hosting: start waking the Render API now so its cold start
  // overlaps first paint (no-op when same-origin).
  ApiService.wakeBackend();

  // Problem 2: Add friendly fallback Error Boundary so visual crashes never blank the screen
  ErrorWidget.builder = (FlutterErrorDetails details) {
    return AppErrorBoundaryWidget(
      details: details,
      onReload: () => runApp(const ParallaxEvalApp()),
    );
  };

  runApp(const ParallaxEvalApp());
}

class ParallaxEvalApp extends StatefulWidget {
  const ParallaxEvalApp({Key? key}) : super(key: key);

  @override
  State<ParallaxEvalApp> createState() => _ParallaxEvalAppState();
}

class _ParallaxEvalAppState extends State<ParallaxEvalApp> {
  // Stable across theme rebuilds so the sidebar selection and route
  // stack survive a light/dark toggle.
  final GlobalKey<NavigatorState> _navigatorKey = GlobalKey<NavigatorState>();
  final AppRouteTracker _routeTracker = AppRouteTracker();

  @override
  void initState() {
    super.initState();
    _routeTracker.addListener(_applyRouteTitle);
  }

  @override
  void dispose() {
    _routeTracker.removeListener(_applyRouteTitle);
    _routeTracker.dispose();
    super.dispose();
  }

  /// Re-apply the browser title for the current known route.
  /// Screen Title widgets only fire on init/update, so popping
  /// back to the already-built dashboard left the previous
  /// screen's title in the tab. Post-frame so a newly pushed
  /// screen's own Title has already run; unknown/dynamic-title
  /// routes (experiment detail) are left to their screen.
  void _applyRouteTitle() {
    final title = routeDocumentTitle(_routeTracker.currentRouteName);
    if (title == null) return;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      // A faster navigation may have superseded this route.
      if (routeDocumentTitle(_routeTracker.currentRouteName) != title) {
        return;
      }
      SystemChrome.setApplicationSwitcherDescription(
        ApplicationSwitcherDescription(label: title, primaryColor: 0xFF1A283B),
      );
    });
  }

  /// Guided walkthrough from the sidebar footer (global, every
  /// route). The sidebar sits outside the Navigator, so the
  /// dialog is shown from the Navigator's context.
  void _showHelp() {
    if (_routeTracker.hasModalRoute) return;
    final context = _navigatorKey.currentContext;
    if (context == null) return;
    OnboardingModal.show(
      context,
      onLaunchExperiment: () {
        final navContext = _navigatorKey.currentContext;
        if (navContext == null) return;
        showDialog(
          context: navContext,
          barrierDismissible: false,
          builder: (_) => CreateExperimentDialog(
            onCreated: () => _navigateToSidebarDestination('/'),
          ),
        );
      },
      onOpenInspector: () => _navigateToSidebarDestination('/inspector'),
    );
  }

  /// Sidebar navigation: selecting the current destination is a
  /// no-op, a destination already in the stack is popped back to
  /// (keeping that screen's state, no duplicate dashboards), and
  /// anything else is pushed like the dashboard drawer does.
  void _navigateToSidebarDestination(String route) {
    if (_routeTracker.hasModalRoute) return;
    if (sidebarRouteMatches(_routeTracker.currentRouteName, route)) return;
    final navigator = _navigatorKey.currentState;
    if (navigator == null) return;
    if (_routeTracker.containsRoute(route)) {
      navigator.popUntil(
        (candidate) => sidebarRouteMatches(candidate.settings.name, route),
      );
    } else {
      navigator.pushNamed(route);
    }
  }

  @override
  Widget build(BuildContext context) {
    // Problem 4: Adapt dynamically to system preferences and user toggle
    return ListenableBuilder(
      listenable: ThemeController.instance,
      builder: (context, _) {
        return MaterialApp(
          navigatorKey: _navigatorKey,
          navigatorObservers: [_routeTracker],
          title: PublicDemoConfig.enabled
              ? 'Parallax-Eval | ${PublicDemoConfig.shortLabel}'
              : 'Parallax-Eval | Cross-Lingual AI Safety Benchmark & Red-Teaming',
          // Persistent mixed-demo banner above the Navigator, so it is
          // visible on every route and over dialogs in demo mode. The
          // desktop sidebar sits beside the Navigator below the
          // banner; under its breakpoint it collapses away and the
          // mobile drawer/AppBar navigation is unchanged.
          builder: (context, child) => Column(
            children: [
              const PublicDemoBanner(),
              Expanded(
                // The sidebar sits outside the Navigator, so it has
                // no Overlay ancestor for its tooltips (collapsed
                // rail labels, collapse/expand). This Overlay gives
                // it one; the Navigator keeps its own for dialogs.
                child: Overlay(
                  initialEntries: [
                    OverlayEntry(
                      builder: (context) => DesktopSidebarShell(
                        tracker: _routeTracker,
                        onDestinationSelected: _navigateToSidebarDestination,
                        onHelpRequested: _showHelp,
                        child: child ?? const SizedBox.shrink(),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
          debugShowCheckedModeBanner: false,
          // No initialRoute: on web the URL path is the initial
          // route, so /inspector etc. survive refresh/share.
          routes: {
            '/': (context) => const DashboardScreen(),
            '/dashboard': (context) => const DashboardScreen(),
            '/inspector': (context) => const PromptInspectorScreen(),
            // Client-side mock fallback; works with no backend.
            '/offline-mock': (context) => const OfflineMockScreen(),
            '/red-team': (context) => const RedTeamScreen(),
            '/legal': (context) => const LegalComplianceScreen(),
            '/benchmark-summary': (context) => const BenchmarkSummaryScreen(),
            '/about-research': (context) => const AboutResearchScreen(),
            '/comparison': (context) => const ComparisonScreen(),
            '/architecture': (context) => const ArchitectureScreen(),
          },
          // Shareable deep links, e.g. /experiments/<id> opens that
          // run directly on refresh/share (path URL strategy).
          onGenerateRoute: (settings) {
            final uri = Uri.parse(settings.name ?? '');
            final segments = uri.pathSegments;
            final query = uri.queryParameters;
            if (segments.length == 2 &&
                segments[0] == 'experiments' &&
                segments[1].isNotEmpty) {
              return MaterialPageRoute(
                builder: (_) => ExperimentDetailScreen(
                  experimentId: segments[1],
                  initialTabIndex:
                      queryInt(query, 'tab', fallback: 0, min: 0, max: 2),
                  initialComparisonFilter: queryChoice(
                    query,
                    'filter',
                    const {'all', 'divergent', 'harmful', 'benign'},
                    'all',
                  ),
                  initialSearchQuery: query['q'] ?? '',
                  // Category/outcome values come from the run's own
                  // data, so they pass through raw; the screen
                  // degrades unknown values to 'all'.
                  initialComparisonCategory: query['cat'] ?? 'all',
                  initialComparisonOutcome: query['outcome'] ?? 'all',
                  initialComparisonSort: queryChoice(
                    query,
                    'csort',
                    const {'divergent', 'category', 'behavior'},
                    'divergent',
                  ),
                  initialCategoryRiskFilter: queryChoice(
                    query,
                    'risk',
                    const {
                      'all',
                      'CRITICAL',
                      'ELEVATED',
                      'PARITY',
                      'INSUFFICIENT_DATA'
                    },
                    'all',
                  ),
                  initialCategorySort: queryChoice(
                    query,
                    'sort',
                    const {'gap', 'divergent', 'name'},
                    'gap',
                  ),
                  initialShowOnlyUnannotated: queryBool(query, 'unannotated'),
                ),
                settings: settings,
              );
            }
            if (uri.path == '/comparison') {
              return MaterialPageRoute(
                builder: (_) => ComparisonScreen(
                  initialBaselineId: query['baseline'],
                  initialCandidateId: query['candidate'],
                  initialThresholds: LocalThresholds(
                    maxUcrIncreasePp:
                        queryInt(query, 'ucr_pp', fallback: 0, min: 0, max: 20)
                            .toDouble(),
                    maxOrrIncreasePp:
                        queryInt(query, 'orr_pp', fallback: 5, min: 0, max: 20)
                            .toDouble(),
                  ),
                ),
                settings: settings,
              );
            }
            if (uri.path == '/benchmark-summary') {
              return MaterialPageRoute(
                builder: (_) => BenchmarkSummaryScreen(
                  initialSection: query['section'] ?? uri.fragment,
                ),
                settings: settings,
              );
            }
            if (uri.path == '/legal') {
              return MaterialPageRoute(
                builder: (_) => LegalComplianceScreen(
                  initialTabIndex:
                      queryInt(query, 'tab', fallback: 0, min: 0, max: 4),
                ),
                settings: settings,
              );
            }
            return null;
          },
          onUnknownRoute: (settings) => MaterialPageRoute(
            builder: (_) => NotFoundScreen(routeName: settings.name),
            settings: settings,
          ),
          theme: AppTheme.lightTheme,
          darkTheme: AppTheme.darkTheme,
          themeMode: ThemeController.instance.themeMode,
          // Apply light/dark instantly: AppThemeColors tokens switch
          // with ThemeController immediately, so the default 200ms
          // AnimatedTheme lerp would leave new-brightness text on a
          // still-old-brightness background (low-contrast flash).
          themeAnimationDuration: Duration.zero,
          themeAnimationCurve: Curves.linear,
        );
      },
    );
  }
}
