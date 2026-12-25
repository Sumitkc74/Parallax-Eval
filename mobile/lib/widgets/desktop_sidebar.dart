import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart' show SchedulerPhase;
import 'package:flutter/services.dart' show LogicalKeyboardKey;

import '../config/app_version.dart';
import '../config/public_demo.dart';
import '../theme/app_theme.dart';

/// One persistent-sidebar destination: an existing named route with the
/// same label and icon the dashboard drawer already uses for it.
class SidebarDestination {
  final String route;
  final String label;
  final IconData icon;

  const SidebarDestination({
    required this.route,
    required this.label,
    required this.icon,
  });
}

/// The dashboard is reachable as both '/' (initial route) and
/// '/dashboard'; both names select the same sidebar destination.
bool sidebarRouteMatches(String? currentRouteName, String destinationRoute) {
  // Shareable URLs carry query state (?tab=, ?baseline=...);
  // selection is by path only.
  final path = currentRouteName?.split('?').first;
  if (destinationRoute == '/') {
    return path == '/' || path == '/dashboard';
  }
  return path == destinationRoute;
}

/// Screen-reader label for one sidebar destination, including
/// whether it is the current page and its Alt+number shortcut
/// (1-based [index], matching the on-screen order).
String sidebarSemanticsLabel(String label,
    {required bool selected, required int index}) {
  final current = selected ? ', current page' : '';
  return '$label$current, shortcut Alt+${index + 1}';
}

/// Alt+1..Alt+9 keys for sidebar shortcuts, in destination order.
const List<LogicalKeyboardKey> sidebarShortcutKeys = [
  LogicalKeyboardKey.digit1,
  LogicalKeyboardKey.digit2,
  LogicalKeyboardKey.digit3,
  LogicalKeyboardKey.digit4,
  LogicalKeyboardKey.digit5,
  LogicalKeyboardKey.digit6,
  LogicalKeyboardKey.digit7,
  LogicalKeyboardKey.digit8,
  LogicalKeyboardKey.digit9,
];

/// Tracks the Navigator's page-route stack so the desktop sidebar can
/// show the current destination, pop back to a destination that is
/// already in the stack instead of pushing a duplicate, and stay
/// inert while a modal route (dialog/sheet) is open above the pages.
///
/// Popup routes are counted but never become the current destination,
/// so opening a dialog does not clear the sidebar selection.
class AppRouteTracker extends NavigatorObserver with ChangeNotifier {
  final List<Route<dynamic>> _pageStack = <Route<dynamic>>[];
  String? _currentRouteName;
  int _modalDepth = 0;
  bool _notifyScheduled = false;
  bool _disposed = false;

  String? get currentRouteName => _currentRouteName;

  bool get hasModalRoute => _modalDepth > 0;

  /// Whether [destinationRoute] is already somewhere in the page
  /// stack (dashboard aliases included), so selecting it can pop
  /// back to that existing screen and keep its state.
  bool containsRoute(String destinationRoute) => _pageStack.any(
        (route) => sidebarRouteMatches(route.settings.name, destinationRoute),
      );

  void _setCurrent(Route<dynamic>? route) {
    _currentRouteName = route?.settings.name;
  }

  void _notify() {
    if (_disposed) return;
    // Observer callbacks for the initial route fire while the
    // Navigator is building; notifying listeners then would call
    // setState during build. Defer to after the frame in that phase,
    // notify immediately otherwise (tap/back handlers, and unit
    // tests driving the tracker without a binding).
    WidgetsBinding? binding;
    try {
      binding = WidgetsBinding.instance;
    } catch (_) {
      binding = null;
    }
    if (binding == null ||
        binding.schedulerPhase != SchedulerPhase.persistentCallbacks) {
      notifyListeners();
      return;
    }
    if (_notifyScheduled) return;
    _notifyScheduled = true;
    binding.addPostFrameCallback((_) {
      _notifyScheduled = false;
      if (!_disposed) notifyListeners();
    });
    binding.scheduleFrame();
  }

  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    if (route is PopupRoute<dynamic>) {
      _modalDepth++;
    } else {
      _pageStack.add(route);
      _setCurrent(route);
    }
    _notify();
  }

  @override
  void didPop(Route<dynamic> route, Route<dynamic>? previousRoute) {
    if (route is PopupRoute<dynamic>) {
      if (_modalDepth > 0) _modalDepth--;
    } else {
      _pageStack.removeWhere((entry) => identical(entry, route));
      _setCurrent(previousRoute);
    }
    _notify();
  }

  @override
  void didRemove(Route<dynamic> route, Route<dynamic>? previousRoute) {
    if (route is PopupRoute<dynamic>) {
      if (_modalDepth > 0) _modalDepth--;
    } else {
      final wasCurrent =
          _pageStack.isNotEmpty && identical(_pageStack.last, route);
      _pageStack.removeWhere((entry) => identical(entry, route));
      if (wasCurrent) _setCurrent(previousRoute);
    }
    _notify();
  }

  @override
  void didReplace({
    Route<dynamic>? newRoute,
    Route<dynamic>? oldRoute,
  }) {
    final wasModal = oldRoute is PopupRoute<dynamic>;
    final isModal = newRoute is PopupRoute<dynamic>;
    if (wasModal && !isModal && _modalDepth > 0) _modalDepth--;
    if (!wasModal && isModal) _modalDepth++;
    if (oldRoute != null && !wasModal) {
      final index =
          _pageStack.indexWhere((entry) => identical(entry, oldRoute));
      if (index >= 0 && newRoute != null && !isModal) {
        _pageStack[index] = newRoute;
      } else if (index >= 0) {
        _pageStack.removeAt(index);
      }
    } else if (newRoute != null && !isModal) {
      _pageStack.add(newRoute);
    }
    if (!isModal) _setCurrent(newRoute);
    _notify();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}

