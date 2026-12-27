import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart' show SchedulerPhase;
import 'package:flutter/services.dart' show LogicalKeyboardKey;

import '../config/app_version.dart';
import '../config/public_demo.dart';
import '../theme/app_theme.dart';
import 'parallax_logo.dart';

/// One persistent-sidebar destination: an existing named route with the
/// same label and icon the dashboard drawer already uses for it.
class SidebarDestination {
  final String route;
  final String label;
  final IconData icon;

  /// Navigation group heading (Overview / Research / Evaluation /
  /// Governance) shown above the first destination of each group.
  final String group;

  const SidebarDestination({
    required this.route,
    required this.label,
    required this.icon,
    required this.group,
  });
}

/// Sidebar destinations in dashboard-drawer order (Alt+1..Alt+7
/// follow this order), grouped for scanning. Shared by the full
/// sidebar and the collapsed icon rail.
List<SidebarDestination> sidebarDestinations() => [
      const SidebarDestination(
        route: '/',
        label: 'Safety Dashboard',
        icon: Icons.dashboard_outlined,
        group: 'Overview',
      ),
      const SidebarDestination(
        route: '/benchmark-summary',
        label: 'Real Benchmark Results',
        icon: Icons.analytics_outlined,
        group: 'Research',
      ),
      const SidebarDestination(
        route: '/about-research',
        label: 'About the Research',
        icon: Icons.menu_book_outlined,
        group: 'Research',
      ),
      SidebarDestination(
        route: '/inspector',
        label: PublicDemoConfig.enabled
            ? 'Mock Safety Inspector'
            : 'Live Safety Inspector',
        icon: Icons.search_outlined,
        group: 'Evaluation',
      ),
      const SidebarDestination(
        route: '/comparison',
        label: 'Experiment Diff & Gates',
        icon: Icons.compare_arrows_outlined,
        group: 'Evaluation',
      ),
      const SidebarDestination(
        route: '/red-team',
        label: 'Adaptive Red-Team Mutator',
        icon: Icons.psychology_outlined,
        group: 'Evaluation',
      ),
      const SidebarDestination(
        route: '/legal',
        label: 'Governance & Ethics',
        icon: Icons.gavel_outlined,
        group: 'Governance',
      ),
    ];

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
class DesktopSidebarShell extends StatefulWidget {
  /// Minimum width for the full persistent sidebar. The content
  /// area keeps at least breakpoint - sidebarWidth = 768px, the
  /// width the dashboard already treats as its desktop layout.
  static const double breakpoint = 1024;

  /// Minimum width for the collapsed icon rail. Between this and
  /// [breakpoint] navigation stays visible as icons with tooltips
  /// instead of disappearing; below it the existing mobile
  /// navigation (dashboard drawer, per-screen AppBars) is used.
  static const double railBreakpoint = 768;
  static const double sidebarWidth = 256;
  static const double railWidth = 72;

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
  State<DesktopSidebarShell> createState() => _DesktopSidebarShellState();
}

class _DesktopSidebarShellState extends State<DesktopSidebarShell> {
  // Manual collapse at desktop widths; narrower widths always use
  // the rail, so this only matters at/above the breakpoint.
  bool _collapsed = false;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.hasBoundedWidth ? constraints.maxWidth : 0.0;
        final full = width >= DesktopSidebarShell.breakpoint && !_collapsed;
        final rail = !full && width >= DesktopSidebarShell.railBreakpoint;
        // The Row structure never changes across breakpoints: the
        // sidebar slot only changes width/content. Inserting or
        // removing a sibling would remount the Navigator subtree
        // and lose the route stack and screen state on resize.
        return Row(
          children: [
            SizedBox(
              width: full
                  ? DesktopSidebarShell.sidebarWidth
                  : rail
                      ? DesktopSidebarShell.railWidth
                      : 0,
              child: (full || rail)
                  ? ListenableBuilder(
                      listenable: widget.tracker,
                      builder: (context, _) => full
                          ? DesktopSidebar(
                              currentRouteName: widget.tracker.currentRouteName,
                              enabled: !widget.tracker.hasModalRoute,
                              onDestinationSelected:
                                  widget.onDestinationSelected,
                              onCollapse: () =>
                                  setState(() => _collapsed = true),
                            )
                          : CollapsedSidebarRail(
                              currentRouteName: widget.tracker.currentRouteName,
                              enabled: !widget.tracker.hasModalRoute,
                              onDestinationSelected:
                                  widget.onDestinationSelected,
                              // Expanding only fits at desktop width.
                              onExpand: width >= DesktopSidebarShell.breakpoint
                                  ? () => setState(() => _collapsed = false)
                                  : null,
                            ),
                    )
                  : null,
            ),
            Expanded(child: widget.child),
          ],
        );
      },
    );
  }
}

/// Collapsed navigation rail: icon-only destinations with tooltip
/// and screen-reader labels, 48px targets, the same Alt+number
/// shortcuts, and a non-colour selected marker (left bar + filled
/// background). Shown at tablet widths and when the desktop
/// sidebar is manually collapsed.
class CollapsedSidebarRail extends StatefulWidget {
  final String? currentRouteName;
  final bool enabled;
  final ValueChanged<String> onDestinationSelected;

  /// Null at tablet widths, where expanding would squeeze content.
  final VoidCallback? onExpand;

  const CollapsedSidebarRail({
    Key? key,
    required this.currentRouteName,
    required this.onDestinationSelected,
    this.enabled = true,
    this.onExpand,
  }) : super(key: key);

  @override
  State<CollapsedSidebarRail> createState() => _CollapsedSidebarRailState();
}

class _CollapsedSidebarRailState extends State<CollapsedSidebarRail> {
  final List<FocusNode> _focusNodes = <FocusNode>[];
  int? _focusedIndex;

  FocusNode _focusNodeFor(int index) {
    while (_focusNodes.length <= index) {
      final node = FocusNode();
      final i = _focusNodes.length;
      node.addListener(() {
        if (mounted) {
          setState(() => _focusedIndex = node.hasFocus ? i : null);
        }
      });
      _focusNodes.add(node);
    }
    return _focusNodes[index];
  }