/// Persistent desktop navigation, shown beside the Navigator at
/// [DesktopSidebarShell.breakpoint] and wider. Below that width the
/// shell collapses to zero width and the existing mobile navigation
/// (dashboard drawer, per-screen AppBars) is untouched.
class DesktopSidebarShell extends StatelessWidget {
  /// Minimum width for the persistent sidebar. The content area keeps
  /// at least breakpoint - sidebarWidth = 768px, the width the
  /// dashboard already treats as its desktop layout.
  static const double breakpoint = 1024;
  static const double sidebarWidth = 256;

  final AppRouteTracker tracker;
  final ValueChanged<String> onDestinationSelected;
  final Widget child;

  const DesktopSidebarShell({
    Key? key,
    required this.tracker,
    required this.onDestinationSelected,
    required this.child,
  }) : super(key: key);

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final showSidebar =
            constraints.hasBoundedWidth && constraints.maxWidth >= breakpoint;
        // The Row structure never changes across the breakpoint: the
        // sidebar slot only changes width. Inserting/removing a
        // sibling would remount the Navigator subtree and lose the
        // route stack and screen state on resize.
        return Row(
          children: [
            SizedBox(
              width: showSidebar ? sidebarWidth : 0,
              child: showSidebar
                  ? ListenableBuilder(
                      listenable: tracker,
                      builder: (context, _) => DesktopSidebar(
                        currentRouteName: tracker.currentRouteName,
                        enabled: !tracker.hasModalRoute,
                        onDestinationSelected: onDestinationSelected,
                      ),
                    )
                  : null,
            ),
            Expanded(child: child),
          ],
        );
      },
    );
  }
}

/// Sidebar content. Header, colours, type sizes, icons, labels and
/// selected-tile styling mirror the dashboard drawer exactly, so the
/// desktop and mobile navigation read as the same menu.
class DesktopSidebar extends StatefulWidget {
  final String? currentRouteName;

  /// False while a modal route is open: the sidebar sits outside the
  /// Navigator, so without this it would stay tappable beside a
  /// dialog and push routes underneath it.
  final bool enabled;
  final ValueChanged<String> onDestinationSelected;

  const DesktopSidebar({
    Key? key,
    required this.currentRouteName,
    required this.onDestinationSelected,
    this.enabled = true,
  }) : super(key: key);

  @override
  State<DesktopSidebar> createState() => _DesktopSidebarState();
}

class _DesktopSidebarState extends State<DesktopSidebar> {
  // One focus node per destination tile. CallbackShortcuts only
  // fires while a descendant has focus, and tapping a ListTile does
  // not request focus by itself, so without these the Alt+number
  // shortcuts would stay dead after a mouse click until the user
  // tabbed into the sidebar.
  final List<FocusNode> _tileFocusNodes = <FocusNode>[];

  FocusNode _focusNodeFor(int index) {
    while (_tileFocusNodes.length <= index) {
      _tileFocusNodes.add(FocusNode());
    }
    return _tileFocusNodes[index];
  }

  @override
  void dispose() {
    for (final node in _tileFocusNodes) {
      node.dispose();
    }
    super.dispose();
  }

  String? get currentRouteName => widget.currentRouteName;
  bool get enabled => widget.enabled;
  ValueChanged<String> get onDestinationSelected =>
      widget.onDestinationSelected;