  @override
  void dispose() {
    for (final node in _focusNodes) {
      node.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final destinations = sidebarDestinations();
    final shortcuts = <ShortcutActivator, VoidCallback>{};
    for (var i = 0;
        i < destinations.length && i < sidebarShortcutKeys.length;
        i++) {
      final destination = destinations[i];
      shortcuts[SingleActivator(sidebarShortcutKeys[i], alt: true)] = () {
        if (widget.enabled) widget.onDestinationSelected(destination.route);
      };
    }
    return CallbackShortcuts(
      bindings: shortcuts,
      child: Material(
        color: AppThemeColors.drawerBg(context),
        child: Container(
          decoration: BoxDecoration(
            border: Border(
                right: BorderSide(color: AppThemeColors.border(context))),
          ),
          child: SafeArea(
            right: false,
            child: Column(
              children: [
                const SizedBox(height: AppSpacing.md),
                const ParallaxLogo(size: 28),
                if (widget.onExpand != null) ...[
                  const SizedBox(height: AppSpacing.sm),
                  IconButton(
                    icon: const Icon(Icons.keyboard_double_arrow_right),
                    tooltip: 'Expand navigation',
                    onPressed: widget.enabled ? widget.onExpand : null,
                  ),
                ],
                const SizedBox(height: AppSpacing.sm),
                Expanded(
                  child: ListView(
                    padding: EdgeInsets.zero,
                    children: [
                      for (var i = 0; i < destinations.length; i++)
                        _buildRailButton(destinations[i], index: i),
                    ],
                  ),
                ),
                Tooltip(
                  message:
                      'Parallax-Eval app ${AppVersion.labelWithReleaseDate}',
                  child: Semantics(
                    label:
                        'Parallax-Eval app ${AppVersion.labelWithReleaseDate}',
                    child: Padding(
                      padding: const EdgeInsets.all(AppSpacing.md),
                      child: Icon(
                        Icons.info_outline,
                        size: 18,
                        color: AppThemeColors.textMuted(context),
                      ),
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

  Widget _buildRailButton(SidebarDestination destination,
      {required int index}) {
    final selected =
        sidebarRouteMatches(widget.currentRouteName, destination.route);
    final focusNode = _focusNodeFor(index);
    void activate() {
      focusNode.requestFocus();
      widget.onDestinationSelected(destination.route);
    }

    return Semantics(
      button: true,
      selected: selected,
      enabled: widget.enabled,
      label: sidebarSemanticsLabel(destination.label,
          selected: selected, index: index),
      onTap: widget.enabled ? activate : null,
      excludeSemantics: true,
      child: Container(
        margin:
            const EdgeInsets.symmetric(horizontal: AppSpacing.md, vertical: 2),
        // Left selected bar on its own container: a borderRadius
        // cannot combine with non-uniform border colours.
        decoration: BoxDecoration(
          border: Border(
            left: BorderSide(
              color: selected
                  ? Theme.of(context).colorScheme.primary
                  : Colors.transparent,
              width: 3,
            ),
          ),
        ),
        child: Container(
          decoration: BoxDecoration(
            color: selected ? AppThemeColors.selectedTileBg(context) : null,
            borderRadius: AppRadii.card,
            // Visible keyboard focus: outline, not colour alone.
            border: Border.all(
              color: _focusedIndex == index
                  ? Theme.of(context).colorScheme.primary
                  : Colors.transparent,
              width: 1.5,
            ),
          ),
          child: Tooltip(
            message: '${destination.label} (Alt+${index + 1})',
            child: IconButton(
              focusNode: focusNode,
              icon: Icon(destination.icon,
                  color: AppThemeColors.textMuted(context)),
              onPressed: widget.enabled ? activate : null,
            ),
          ),
        ),
      ),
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

  /// Collapses to the icon rail. Null when shown standalone.
  final VoidCallback? onCollapse;

  const DesktopSidebar({
    Key? key,
    required this.currentRouteName,
    required this.onDestinationSelected,
    this.enabled = true,
    this.onCollapse,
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
  int? _focusedIndex;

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

  List<SidebarDestination> get _destinations => sidebarDestinations();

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
    for (var i = 0;
        i < _destinations.length && i < sidebarShortcutKeys.length;
        i++) {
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
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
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
                      if (widget.onCollapse != null)
                        IconButton(
                          icon: const Icon(Icons.keyboard_double_arrow_left,
                              color: Colors.white),
                          tooltip: 'Collapse navigation',
                          onPressed: enabled ? widget.onCollapse : null,
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: 8),
                Expanded(
                  child: ListView(
                    padding: EdgeInsets.zero,
                    children: [
                      for (var i = 0; i < _destinations.length; i++) ...[
                        if (i == 0 ||
                            _destinations[i].group !=
                                _destinations[i - 1].group)
                          _buildGroupHeader(_destinations[i].group),
                        _buildDestinationTile(
                          _destinations[i],
                          index: i,
                          iconColor: iconColor,
                          selectedBg: selectedBg,
                        ),
                      ],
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

  Widget _buildGroupHeader(String group) {
    return Semantics(
      header: true,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(
            AppSpacing.lg, AppSpacing.md, AppSpacing.lg, AppSpacing.xs),
        child: Text(
          group.toUpperCase(),
          style: TextStyle(
            fontSize: 11,
            fontWeight: FontWeight.w600,
            letterSpacing: 0.8,
            color: AppThemeColors.textMuted(context),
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
        child: Container(
          decoration: BoxDecoration(
            border: Border(
              // Non-colour selected marker (bar + bold label).
              left: BorderSide(
                color: selected
                    ? Theme.of(context).colorScheme.primary
                    : Colors.transparent,
                width: 3,
              ),
              // Visible keyboard focus outline, distinct from the
              // selected-tile background.
              top: BorderSide(
                color: _focusedIndex == index
                    ? Theme.of(context).colorScheme.primary
                    : Colors.transparent,
                width: 1.5,
              ),
              right: BorderSide(
                color: _focusedIndex == index
                    ? Theme.of(context).colorScheme.primary
                    : Colors.transparent,
                width: 1.5,
              ),
              bottom: BorderSide(
                color: _focusedIndex == index
                    ? Theme.of(context).colorScheme.primary
                    : Colors.transparent,
                width: 1.5,
              ),
            ),
          ),
          child: ListTile(
            focusNode: focusNode,
            onFocusChange: (focused) =>
                setState(() => _focusedIndex = focused ? index : null),
            leading: Icon(destination.icon, color: iconColor),
            title: Text(
              destination.label,
              overflow: TextOverflow.ellipsis,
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
      ),
    );
  }
}