  // Same order as the dashboard drawer.
  List<SidebarDestination> get _destinations => [
        const SidebarDestination(
          route: '/',
          label: 'Safety Dashboard',
          icon: Icons.dashboard_outlined,
        ),
        const SidebarDestination(
          route: '/benchmark-summary',
          label: 'Real Benchmark Results',
          icon: Icons.analytics_outlined,
        ),
        const SidebarDestination(
          route: '/about-research',
          label: 'About the Research',
          icon: Icons.menu_book_outlined,
        ),
        SidebarDestination(
          route: '/inspector',
          label: PublicDemoConfig.enabled
              ? 'Mock Safety Inspector'
              : 'Live Safety Inspector',
          icon: Icons.search_outlined,
        ),
        const SidebarDestination(
          route: '/comparison',
          label: 'Experiment Diff & Gates',
          icon: Icons.compare_arrows_outlined,
        ),
        const SidebarDestination(
          route: '/red-team',
          label: 'Adaptive Red-Team Mutator',
          icon: Icons.psychology_outlined,
        ),
        const SidebarDestination(
          route: '/legal',
          label: 'Governance & Ethics',
          icon: Icons.gavel_outlined,
        ),
      ];

  @override
  Widget build(BuildContext context) {
    final isDark = AppThemeColors.isDark(context);
    final drawerBg = AppThemeColors.drawerBg(context);
    final headerBg = isDark ? const Color(0xFF0D1521) : const Color(0xFF1A283B);
    final iconColor = AppThemeColors.textMuted(context);
    final selectedBg = AppThemeColors.selectedTileBg(context);
    final dividerColor = AppThemeColors.border(context);

    // Keyboard: Alt+1..Alt+7 jump to a destination while focus is
    // anywhere in the sidebar (tiles are focusable and Enter/Space
    // activates the focused tile, as ListTile/InkWell provide).
    final shortcuts = <ShortcutActivator, VoidCallback>{};
    for (var i = 0; i < _destinations.length && i < sidebarShortcutKeys.length; i++) {
      final destination = _destinations[i];
      shortcuts[SingleActivator(sidebarShortcutKeys[i], alt: true)] = () {
        if (enabled) onDestinationSelected(destination.route);
      };
    }

    return CallbackShortcuts(
      bindings: shortcuts,
      child: Material(
      color: drawerBg,
      child: Container(
        decoration: BoxDecoration(
          border: Border(right: BorderSide(color: dividerColor)),
        ),
        child: SafeArea(
          right: false,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Container(
                padding: const EdgeInsets.all(20),
                decoration: BoxDecoration(
                  color: headerBg,
                  border: Border(bottom: BorderSide(color: dividerColor)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Parallax-Eval',
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontFamily: 'Georgia',
                        fontSize: 20,
                        fontWeight: FontWeight.bold,
                        color: Colors.white,
                      ),
                    ),
                    const SizedBox(height: 6),
                    Text(
                      PublicDemoConfig.enabled
                          ? PublicDemoConfig.shortLabel
                          : 'Cross-Lingual AI Safety Benchmark',
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                        fontSize: 12,
                        color: Color(0xFFCFD6DF),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 8),
              Expanded(
                child: ListView(
                  padding: EdgeInsets.zero,
                  children: [
                    for (var i = 0; i < _destinations.length; i++)
                      _buildDestinationTile(
                        _destinations[i],
                        index: i,
                        iconColor: iconColor,
                        selectedBg: selectedBg,
                      ),
                  ],
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                child: Text(
                  'Parallax-Eval app ${AppVersion.labelWithReleaseDate}',
                  style: TextStyle(
                    fontSize: 11,
                    color: AppThemeColors.textMuted(context),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
      ),
    );
  }

  Widget _buildDestinationTile(
    SidebarDestination destination, {
    required int index,
    required Color iconColor,
    required Color selectedBg,
  }) {
    final selected = sidebarRouteMatches(currentRouteName, destination.route);
    final focusNode = _focusNodeFor(index);
    void activate() {
      // Focus the tile as part of activation so the Alt+number
      // shortcuts (which need focus inside the sidebar) work after
      // a click, not only after tabbing in.
      focusNode.requestFocus();
      onDestinationSelected(destination.route);
    }

    // One clear semantics node per destination (button, selected
    // state, current-page and shortcut in the label); the tile's
    // own semantics are excluded so it is not announced twice.
    // Keyboard focus stays on the tile itself, with the existing
    // selected-tile colour as the visible focus highlight.
    return Semantics(
      button: true,
      selected: selected,
      enabled: enabled,
      label: sidebarSemanticsLabel(destination.label,
          selected: selected, index: index),
      onTap: enabled ? activate : null,
      child: ExcludeSemantics(
        child: ListTile(
          focusNode: focusNode,
          leading: Icon(destination.icon, color: iconColor),
          title: Text(
            destination.label,
            style: TextStyle(
              fontSize: 13,
              fontWeight: selected ? FontWeight.bold : FontWeight.normal,
            ),
          ),
          selected: selected,
          selectedTileColor: selectedBg,
          focusColor: selectedBg,
          enabled: enabled,
          onTap: activate,
        ),
      ),
    );
  }
}
