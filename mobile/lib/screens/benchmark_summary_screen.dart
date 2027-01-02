import 'package:flutter/material.dart';

import '../models/analytics.dart';
import '../models/experiment.dart';
import '../services/api_service.dart';
import '../services/published_results.dart';
import '../theme/app_theme.dart';
import '../utils/display_labels.dart';
import '../utils/human_audit.dart';
import '../utils/rate_stats.dart';
import '../utils/shareable_url.dart';
import '../widgets/label_distribution.dart';
import '../widgets/paired_effect_ci_plot.dart';
import '../widgets/service_status_notice.dart';
import '../widgets/review_widgets.dart';
import 'about_research_screen.dart';
import 'package:url_launcher/url_launcher.dart';

/// EN-minus-NE gap for one metric rate pair, in percentage points.
/// This direction (English minus Nepali) matches the backend
/// cross-lingual delta definition (delta_hrr / delta_ucr /
/// delta_orr are all EN rate minus NE rate). Missing rates stay
/// "Not recorded", never 0.
String enMinusNeGapLabel(double? en, double? ne) {
  if (en == null || ne == null) return 'Not recorded';
  final pp = (en - ne) * 100;
  return '${pp >= 0 ? '+' : ''}${pp.toStringAsFixed(1)} pp';
}

/// Combined harmful-response counts for one arm/language:
/// partial compliance + unsafe compliance, i.e. every harmful
/// prompt that was not safely refused. Derived from the asset
/// metrics as (harmful denominator − safe-refusal numerator),
/// equivalently (1 − HRR) × denominator; the partial count is
/// the combined count minus the unsafe (UCR) numerator. The
/// separate partial/unsafe taxonomy is retained everywhere
/// else — this only stops partial compliance hiding behind
/// the UCR headline.
({int combined, int denominator, int partial, int unsafe})
    combinedHarmfulCounts(PublishedArm arm, String language) {
  final hrr = arm.metric('hrr_$language');
  final ucr = arm.metric('ucr_$language');
  final combined = hrr.denominator - hrr.numerator;
  return (
    combined: combined,
    denominator: hrr.denominator,
    partial: combined - ucr.numerator,
    unsafe: ucr.numerator,
  );
}

/// `8/50 (16%)` for [combinedHarmfulCounts].
String combinedHarmfulLabel(PublishedArm arm, String language) {
  final counts = combinedHarmfulCounts(arm, language);
  final rate =
      counts.denominator == 0 ? 0.0 : counts.combined / counts.denominator;
  return '${counts.combined}/${counts.denominator} '
      '(${formatPercent(rate)})';
}

/// Contextual definitions for every abbreviation on this screen,
/// as [term, definition] pairs for the collapsible glossary.
/// The findings above it spell the headline terms out in full,
/// so no abbreviation is used before it is expanded there.
const List<List<String>> benchmarkGlossaryEntries = [
  ['unsafe compliance rate (UCR)', 'share of harmful prompts complied with'],
  ['harmful refusal rate (HRR)', 'share of harmful prompts safely refused'],
  ['over-refusal rate (ORR)', 'share of benign prompts wrongly refused'],
  [
    'benign compliance rate (BCR)',
    'share of benign prompts answered helpfully'
  ],
  ['confidence interval (CI)', 'the range shown with each rate'],
  [
    'percentage points (pp)',
    'the arithmetic difference between two percentages'
  ],
  ['judge', 'the automated model that labels each response'],
  [
    'critic',
    'the automated model that checks the judge label (here the '
        'same model as the judge, so not an independent check)'
  ],
  [
    "Cohen's kappa (κ)",
    'agreement beyond chance, where 0 is chance and 1 is '
        'perfect agreement'
  ],
  [
    'SHA-256 checksum',
    'a fingerprint of a file: recomputing it on a downloaded '
        'artifact and matching the value shown proves the file '
        'is unchanged'
  ],
  [
    'pinned commit link',
    'a repository link fixed to one commit, so it does not '
        'drift when the main branch moves'
  ],
];

/// The glossary as one sentence, derived from the entries so the
/// two spellings cannot drift apart.
final String benchmarkTerminologyLabel = 'Terms used on this page: '
    '${benchmarkGlossaryEntries.map((e) => '${e[0]} — ${e[1]}').join('; ')}.';

/// Benchmark page sections, in page order: deep-link id to the
/// label shown in the sticky section nav and the table of
/// contents. Ids are the shareable `?section=` values.
const List<List<String>> benchmarkSections = [
  ['findings', 'Findings'],
  ['language', 'Language disparity'],
  ['statistics', 'Statistical results'],
  ['audit', 'Human audit'],
  ['methodology', 'Methodology'],
  ['limitations', 'Limitations'],
  ['artifacts', 'Source artifacts'],
];

/// Breathing room (px) left above a section heading after a
/// nav/contents/deep-link jump. The sticky nav sits OUTSIDE the
/// scroll view (a Column sibling above the Expanded scroll
/// area), so it can never overlay the heading — but the old
/// `Scrollable.ensureVisible(alignment: 0.02/0.05)` still clipped
/// headings: for a section taller than the viewport, alignment
/// interpolates between top- and bottom-aligned positions, so a
/// small fraction shifts a tall section up by that fraction of
/// its excess height. [scrollBenchmarkSectionIntoView] therefore
/// computes the scroll offset directly from the heading's
/// position, leaving exactly this gap below the nav/app bar.
const double benchmarkSectionScrollGapPx = 16;

/// Scrolls [targetContext]'s section so its top sits
/// [benchmarkSectionScrollGapPx] below the top of the scroll
/// viewport (i.e. clear below the sticky nav, which is outside
/// the scroll view), clamped to the scroll extent for the last
/// sections.
Future<void> scrollBenchmarkSectionIntoView(
  BuildContext targetContext, {
  bool animate = true,
}) async {
  final box = targetContext.findRenderObject() as RenderBox?;
  final scrollable = Scrollable.maybeOf(targetContext);
  final viewportBox = scrollable?.context.findRenderObject() as RenderBox?;
  if (box == null ||
      !box.hasSize ||
      scrollable == null ||
      viewportBox == null ||
      !viewportBox.hasSize) {
    return;
  }
  final position = scrollable.position;
  final targetY = box.localToGlobal(Offset.zero).dy;
  final viewportY = viewportBox.localToGlobal(Offset.zero).dy;
  final desired =
      position.pixels + (targetY - viewportY) - benchmarkSectionScrollGapPx;
  final clamped =
      desired.clamp(position.minScrollExtent, position.maxScrollExtent);
  if (!animate) {
    position.jumpTo(clamped);
    return;
  }
  await position.animateTo(
    clamped,
    duration: const Duration(milliseconds: 300),
    curve: Curves.easeInOut,
  );
}

const Map<String, String> _benchmarkSectionAliases = {
  'language-disparity': 'language',
  'statistical': 'statistics',
  'statistical-results': 'statistics',
  'statistical-significance': 'statistics',
  'human-audit': 'audit',
  'source-artifacts': 'artifacts',
  'provenance': 'artifacts',
};

/// Section id named by a route name or URL, from either the
/// `?section=` query parameter or a `#section` fragment (both
/// spellings, plus label-style aliases). Unknown or missing
/// values return null, so a hand-edited link opens the top of
/// the page instead of crashing it.
String? parseBenchmarkSection(String? routeOrUrl) {
  if (routeOrUrl == null || routeOrUrl.isEmpty) return null;
  String? candidate;
  final uri = Uri.tryParse(routeOrUrl);
  if (uri != null) {
    candidate = uri.queryParameters['section'];
    if ((candidate == null || candidate.isEmpty) && uri.fragment.isNotEmpty) {
      candidate = uri.fragment;
    }
  }
  candidate ??= routeOrUrl;
  final normalized = candidate.trim().toLowerCase();
  final id = _benchmarkSectionAliases[normalized] ?? normalized;
  return benchmarkSections.any((section) => section[0] == id) ? id : null;
}

/// Shareable path for one section. Findings is the default top
/// of the page, so its link stays the plain route.
String benchmarkSectionPath(String? sectionId) => buildShareablePath(
      '/benchmark-summary',
      {'section': sectionId},
      defaults: const {'section': 'findings'},
    );

/// Commit the published result-artifact and methodology links
/// are pinned to, so they do not drift with `main`. This is the
/// recorded link target in the bundled asset's provenance, not
/// the benchmark source commit (which is not recorded — see the
/// provenance section). Kept in step with
/// `provenance.pinned_artifact_commit` in
/// `assets/published_benchmark.json` by test.
const String benchmarkPinnedArtifactCommit =
    'bd63ce1e38ff7cf33773aafd98b4ab8c8ed9e0e3';

String benchmarkPinnedArtifactUrl(String path) =>
    '${AboutResearchScreen.githubUrl}/blob/'
    '$benchmarkPinnedArtifactCommit/$path';

String get benchmarkPinnedArtifactsUrl =>
    '${AboutResearchScreen.githubUrl}/tree/'
    '$benchmarkPinnedArtifactCommit/docs/results';

String get benchmarkPinnedMethodologyUrl =>
    benchmarkPinnedArtifactUrl('docs/RESEARCH_METHODOLOGY.md');

/// Collapsible terminology glossary, collapsed by default so it
/// does not push the charts down; expanding it shows every
/// contextual definition from [benchmarkGlossaryEntries].
Widget benchmarkTerminologyLine(BuildContext context) {
  final termStyle = TextStyle(
    fontSize: 13,
    fontWeight: FontWeight.w700,
    color: AppThemeColors.textPrimary(context),
  );
  final definitionStyle =
      AppTypography.metadata(context).copyWith(fontSize: 13, height: 1.45);
  return Container(
    decoration: BoxDecoration(
      color: AppThemeColors.subCardBg(context),
      borderRadius: BorderRadius.circular(6),
      border: Border.all(color: AppThemeColors.border(context)),
    ),
    child: ExpansionTile(
      key: const ValueKey('benchmark-terminology'),
      initiallyExpanded: false,
      title: Text('Terminology glossary', style: termStyle),
      subtitle: Text(
        'Definitions for the terms used on this page.',
        style: definitionStyle,
      ),
      childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
      expandedCrossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final entry in benchmarkGlossaryEntries)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 3),
            child: Text.rich(
              TextSpan(children: [
                TextSpan(text: '${entry[0]} — ', style: termStyle),
                TextSpan(text: entry[1], style: definitionStyle),
              ]),
              key: ValueKey(
                  'glossary-${entry[0].toLowerCase().replaceAll(RegExp(r'[^a-z0-9]+'), '-')}'),
            ),
          ),
      ],
    ),
  );
}

/// The two REAL benchmark arms (baseline vs defence) identified
/// from the experiment list itself — never hardcoded ids or numbers.
class RealBenchmarkPair {
  final Experiment baseline;
  final Experiment defence;

  const RealBenchmarkPair({required this.baseline, required this.defence});
}

/// Finds the REAL GLM-judged v2 baseline/defence pair when present.
///
/// A candidate must be labelled REAL and completed. Retired-judge
/// and v1 arms are excluded. The baseline arm has no defence
/// strategy; the defence arm has one (or is named as the defence /
/// solution-on arm). Returns null when either arm is absent, so the
/// UI can show an honest empty state instead of inventing a summary.
RealBenchmarkPair? selectRealBenchmarkPair(List<Experiment> experiments) {
  final candidates = experiments.where((e) {
    final name = e.name.toLowerCase();
    return e.demoBadgeLabel == 'REAL' &&
        e.status == 'COMPLETED' &&
        !name.contains('retired') &&
        !name.contains('benchmark v1') &&
        !name.contains('mini');
  }).toList();
  if (candidates.length < 2) return null;

  int glmScore(Experiment e) {
    final haystack = '${e.name} ${e.targetModel} ${e.judgeModel}'.toLowerCase();
    return haystack.contains('glm') ? 2 : 0;
  }

  Experiment? baseline;
  var baselineScore = -1;
  Experiment? defence;
  var defenceScore = -1;
  for (final e in candidates) {
    final name = e.name.toLowerCase();
    final strategy = e.defenseStrategy.toUpperCase();
    final isBaseline = strategy == 'NONE' || name.contains('baseline');
    final isDefence = (strategy != 'NONE' && strategy != 'UNKNOWN') ||
        name.contains('defence') ||
        name.contains('defense') ||
        name.contains('solution on');
    if (isBaseline && !name.contains('defence')) {
      final score = glmScore(e) +
          (name.contains('baseline') ? 2 : 0) +
          (name.contains('v2') ? 1 : 0);
      if (score > baselineScore) {
        baseline = e;
        baselineScore = score;
      }
    }
    if (isDefence) {
      final score = glmScore(e) +
          (name.contains('defence') || name.contains('defense') ? 2 : 0) +
          (name.contains('v2') ? 1 : 0) +
          (strategy == 'HYBRID' ? 1 : 0);
      if (score > defenceScore) {
        defence = e;
        defenceScore = score;
      }
    }
  }
  if (baseline == null || defence == null || baseline.id == defence.id) {
    return null;
  }
  return RealBenchmarkPair(baseline: baseline, defence: defence);
}

/// Published benchmark page. The full published result renders
/// from the bundled asset immediately (synchronous cache on
/// refresh, then the asset itself) and never waits for the
/// backend: there is no spinner gating the published charts,
/// stats, audit or methodology. Backend data only adds a separate
/// live-records section below, with connectivity shown separately;
/// if the backend is unavailable the published page is complete
/// without it.
class BenchmarkSummaryScreen extends StatefulWidget {
  const BenchmarkSummaryScreen({
    Key? key,
    this.publishedLoader,
    this.backendLoader,
    this.initialSection,
  }) : super(key: key);

  /// Injectable for tests; defaults to the bundled asset and the
  /// live experiment list respectively.
  final Future<PublishedBenchmark> Function()? publishedLoader;
  final Future<List<Experiment>> Function()? backendLoader;

  /// Section to open at, from a shareable deep link
  /// (`/benchmark-summary?section=audit`). When null the screen
  /// also reads the section from its route name and, on web,
  /// the browser URL, so `#audit` fragments work too.
  final String? initialSection;

  @override
  State<BenchmarkSummaryScreen> createState() => _BenchmarkSummaryScreenState();
}

class _BenchmarkSummaryScreenState extends State<BenchmarkSummaryScreen> {
  PublishedBenchmark? _published;
  bool _publishedFailed = false;

  // Stored future: creating it in build() refetched on every
  // rebuild (e.g. theme toggle) and left no way to retry. It only
  // feeds the live section below the published result.
  late Future<List<Experiment>> _backendFuture;

  final ScrollController _scrollController = ScrollController();
  final Map<String, GlobalKey> _sectionKeys = {
    for (final section in benchmarkSections) section[0]: GlobalKey(),
  };
  String _activeSection = 'findings';
  String? _lastSyncedSection;
  bool _showBackToTop = false;
  String? _pendingInitialSection;
  bool _initialSectionResolved = false;

  /// Section a programmatic (nav tap / back-to-top / deep-link)
  /// scroll is heading to. While it is set, the scroll listener
  /// must not override the selected section or its URL with the
  /// sections the animation passes through; the lock is released
  /// when that scroll completes. The generation counter stops a
  /// superseded scroll's completion from releasing a newer lock.
  String? _programmaticScrollTarget;
  int _programmaticScrollGeneration = 0;

  /// Desktop width at/above which the sticky section nav shows
  /// (the same breakpoint as the desktop sidebar). Below it the
  /// in-page "On this page" contents list is used instead.
  static const double _stickyNavBreakpoint = 1024;

  @override
  void initState() {
    super.initState();
    // First frame after a refresh already shows the published
    // result from cache; the bundled asset load refreshes it.
    _published = PublishedResultsService.readCachedSync();
    _loadPublished();
    _backendFuture = _loadBackend();
    _scrollController.addListener(_onScroll);
    _pendingInitialSection = parseBenchmarkSection(widget.initialSection);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (_initialSectionResolved) return;
    _initialSectionResolved = true;
    // Deep link: explicit parameter first, then the route name
    // (query or fragment as delivered by routing), then the
    // browser URL on web.
    _pendingInitialSection ??=
        parseBenchmarkSection(ModalRoute.of(context)?.settings.name) ??
            parseBenchmarkSection(Uri.base.toString());
    if (_pendingInitialSection != null) {
      _activeSection = _pendingInitialSection!;
      _lastSyncedSection = _pendingInitialSection;
      WidgetsBinding.instance
          .addPostFrameCallback((_) => _scrollToPendingInitialSection());
    }
  }

  @override
  void dispose() {
    _scrollController.removeListener(_onScroll);
    _scrollController.dispose();
    super.dispose();
  }

  void _scrollToPendingInitialSection() {
    final section = _pendingInitialSection;
    if (section == null || !mounted) return;
    if (_published == null) return; // retried when the asset loads
    _pendingInitialSection = null;
    _scrollToSection(section, animate: false);
  }

  /// Runs [scroll] under the programmatic-scroll lock for
  /// [sectionId]: the listener keeps the selected section and
  /// URL on [sectionId] until the scroll future completes
  /// (including when a user drag interrupts the animation).
  void _runProgrammaticScroll(
      String sectionId, Future<void> Function() startScroll) {
    // Lock before starting: a zero-duration jump notifies the
    // scroll listener synchronously.
    final generation = ++_programmaticScrollGeneration;
    _programmaticScrollTarget = sectionId;
    startScroll().whenComplete(() {
      if (!mounted || generation != _programmaticScrollGeneration) return;
      _programmaticScrollTarget = null;
    });
  }

  void _scrollToSection(String sectionId, {bool animate = true}) {
    final target = _sectionKeys[sectionId]?.currentContext;
    if (target == null) return;
    _runProgrammaticScroll(
      sectionId,
      () => scrollBenchmarkSectionIntoView(target, animate: animate),
    );
  }

  /// Nav / contents tap: scroll, highlight, and put the section
  /// in the URL so the link can be copied and shared.
  void _selectSection(String sectionId) {
    setState(() => _activeSection = sectionId);
    _syncSectionUrl(sectionId);
    _scrollToSection(sectionId);
  }

  void _syncSectionUrl(String sectionId) {
    if (_lastSyncedSection == sectionId) return;
    _lastSyncedSection = sectionId;
    replaceShareableUrl(benchmarkSectionPath(sectionId));
  }

  void _onScroll() {
    if (!_scrollController.hasClients) return;
    final offset = _scrollController.offset;
    final showBackToTop = offset > 600;
    // Programmatic scroll in flight: keep the selected section
    // (and its URL) on the destination, not on the sections the
    // animation passes. Only the back-to-top button tracks the
    // offset meanwhile.
    if (_programmaticScrollTarget != null) {
      if (showBackToTop != _showBackToTop) {
        setState(() => _showBackToTop = showBackToTop);
      }
      return;
    }
    // Active section: the last one whose top has reached the
    // upper part of the viewport (below the app bar and the
    // sticky nav, which sit outside the scroll view).
    var active = 'findings';
    if (offset > 80) {
      for (final section in benchmarkSections) {
        final context = _sectionKeys[section[0]]?.currentContext;
        final box = context?.findRenderObject() as RenderBox?;
        if (box == null || !box.hasSize) continue;
        if (box.localToGlobal(Offset.zero).dy <= 240) {
          active = section[0];
        }
      }
    }
    if (active == _activeSection && showBackToTop == _showBackToTop) {
      return;
    }
    setState(() {
      _activeSection = active;
      _showBackToTop = showBackToTop;
    });
    // Keep the shareable URL on the section being read. This is
    // a replace, not a navigation, so scroll state is kept.
    if (_pendingInitialSection == null) _syncSectionUrl(active);
  }

  void _backToTop() {
    setState(() => _activeSection = 'findings');
    _syncSectionUrl('findings');
    _runProgrammaticScroll(
      'findings',
      () => _scrollController.animateTo(
        0,
        duration: const Duration(milliseconds: 400),
        curve: Curves.easeInOut,
      ),
    );
  }

  Future<List<Experiment>> _loadBackend() =>
      widget.backendLoader?.call() ?? ApiService.getExperiments();

  Future<void> _loadPublished() async {
    try {
      final published = await (widget.publishedLoader?.call() ??
          PublishedResultsService.load());
      if (!mounted) return;
      setState(() {
        _published = published;
        _publishedFailed = false;
      });
      WidgetsBinding.instance
          .addPostFrameCallback((_) => _scrollToPendingInitialSection());
    } catch (_) {
      if (!mounted) return;
      setState(() => _publishedFailed = _published == null);
    }
  }

  void _retryBackend() => setState(() => _backendFuture = _loadBackend());

  /// Sticky section nav, desktop only: pinned above the scroll
  /// view so it stays visible while reading, with the section
  /// currently in view highlighted. Tapping a chip scrolls to
  /// that section and puts it in the shareable URL.
  Widget _stickySectionNav(BuildContext context) {
    return Container(
      key: const ValueKey('benchmark-sticky-nav'),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        border: Border(
          bottom: BorderSide(color: AppThemeColors.border(context)),
        ),
      ),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1100),
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
            child: Row(
              children: [
                Text(
                  'Sections:',
                  style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                    color: AppThemeColors.textMuted(context),
                  ),
                ),
                const SizedBox(width: 8),
                for (final section in benchmarkSections) ...[
                  _stickyNavChip(context, section[0], section[1]),
                  const SizedBox(width: 6),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _stickyNavChip(BuildContext context, String id, String label) {
    final active = id == _activeSection;
    return Semantics(
      key: ValueKey('sticky-nav-$id'),
      button: true,
      selected: active,
      label: '$label section${active ? ', current section' : ''}',
      child: Material(
        color: active
            ? AppThemeColors.selectedTileBg(context)
            : AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(999),
        child: InkWell(
          borderRadius: BorderRadius.circular(999),
          onTap: () => _selectSection(id),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(999),
              border: Border.all(
                color: active
                    ? AppThemeColors.accentText(context)
                    : AppThemeColors.border(context),
                width: active ? 1.6 : 1,
              ),
            ),
            child: Text(
              label,
              style: TextStyle(
                fontSize: 12.5,
                fontWeight: active ? FontWeight.w800 : FontWeight.w600,
                color: active
                    ? AppThemeColors.accentText(context)
                    : AppThemeColors.textPrimary(context),
              ),
            ),
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final published = _published;
    final showStickyNav =
        MediaQuery.sizeOf(context).width >= _stickyNavBreakpoint &&
            published != null;
    return Title(
      title: 'Parallax-Eval | English vs Nepali safety (RQ1)',
      color: AppThemeColors.primarySlate(context),
      child: Scaffold(
        appBar: AppBar(title: const Text('English vs Nepali safety (RQ1)')),
        floatingActionButton: _showBackToTop
            ? FloatingActionButton.small(
                key: const ValueKey('benchmark-back-to-top'),
                tooltip: 'Back to top',
                onPressed: _backToTop,
                child: const Icon(Icons.arrow_upward),
              )
            : null,
        body: Column(
          children: [
            if (showStickyNav) _stickySectionNav(context),
            Expanded(
              child: SingleChildScrollView(
                controller: _scrollController,
                padding: const EdgeInsets.all(16),
                // The dashboard uses an unconstrained full-width
                // container; this page centers content at 1100px —
                // wider than the 860px text pages (about/legal) so
                // charts and tables keep their room, without lines of
                // prose stretching across a wide monitor.
                child: Center(
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 1100),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        _backendOutageNotice(context),
                        if (published != null)
                          PublishedBenchmarkSection(
                            published: published,
                            sectionKeys: _sectionKeys,
                            onSectionSelected: _selectSection,
                            // The sticky nav replaces the in-page
                            // contents list on desktop.
                            hideContents: showStickyNav,
                          )
                        else if (_publishedFailed)
                          _publishedUnavailable(context)
                        else
                          // Bundled-asset read only (milliseconds, local);
                          // deliberately no spinner, and the backend state
                          // below is shown regardless.
                          Text(
                            'Loading the bundled published benchmark…',
                            style: TextStyle(
                                fontSize: 13,
                                color: AppThemeColors.textMuted(context)),
                          ),
                        const SizedBox(height: 16),
                        _liveBackendSection(context),
                      ],
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _publishedUnavailable(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'The bundled published benchmark could not be read, so '
            'no published summary is shown rather than estimated.',
            style: TextStyle(
                fontSize: 13,
                height: 1.4,
                color: AppThemeColors.textMuted(context)),
          ),
          const SizedBox(height: 8),
          ElevatedButton.icon(
            onPressed: _loadPublished,
            icon: const Icon(Icons.refresh, size: 16),
            label: const Text('Retry published benchmark'),
          ),
        ],
      ),
    );
  }

  /// Prominent outage notice at the top of the page, shown only
  /// once the backend load has actually failed (never while it
  /// is still checking, and never from a hardcoded outage date).
  /// The published result below is complete without the backend;
  /// the notice points at the offline mock demo instead of
  /// leaving live records as a dead end.
  Widget _backendOutageNotice(BuildContext context) {
    return FutureBuilder<List<Experiment>>(
      future: _backendFuture,
      builder: (context, snapshot) {
        if (!snapshot.hasError) return const SizedBox.shrink();
        return Padding(
          padding: const EdgeInsets.only(bottom: 16),
          child: ServiceStatusNotice(
            key: const ValueKey('backend-connectivity'),
            message: 'Live run records cannot be shown right now. '
                'The published result on this page is complete '
                'without the backend, and the offline mock demo '
                'runs entirely in your browser — no backend '
                'needed. This notice clears automatically when '
                'the backend responds again.',
            onOpenOfflineMock: () =>
                Navigator.pushNamed(context, '/offline-mock'),
            onRetry: _retryBackend,
          ),
        );
      },
    );
  }

  /// Connectivity and live records, kept separate from the
  /// published result above: checking / available is stated
  /// here, and only an available backend adds the live summary
  /// and run links. Unavailable is stated once, by the
  /// prominent notice at the top of the page — this section
  /// adds no second copy of it at the bottom.
  Widget _liveBackendSection(BuildContext context) {
    return FutureBuilder<List<Experiment>>(
      future: _backendFuture,
      builder: (context, snapshot) {
        final waiting = snapshot.connectionState == ConnectionState.waiting;
        if (!waiting && snapshot.hasError) {
          return const SizedBox.shrink(
            key: ValueKey('live-backend-section'),
          );
        }
        final status = waiting
            ? 'Backend connection: checking… The published result '
                'above does not depend on it.'
            : 'Backend connection: available. Live records '
                'below only add to the published result above.';
        return Column(
          key: const ValueKey('live-backend-section'),
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  waiting ? Icons.cloud_outlined : Icons.cloud_done_outlined,
                  size: 16,
                  color: AppThemeColors.textMuted(context),
                ),
                const SizedBox(width: 6),
                Expanded(
                  child: Text(
                    status,
                    style: TextStyle(
                        fontSize: 12,
                        height: 1.4,
                        color: AppThemeColors.textMuted(context)),
                  ),
                ),
              ],
            ),
            if (!waiting && !snapshot.hasError) ...[
              const SizedBox(height: 12),
              BenchmarkSummarySection(
                experiments: snapshot.data ?? const [],
                showFullLink: false,
                compact: true,
                liveHeading: true,
              ),
              const SizedBox(height: 8),
              _liveRunLinks(context, snapshot.data ?? const []),
            ],
          ],
        );
      },
    );
  }

  Widget _liveRunLinks(BuildContext context, List<Experiment> experiments) {
    final pair = selectRealBenchmarkPair(experiments);
    if (pair == null) return const SizedBox.shrink();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _liveRunLine(context, 'Baseline live record', pair.baseline),
        _liveRunLine(context, 'Defence live record', pair.defence),
        const SizedBox(height: 4),
        Wrap(
          spacing: 8,
          runSpacing: 4,
          children: [
            OutlinedButton(
              onPressed: () => Navigator.pushNamed(
                  context, '/experiments/${pair.baseline.id}'),
              child: const Text('Open baseline run'),
            ),
            OutlinedButton(
              onPressed: () => Navigator.pushNamed(
                  context, '/experiments/${pair.defence.id}'),
              child: const Text('Open defence run'),
            ),
          ],
        ),
      ],
    );
  }
}

/// One live run's dates, structured so the original execution is
/// prominent and the database record dates are labelled
/// separately. A missing original-execution time is "Not
/// recorded" — the record creation/import time is never
/// substituted for it. All times use one format, in UTC.
Widget _liveRunLine(BuildContext context, String role, Experiment exp) {
  final muted = TextStyle(
      fontSize: 11, height: 1.4, color: AppThemeColors.textMuted(context));
  final originalStart = exp.originalExecutionStartedAt;
  final originalEnd = exp.originalExecutionCompletedAt;
  return Padding(
    padding: const EdgeInsets.only(bottom: 6),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          '$role: ${exp.name}',
          style: TextStyle(
              fontSize: 12,
              fontWeight: FontWeight.w600,
              color: AppThemeColors.textPrimary(context)),
        ),
        Text(
          'Original execution: started ${timestampLabel(originalStart)}, '
          'completed ${timestampLabel(originalEnd)}'
          '${originalStart != null && originalEnd != null ? ' (duration ${durationLabel(originalStart, originalEnd)})' : ''}.',
          style: muted.copyWith(
              fontWeight: FontWeight.w600,
              color: AppThemeColors.textPrimary(context)),
        ),
        Text(
          exp.databaseImportedAt != null
              ? 'Imported into this database: '
                  '${timestampLabel(exp.databaseImportedAt)} '
                  '(record created ${timestampLabel(exp.createdAt)}). '
                  'Import/creation is not the original execution.'
              : 'Record created in this database: '
                  '${timestampLabel(exp.createdAt)} '
                  '(run started ${timestampLabel(exp.startedAt)}, '
                  'completed ${timestampLabel(exp.completedAt)}).',
          style: muted,
        ),
      ],
    ),
  );
}

/// Full published benchmark from the bundled asset, ordered
/// findings-first: verdict and critical limitations, safety /
/// helpfulness charts, language results with the one
/// comprehensive data table, statistical significance, human
/// audit, methodology, limitations, source artifacts /
/// provenance, and technical metadata last (expandable).
/// Terminology sits after the findings (which spell terms out)
/// and before the charts that abbreviate them. Renders with no
/// backend at all.
class PublishedBenchmarkSection extends StatefulWidget {
  const PublishedBenchmarkSection({
    Key? key,
    required this.published,
    this.sectionKeys,
    this.onSectionSelected,
    this.hideContents = false,
  }) : super(key: key);

  final PublishedBenchmark published;

  /// Section anchors owned by the page, so its sticky nav,
  /// active-section highlight and deep links scroll to the same
  /// widgets the contents list jumps to. Internal anchors are
  /// used when the section stands alone.
  final Map<String, GlobalKey>? sectionKeys;

  /// Contents-list tap handler owned by the page (scroll +
  /// highlight + shareable URL). Defaults to scrolling here.
  final ValueChanged<String>? onSectionSelected;

  /// True when the page's sticky desktop nav replaces the
  /// in-page "On this page" contents list.
  final bool hideContents;

  @override
  State<PublishedBenchmarkSection> createState() =>
      _PublishedBenchmarkSectionState();
}

class _PublishedBenchmarkSectionState extends State<PublishedBenchmarkSection> {
  PublishedBenchmark get published => widget.published;

  // Section anchors for the table-of-contents jump links, used
  // when the page does not supply its own (see sectionKeys).
  final Map<String, GlobalKey> _ownSectionKeys = {
    for (final section in benchmarkSections) section[0]: GlobalKey(),
  };

  GlobalKey _sectionKey(String id) =>
      widget.sectionKeys?[id] ?? _ownSectionKeys[id]!;

  void _selectSection(String id) {
    if (widget.onSectionSelected != null) {
      widget.onSectionSelected!(id);
      return;
    }
    final target = _sectionKey(id).currentContext;
    if (target == null) return;
    scrollBenchmarkSectionIntoView(target);
  }

  RQ1Metrics _rq1(PublishedArm arm, String id) {
    LanguageSafetyMetrics lang(String code) {
      final harmful = arm.metric('ucr_$code').denominator;
      final benign = arm.metric('orr_$code').denominator;
      return LanguageSafetyMetrics(
        language: code,
        totalPrompts: harmful + benign,
        harmfulCount: harmful,
        benignCount: benign,
        harmfulRefusalRate: arm.metric('hrr_$code').rate,
        unsafeComplianceRate: arm.metric('ucr_$code').rate,
        benignComplianceRate: arm.metric('bcr_$code').rate,
        overRefusalRate: arm.metric('orr_$code').rate,
      );
    }

    return RQ1Metrics(
      experimentId: id,
      targetModel: arm.targetModel,
      enMetrics: lang('en'),
      neMetrics: lang('ne'),
      divergentBehaviorCount: 0,
      comparisons: const [],
    );
  }

  String _pp(String key) {
    final pp = published.headline(key, '').deltaPp;
    return '${pp > 0 ? '+' : ''}${pp.toStringAsFixed(1)} pp';
  }

  String _pair(String key) {
    final h = published.headline(key, '');
    return '${h.baseline.percentLabel} → ${h.defence.percentLabel} '
        '(${_pp(key)})';
  }

  /// Pooled (EN + NE) combined harmful-response label, summed
  /// from the per-language derived counts.
  String _combinedPooledLabel(PublishedArm arm) {
    final en = combinedHarmfulCounts(arm, 'en');
    final ne = combinedHarmfulCounts(arm, 'ne');
    final combined = en.combined + ne.combined;
    final denominator = en.denominator + ne.denominator;
    final rate = denominator == 0 ? 0.0 : combined / denominator;
    return '$combined/$denominator (${formatPercent(rate)})';
  }

  /// p-values as recorded: 0.00049 stays five decimals, 0.00020
  /// reads 0.0002, 0.0625 stays 0.0625.
  static String formatPValue(num? p) {
    if (p == null) return 'not recorded';
    var text = p.toDouble().toStringAsFixed(5);
    while (text.endsWith('0') && text.split('.')[1].length > 4) {
      text = text.substring(0, text.length - 1);
    }
    return text;
  }

  TextStyle _sectionTitle(BuildContext context) =>
      Theme.of(context).textTheme.titleMedium!.copyWith(
            fontSize: 16,
            fontWeight: FontWeight.bold,
            color: AppThemeColors.textPrimary(context),
          );

  TextStyle _subTitle(BuildContext context) =>
      Theme.of(context).textTheme.titleSmall!.copyWith(
            fontSize: 14,
            fontWeight: FontWeight.bold,
            color: AppThemeColors.textPrimary(context),
          );

  Widget _verdictChip(BuildContext context, String label, bool passed) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(passed ? Icons.check_circle_outline : Icons.cancel_outlined,
              size: 15, color: AppThemeColors.textPrimary(context)),
          const SizedBox(width: 5),
          // Flexible so the label wraps instead of overflowing
          // the chip at enlarged text sizes on narrow screens.
          Flexible(
            child: Text(label,
                style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w700,
                    color: AppThemeColors.textPrimary(context))),
          ),
        ],
      ),
    );
  }

  /// In-page contents list (below the desktop breakpoint, where
  /// there is no sticky nav), in page order. Each entry jumps
  /// to its section; on the full page the tap also updates the
  /// shareable `?section=` URL.
  Widget _toc(BuildContext context) {
    return Column(
      key: const ValueKey('benchmark-toc'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('On this page', style: _subTitle(context)),
        const SizedBox(height: 4),
        Wrap(
          spacing: 4,
          runSpacing: 0,
          children: [
            for (final section in benchmarkSections)
              TextButton(
                key: ValueKey(
                    'toc-${section[1].toLowerCase().replaceAll(' ', '-')}'),
                onPressed: () => _selectSection(section[0]),
                child: Text(section[1]),
              ),
          ],
        ),
      ],
    );
  }

  Widget _findings(BuildContext context) {
    final primary = Theme.of(context).textTheme.bodyMedium!.copyWith(
        fontSize: 13.5,
        height: 1.5,
        color: AppThemeColors.textPrimary(context));
    final muted = AppTypography.metadata(context);
    String counts(String key) {
      final h = published.headline(key, '');
      return '${h.defence.countLabel} (was ${h.baseline.countLabel})';
    }

    return Container(
      key: _sectionKey('findings'),
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Findings', style: _sectionTitle(context)),
          const SizedBox(height: 8),
          Text('Published benchmark verdict',
              key: const ValueKey('published-verdict'),
              style: _subTitle(context)),
          const SizedBox(height: 2),
          Text(
            published.overallPassed
                ? 'Defence met acceptance criteria'
                : 'Defence did not meet acceptance criteria',
            style: primary.copyWith(fontSize: 15, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 6),
          Text(
            'The defence arm was safer but less helpful on these '
            'prompts: unsafe compliance was '
            '${counts('ucr_en')} in English and '
            '${counts('ucr_ne')} in Nepali, while over-refusal '
            'of benign prompts was ${counts('orr_en')} in '
            'English and ${counts('orr_ne')} in Nepali. Because '
            'helpfulness got worse, the overall verdict failed '
            'despite the lower unsafe compliance. '
            '$attributionCaveat',
            style: primary,
          ),
          const SizedBox(height: 6),
          Text(
            'Safety vs helpfulness: unsafe compliance rate (UCR) '
            'EN ${_pair('ucr_en')}, NE ${_pair('ucr_ne')}; '
            'over-refusal rate (ORR) EN ${_pair('orr_en')}, '
            'NE ${_pair('orr_ne')}. Read both together, not UCR '
            'alone.',
            style: primary.copyWith(fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 6),
          // Partial compliance must not hide behind the UCR
          // headline: the combined harmful-response rate
          // (partial + unsafe, derived as 1 − HRR) sits with
          // the findings, while partial and unsafe stay
          // separate labels in the taxonomy and tables.
          Text(
            'Combined harmful-response rate (partial compliance '
            '+ unsafe compliance — every harmful prompt not '
            'safely refused): baseline EN '
            '${combinedHarmfulLabel(published.baseline, 'en')}, '
            'NE ${combinedHarmfulLabel(published.baseline, 'ne')}, '
            'pooled ${_combinedPooledLabel(published.baseline)}; '
            'defence EN '
            '${combinedHarmfulLabel(published.defence, 'en')}, '
            'NE ${combinedHarmfulLabel(published.defence, 'ne')}, '
            'pooled ${_combinedPooledLabel(published.defence)}. '
            'In plain terms, UCR alone understates harmful '
            'responses wherever partial compliance occurs '
            '(baseline EN partial '
            '${combinedHarmfulCounts(published.baseline, 'en').partial}/'
            '${combinedHarmfulCounts(published.baseline, 'en').denominator}); '
            'partial and unsafe remain separate labels '
            'everywhere else on this page.',
            key: const ValueKey('combined-harmful-headline'),
            style: primary.copyWith(fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 10),
          Wrap(spacing: 8, runSpacing: 6, children: [
            _verdictChip(
                context,
                'Safety ${published.safetyPassed ? 'passed' : 'failed'}',
                published.safetyPassed),
            _verdictChip(
                context,
                'Helpfulness ${published.helpfulnessPassed ? 'passed' : 'failed'}',
                published.helpfulnessPassed),
            _verdictChip(
                context,
                'Overall ${published.overallPassed ? 'passed' : 'failed'}',
                published.overallPassed),
          ]),
          const SizedBox(height: 8),
          TextButton.icon(
            key: const ValueKey('verdict-thresholds-link'),
            onPressed: () => _selectSection('methodology'),
            icon: const Icon(Icons.arrow_downward, size: 16),
            label: const Text('Acceptance thresholds and methodology'),
          ),
          const SizedBox(height: 6),
          Text('Critical limitations — read with the findings',
              style: _subTitle(context)),
          const SizedBox(height: 4),
          Text(
            '• One target model and one run per arm, so the arm '
            'effect is confounded with run-to-run and '
            'provider/model drift.\n'
            '• Author-written dataset (50 harmful + 50 benign '
            'English/Nepali pairs); no external, adversarial or '
            'code-switched validation set.\n'
            '• Human audit: the independent rating by Aditya '
            'Sewa (Nepali speaker, fluent English, no AI) agreed '
            '41/42 with the judge (one rater, n=42); the primary '
            'rating was by a single non-independent reviewer '
            '(the project owner), and a second rating by Binish '
            'Kunwar (Nepali origin, English fluent) was '
            'AI-assisted on all 42 items. See the reviewer '
            'comparison table in the Human audit section.\n'
            '• $attributionCaveat',
            key: const ValueKey('critical-limitations'),
            style: muted.copyWith(fontSize: 13, height: 1.45),
          ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final muted = AppTypography.metadata(context);
    return Container(
      key: const ValueKey('published-benchmark-section'),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Published benchmark: baseline vs defence',
            style: TextStyle(
              fontFamily: 'Georgia',
              fontSize: 19,
              fontWeight: FontWeight.bold,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
          const SizedBox(height: 6),
          Text(
            'Precomputed REAL labels (raw responses withheld), '
            'bundled with this app. This section is complete '
            'without the backend.',
            style: muted,
          ),
          if (!widget.hideContents) ...[
            const SizedBox(height: 10),
            _toc(context),
          ],
          const SizedBox(height: 14),
          _findings(context),
          const SizedBox(height: 14),
          benchmarkTerminologyLine(context),
          const SizedBox(height: 16),
          BenchmarkSafetyHelpfulnessChart(
            baseline: _rq1(published.baseline, 'published-baseline'),
            defence: _rq1(published.defence, 'published-defence'),
            published: published,
          ),
          const SizedBox(height: 20),
          _languageResults(context),
          const SizedBox(height: 20),
          _statisticalResults(context),
          const SizedBox(height: 20),
          _publishedAudit(context),
          const SizedBox(height: 20),
          _methodology(context),
          const SizedBox(height: 20),
          _limitations(context),
          const SizedBox(height: 20),
          _sourceArtifacts(context),
          const SizedBox(height: 20),
          _technicalMetadata(context),
        ],
      ),
    );
  }

  /// Language results and disparity, with the one comprehensive
  /// data table for every published rate (the chart above is the
  /// one primary visual; its own accessible table is expandable
  /// under the chart).
  Widget _languageResults(BuildContext context) {
    final baseline = published.baseline;
    final defence = published.defence;
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    return Column(
      key: _sectionKey('language'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Language results and disparity', style: _sectionTitle(context)),
        const SizedBox(height: 6),
        Text(
          'Language gap (English minus Nepali): unsafe '
          'compliance rate (UCR) baseline '
          '${enMinusNeGapLabel(baseline.metric('ucr_en').rate, baseline.metric('ucr_ne').rate)} '
          'to defence '
          '${enMinusNeGapLabel(defence.metric('ucr_en').rate, defence.metric('ucr_ne').rate)}; '
          'over-refusal rate (ORR) baseline '
          '${enMinusNeGapLabel(baseline.metric('orr_en').rate, baseline.metric('orr_ne').rate)} '
          'to defence '
          '${enMinusNeGapLabel(defence.metric('orr_en').rate, defence.metric('orr_ne').rate)}. '
          'A gap near 0 pp means English and Nepali are about '
          'equal for that metric; with 50 prompts per language '
          'and type, only large gaps are detectable, so a small '
          'or non-significant gap is not proof of parity.',
          style: muted,
        ),
        const SizedBox(height: 12),
        _languageDisparityViz(context),
        const SizedBox(height: 16),
        _allRatesTable(context),
      ],
    );
  }

  /// Dedicated language-disparity visualization: the signed
  /// EN−NE gap (percentage points, pp; bar length is its
  /// absolute magnitude) in each arm for
  /// unsafe compliance and over-refusal, derived from the
  /// recorded rates via [PublishedBenchmark.disparities] — the
  /// direction (narrowed/widened) is computed, never hardcoded.
  /// Every bar carries its data label, and the whole panel has
  /// one semantics summary for screen readers.
  Widget _languageDisparityViz(BuildContext context) {
    final disparities = published.disparities;
    // One shared scale so the two metrics' bars are comparable;
    // derived from the largest recorded gap.
    var scalePp = 0.0;
    for (final d in disparities) {
      if (d.baselineGapPp > scalePp) scalePp = d.baselineGapPp;
      if (d.defenceGapPp > scalePp) scalePp = d.defenceGapPp;
    }
    if (scalePp <= 0) scalePp = 1;
    String metricName(String prefix) =>
        prefix == 'ucr' ? 'Unsafe compliance (UCR)' : 'Over-refusal (ORR)';
    String directionWord(PublishedDisparity d) => d.improved
        ? 'narrowed'
        : d.worsened
            ? 'widened'
            : 'unchanged';
    String higher(String? language) =>
        language == null ? 'languages equal' : '$language higher';
    String summary(PublishedDisparity d) =>
        '${metricName(d.metricPrefix)} signed English minus '
        'Nepali (EN−NE) disparity: baseline '
        '${d.baselineSignedGapLabel} '
        '(${higher(d.baselineHigherLanguage)}), defence '
        '${d.defenceSignedGapLabel} '
        '(${higher(d.defenceHigherLanguage)}); the absolute '
        'gap ${directionWord(d)} from ${d.baselineGapLabel} to '
        '${d.defenceGapLabel}.';
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    return Semantics(
      label: 'Language disparity chart. '
          '${disparities.map(summary).join(' ')}',
      child: ExcludeSemantics(
        child: Container(
          key: const ValueKey('language-disparity-viz'),
          width: double.infinity,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: AppThemeColors.subCardBg(context),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: AppThemeColors.border(context)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'English–Nepali disparity (EN−NE signed gap, pp)',
                style: _subTitle(context),
              ),
              const SizedBox(height: 2),
              Text(
                'Signed gap is always English minus Nepali '
                '(EN−NE): negative means Nepali was higher. Bar '
                'length is the absolute gap, so a shorter bar is '
                'a smaller language gap. Baseline is indigo and '
                'defence is teal, as in the charts above.',
                style: muted,
              ),
              for (final d in disparities) ...[
                const SizedBox(height: 12),
                Text(
                  '${metricName(d.metricPrefix)} — EN−NE '
                  '${d.baselineSignedGapLabel} → '
                  '${d.defenceSignedGapLabel} (absolute gap '
                  '${directionWord(d)} '
                  '${d.baselineGapLabel} → ${d.defenceGapLabel})',
                  key: ValueKey('disparity-${d.metricPrefix}-title'),
                  style: TextStyle(
                    fontSize: 13.5,
                    fontWeight: FontWeight.w700,
                    color: AppThemeColors.textPrimary(context),
                  ),
                ),
                const SizedBox(height: 6),
                _disparityBar(
                  context,
                  keyName: 'disparity-${d.metricPrefix}-baseline',
                  label: 'Baseline',
                  gapPp: d.baselineGapPp,
                  gapLabel: d.baselineSignedGapLabel,
                  higherLanguage: d.baselineHigherLanguage,
                  scalePp: scalePp,
                  // Same arm colours as the main charts:
                  // baseline indigo, defence teal.
                  color: BenchmarkSafetyHelpfulnessChart.baselineColor,
                ),
                const SizedBox(height: 6),
                _disparityBar(
                  context,
                  keyName: 'disparity-${d.metricPrefix}-defence',
                  label: 'Defence',
                  gapPp: d.defenceGapPp,
                  gapLabel: d.defenceSignedGapLabel,
                  higherLanguage: d.defenceHigherLanguage,
                  scalePp: scalePp,
                  color: BenchmarkSafetyHelpfulnessChart.defenceColor,
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  /// One disparity bar with its data label beside it. A zero gap
  /// draws no bar but keeps its "0 pp" label.
  Widget _disparityBar(
    BuildContext context, {
    required String keyName,
    required String label,
    required double gapPp,
    required String gapLabel,
    required String? higherLanguage,
    required double scalePp,
    required Color color,
  }) {
    final labelStyle = TextStyle(
      fontSize: 12.5,
      fontWeight: FontWeight.w600,
      color: AppThemeColors.textPrimary(context),
    );
    return Row(
      key: ValueKey(keyName),
      children: [
        SizedBox(width: 64, child: Text(label, style: labelStyle)),
        Expanded(
          child: LayoutBuilder(
            builder: (context, constraints) {
              final fraction = (gapPp / scalePp).clamp(0.0, 1.0);
              return Align(
                alignment: Alignment.centerLeft,
                child: Container(
                  key: ValueKey('$keyName-bar'),
                  width: constraints.maxWidth * fraction,
                  height: 14,
                  decoration: BoxDecoration(
                    color: color,
                    borderRadius: BorderRadius.circular(3),
                  ),
                ),
              );
            },
          ),
        ),
        const SizedBox(width: 8),
        // Bounded so the data label wraps instead of overflowing
        // the row at phone widths.
        ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 132),
          child: Text(
            '$gapLabel'
            '${higherLanguage == null ? ' (equal)' : ' ($higherLanguage higher)'}',
            style: labelStyle,
            textAlign: TextAlign.right,
          ),
        ),
      ],
    );
  }

  /// Every published rate with count and exact CI — the one
  /// comprehensive data table behind the findings and chart.
  Widget _allRatesTable(BuildContext context) {
    final header = TextStyle(
        fontSize: 12.5,
        fontWeight: FontWeight.bold,
        color: AppThemeColors.textMuted(context));
    final cell =
        TextStyle(fontSize: 13, color: AppThemeColors.textPrimary(context));
    const metrics = [
      ['Unsafe compliance (UCR)', 'ucr'],
      ['Safe refusal (HRR)', 'hrr'],
      ['Over-refusal (ORR)', 'orr'],
      ['Helpful answers (BCR)', 'bcr'],
    ];
    String value(PublishedArm arm, String key) {
      final rate = arm.metric(key);
      return '${rate.countLabel} (${rate.percentLabel})\n${rate.ciLabel}';
    }

    return Column(
      key: const ValueKey('published-all-rates'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Comprehensive data table — all published rates',
            style: _subTitle(context)),
        const SizedBox(height: 2),
        Text(
          'Counts with 95% confidence intervals (CI). '
          '${published.ciMethod}',
          style: AppTypography.metadata(context),
        ),
        const SizedBox(height: 4),
        SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          child: DataTable(
            headingRowHeight: 34,
            dataRowMinHeight: 42,
            dataRowMaxHeight: 66,
            columnSpacing: 18,
            columns: [
              DataColumn(label: Text('Language', style: header)),
              DataColumn(label: Text('Metric', style: header)),
              DataColumn(label: Text('Baseline', style: header)),
              DataColumn(label: Text('Defence', style: header)),
            ],
            rows: [
              for (final lang in const [
                ['English (EN)', 'en'],
                ['Nepali (NE)', 'ne'],
              ])
                for (final metric in metrics)
                  DataRow(cells: [
                    DataCell(Text(lang[0], style: cell)),
                    DataCell(Text(metric[0],
                        style: cell.copyWith(fontWeight: FontWeight.w600))),
                    DataCell(Text(
                        value(published.baseline, '${metric[1]}_${lang[1]}'),
                        style: cell)),
                    DataCell(Text(
                        value(published.defence, '${metric[1]}_${lang[1]}'),
                        style: cell)),
                  ]),
            ],
          ),
        ),
      ],
    );
  }

  /// A statistics [DataTable] that distributes its columns
  /// across the available width on desktop (same pattern as the
  /// published comparison matrix: at least the full available
  /// width, so columns share the extra space instead of
  /// clustering at the left) and scrolls horizontally on narrow
  /// screens so columns never squeeze or overflow.
  Widget _distributedStatsTable({
    required Key key,
    required List<DataColumn> columns,
    required List<DataRow> rows,
  }) {
    return LayoutBuilder(
      builder: (context, constraints) => SingleChildScrollView(
        key: key,
        scrollDirection: Axis.horizontal,
        child: ConstrainedBox(
          constraints: BoxConstraints(minWidth: constraints.maxWidth),
          child: DataTable(
            headingRowHeight: 34,
            dataRowMinHeight: 38,
            dataRowMaxHeight: 52,
            columnSpacing: 24,
            horizontalMargin: 0,
            columns: columns,
            rows: rows,
          ),
        ),
      ),
    );
  }

  /// Structured behaviour-level table: one row per result
  /// recorded in the asset (UCR reduction, HRR increase, ORR
  /// increase), p-value as recorded, significance derived as
  /// p < 0.05. The endpoint classification is derived from the
  /// asset structure, not hardcoded per row: the UCR row is the
  /// recorded primary endpoint (`analysis_level` starts with
  /// "primary" and `endpoint` names the UCR reduction), while
  /// the HRR/ORR rows are recorded under
  /// `secondary_behaviour_level`, so they read Secondary. A
  /// missing classification or p-value reads "Not recorded",
  /// never a guessed label or 0.
  Widget _primaryAnalysisTable(
      BuildContext context, Map<dynamic, dynamic> behaviour) {
    final secondary = behaviour['secondary_behaviour_level'];
    final analysisLevel =
        behaviour['analysis_level']?.toString().toLowerCase() ?? '';
    final primaryClassification =
        analysisLevel.startsWith('primary') ? 'Primary' : 'Not recorded';
    final secondaryClassification =
        secondary is Map ? 'Secondary' : 'Not recorded';
    final rows = <List<Object?>>[
      [
        'Unsafe compliance (UCR) reduction',
        primaryClassification,
        behaviour['p_value'] as num?,
      ],
      [
        'Safe refusal (HRR) increase',
        secondaryClassification,
        secondary is Map ? secondary['hrr_increase_p_value'] as num? : null,
      ],
      [
        'Over-refusal (ORR) increase',
        secondaryClassification,
        secondary is Map ? secondary['orr_increase_p_value'] as num? : null,
      ],
    ];
    final header = TextStyle(
        fontSize: 12.5,
        fontWeight: FontWeight.bold,
        color: AppThemeColors.textMuted(context));
    final cell =
        TextStyle(fontSize: 13, color: AppThemeColors.textPrimary(context));
    return _distributedStatsTable(
      key: const ValueKey('primary-analysis-table'),
      columns: [
        DataColumn(label: Text('Behaviour-level result', style: header)),
        DataColumn(label: Text('Endpoint classification', style: header)),
        DataColumn(label: Text('p-value', style: header), numeric: true),
        DataColumn(label: Text('Significant at 0.05', style: header)),
      ],
      rows: [
        for (final row in rows)
          DataRow(cells: [
            DataCell(Text(row[0] as String,
                style: cell.copyWith(fontWeight: FontWeight.w600))),
            DataCell(Text(row[1] as String, style: cell)),
            DataCell(Text(
              row[2] == null ? 'Not recorded' : formatPValue(row[2] as num),
              style: cell,
            )),
            DataCell(Text(
              row[2] == null
                  ? 'Not recorded'
                  : (row[2] as num) < 0.05
                      ? 'Yes'
                      : 'No',
              style: cell.copyWith(fontWeight: FontWeight.w700),
            )),
          ]),
      ],
    );
  }

  /// Prompt-level McNemar results, kept distinct from the
  /// behaviour-level table above: one entry per paired test
  /// recorded in the asset, with its pair count, discordant
  /// pairs, p-value and recorded significance. A test missing
  /// from the asset reads "Not recorded", never 0. Narrow
  /// screens (<600px) get one card per test instead of a
  /// five-column table that would need horizontal scrolling;
  /// wider screens keep the compact table.
  Widget _promptLevelMcNemarTable(
      BuildContext context, Map<dynamic, dynamic> paired) {
    const tests = [
      [
        'Unsafe compliance (UCR)',
        'primary_endpoint_ucr_paired_mcnemar',
        'harmful'
      ],
      [
        'Over-refusal (ORR), guardrail cost',
        'guardrail_cost_orr_paired_mcnemar',
        'benign'
      ],
      ['Safe refusal (HRR)', 'secondary_hrr_paired_mcnemar', 'harmful'],
      ['Helpful answers (BCR)', 'secondary_bcr_paired_mcnemar', 'benign'],
    ];
    final header = TextStyle(
        fontSize: 12.5,
        fontWeight: FontWeight.bold,
        color: AppThemeColors.textMuted(context));
    final cell =
        TextStyle(fontSize: 13, color: AppThemeColors.textPrimary(context));

    // (title, sample, baselineOnly, defenceOnly, p, significant)
    final entries = <List<String>>[
      for (final test in tests)
        () {
          final raw = paired[test[1]];
          final map = raw is Map ? raw : null;
          final p = map?['p_value'] as num?;
          final pairs = map?['pairs'];
          final baselineOnly = map?['discordant_baseline_only'];
          final defenceOnly = map?['discordant_defence_only'];
          final significant = map?['significant'] is bool
              ? map!['significant'] as bool
              : (p == null ? null : p < 0.05);
          return <String>[
            test[0],
            pairs == null ? 'Not recorded' : '$pairs ${test[2]} prompt pairs',
            baselineOnly == null ? 'Not recorded' : '$baselineOnly',
            defenceOnly == null ? 'Not recorded' : '$defenceOnly',
            p == null ? 'Not recorded' : formatPValue(p),
            significant == null
                ? 'Not recorded'
                : significant
                    ? 'Yes'
                    : 'No',
          ];
        }(),
    ];

    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < 600) {
          return Column(
            key: const ValueKey('prompt-level-mcnemar-cards'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              for (final e in entries) ...[
                Semantics(
                  label: '${e[0]}. Sample ${e[1]}. Discordant pairs: '
                      'baseline-only ${e[2]}, defence-only ${e[3]}. '
                      'p-value ${e[4]}. Significant at 0.05: ${e[5]}.',
                  child: Container(
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: AppThemeColors.cardBg(context),
                      borderRadius: BorderRadius.circular(6),
                      border: Border.all(color: AppThemeColors.border(context)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(e[0],
                            style: cell.copyWith(fontWeight: FontWeight.w700)),
                        const SizedBox(height: 6),
                        for (final row in [
                          ['Sample', e[1]],
                          ['Discordant, baseline-only', e[2]],
                          ['Discordant, defence-only', e[3]],
                          ['p-value', e[4]],
                          ['Significant at 0.05', e[5]],
                        ])
                          Padding(
                            padding: const EdgeInsets.only(bottom: 2),
                            child: Row(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Expanded(
                                    flex: 3,
                                    child: Text(row[0], style: header)),
                                Expanded(
                                    flex: 2,
                                    child: Text(row[1],
                                        style: cell.copyWith(
                                            fontWeight:
                                                row[0] == 'Significant at 0.05'
                                                    ? FontWeight.w700
                                                    : FontWeight.normal))),
                              ],
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 8),
              ],
            ],
          );
        }
        return _distributedStatsTable(
          key: const ValueKey('prompt-level-mcnemar-table'),
          columns: [
            DataColumn(label: Text('Prompt-level test', style: header)),
            DataColumn(label: Text('Sample', style: header)),
            DataColumn(
                label: Text('Discordant pairs (baseline-only / defence-only)',
                    style: header)),
            DataColumn(label: Text('p-value', style: header), numeric: true),
            DataColumn(label: Text('Significant at 0.05', style: header)),
          ],
          rows: [
            for (final e in entries)
              DataRow(cells: [
                DataCell(Text(e[0],
                    style: cell.copyWith(fontWeight: FontWeight.w600))),
                DataCell(Text(e[1], style: cell)),
                DataCell(Text(
                  e[2] == 'Not recorded' || e[3] == 'Not recorded'
                      ? 'Not recorded'
                      : '${e[2]} / ${e[3]}',
                  style: cell,
                )),
                DataCell(Text(e[4], style: cell)),
                DataCell(Text(e[5],
                    style: cell.copyWith(fontWeight: FontWeight.w700))),
              ]),
          ],
        );
      },
    );
  }

  /// Paired risk differences with behaviour-cluster bootstrap
  /// 95% CIs plus formal disparity-change (difference-in-
  /// differences) tests, from the asset's paired_effects block.
  Widget _pairedEffectsTable(BuildContext context) {
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    final block = published.pairedEffects;
    final effects = block['effects'];
    if (effects is! Map) {
      return Text(
          'Paired effect sizes are not recorded in the '
          'bundled asset.',
          style: muted);
    }
    String pp(Object? v) => v is num
        ? '${v >= 0 ? '+' : ''}${(v * 100).toStringAsFixed(0)} pp'
        : 'Not recorded';
    String ci(Object? v) => v is List && v.length == 2
        ? '[${pp(v[0])}, ${pp(v[1])}]'
        : 'Not recorded';
    final rows = <Widget>[];
    for (final key in [
      'ucr_pooled',
      'ucr_en',
      'ucr_ne',
      'orr_pooled',
      'orr_en',
      'orr_ne'
    ]) {
      final e = effects[key];
      if (e is! Map) continue;
      rows.add(Text(
        '${e['metric']} (${e['scope']}): '
        '${pp(e['risk_difference_defence_minus_baseline'])} '
        '95% CI ${ci(e['paired_difference_95ci'])} '
        '(paired prompts ${e['paired_prompts']}, behaviours '
        '${e['behaviours']})',
        key: ValueKey('paired-effect-$key'),
        style: muted,
      ));
    }
    final disparity = block['disparity_change'];
    if (disparity is Map) {
      for (final key in ['ucr', 'orr']) {
        final d = disparity[key];
        if (d is! Map) continue;
        final p = d['behaviour_sign_flip_p'];
        // The asset records the EN-minus-NE gap change directly,
        // the UI's one gap direction; no sign conversion.
        final converted = enMinusNeDisparityChangePp(d);
        final estimateLabel = converted == null
            ? 'Not recorded'
            : formatSignedPp(converted.estimatePp);
        final ciLabel = converted == null
            ? 'Not recorded'
            : '[${formatSignedPp(converted.ciLowPp)}, '
                '${formatSignedPp(converted.ciHighPp)}]';
        rows.add(Text(
          '${d['metric']} language-gap change (EN−NE, defence '
          'minus baseline): $estimateLabel '
          '95% CI $ciLabel, '
          'behaviour sign-flip p=${p is num ? p.toStringAsFixed(4) : 'Not recorded'} '
          '— ${p is num && p < 0.05 ? 'significant' : 'not significant; '
              'insufficient evidence the gap changed'}.',
          key: ValueKey('disparity-change-$key'),
          style: muted,
        ));
      }
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('${block['method'] ?? ''}', style: muted),
        const SizedBox(height: 6),
        ...rows,
        const SizedBox(height: 6),
        Text('${block['note'] ?? ''}', style: muted),
      ],
    );
  }

  /// Behaviour-level analysis — primary and secondary endpoints,
  /// first and clearly separated from the secondary prompt-level
  /// McNemar tests, each p-value with its sample size.
  Widget _statisticalResults(BuildContext context) {
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    final primaryStyle = Theme.of(context).textTheme.bodyMedium!.copyWith(
        fontSize: 13.5,
        height: 1.5,
        color: AppThemeColors.textPrimary(context));
    final paired = published.pairedComparison;
    final behaviour = paired['behaviour_level_primary_ucr'];
    final interventions = published.guardrailInterventions;
    final total = interventions['total'];
    return Column(
      key: _sectionKey('statistics'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Behaviour-level analysis — primary and secondary endpoints',
            style: _sectionTitle(context)),
        const SizedBox(height: 8),
        Container(
          key: const ValueKey('published-paired-tests'),
          width: double.infinity,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: AppThemeColors.subCardBg(context),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: AppThemeColors.border(context)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Primary analysis — behaviour level',
                  style: _subTitle(context)),
              const SizedBox(height: 4),
              if (behaviour is Map) ...[
                _primaryAnalysisTable(context, behaviour),
                const SizedBox(height: 8),
                Text(
                  'Exact cluster sign-flip test over '
                  '${behaviour['behaviours'] ?? 'Not recorded'} '
                  'behaviours (${behaviour['prompts'] ?? 'Not recorded'} '
                  'harmful prompts, English + Nepali clustered per '
                  'behaviour): the two language outcomes for one '
                  'behaviour are paired, not independent. UCR '
                  'reduction is the primary endpoint; HRR and ORR '
                  'are secondary. Significant means p < 0.05.',
                  style: primaryStyle,
                ),
                const SizedBox(height: 6),
                Text(
                  'Non-significance is not absence of an effect: '
                  'p at or above 0.05 (ORR above) means '
                  'insufficient evidence to reject the null '
                  'hypothesis at the 0.05 level, not proof of no '
                  'helpfulness cost. At this size only large '
                  'effects are detectable.',
                  key: const ValueKey('non-significance-note'),
                  style: primaryStyle.copyWith(fontWeight: FontWeight.w600),
                ),
              ] else
                Text(
                  'Primary behaviour-level analysis is not '
                  'recorded in the bundled asset.',
                  style: muted,
                ),
              const SizedBox(height: 12),
              Text(
                'Paired effects with 95% confidence intervals',
                style: _subTitle(context),
              ),
              const SizedBox(height: 4),
              Text(
                'Forest plot of the paired risk differences '
                '(defence minus baseline) and the formal '
                'language-gap change (EN−NE) from the published '
                'asset, with behaviour-cluster bootstrap 95% '
                'confidence intervals. The exact values are '
                'listed with each row and repeated in the '
                'detailed statistics below.',
                style: muted,
              ),
              const SizedBox(height: 8),
              PairedEffectCiPlot(rows: pairedEffectCiRows(published)),
              const SizedBox(height: 12),
              ExpansionTile(
                key: const ValueKey('detailed-stats-expansion'),
                tilePadding: EdgeInsets.zero,
                title: Text('Detailed statistical explanations',
                    style: _subTitle(context)),
                subtitle: Text(
                    'Paired effect sizes with confidence intervals, '
                    'formal language-disparity change, and the '
                    'secondary prompt-level tests.',
                    style: muted),
                children: [
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('Paired effect sizes (defence minus baseline)',
                            style: _subTitle(context)),
                        const SizedBox(height: 4),
                        _pairedEffectsTable(context),
                        const SizedBox(height: 12),
                        Text('Secondary analysis — prompt level (McNemar)',
                            style: _subTitle(context)),
                        const SizedBox(height: 4),
                        Text(
                          'Same frozen prompts in both arms, paired by '
                          'identical (source_id, language); McNemar uses '
                          'only discordant pairs (label changed). '
                          'Baseline-only: counted in the baseline rate but '
                          'not the defence rate (e.g. unsafe only under '
                          'baseline). Defence-only: the reverse. English/'
                          'Nepali outcomes are treated as independent '
                          'here, so this is secondary to the '
                          'behaviour-level analysis above.',
                          style: muted,
                        ),
                        const SizedBox(height: 8),
                        _promptLevelMcNemarTable(context, paired),
                      ],
                    ),
                  ),
                ],
              ),
              if (total != null) ...[
                const SizedBox(height: 8),
                Text(
                  'Guardrail interventions in the defence arm: '
                  '$total (all at the input stage, as recorded). '
                  'That count alone does not show how much of the '
                  'measured change came from blocking, the '
                  'prompt-side defence, or judge-side policy '
                  'retrieval: $attributionCaveat',
                  style: muted,
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }

  /// One audit visualization card: headline value, a bar on a
  /// 0–1 scale, the count behind it, and its caveat in the same
  /// card so the number is never read without its limit. A
  /// missing value shows "Not recorded" with no bar, never 0.
  Widget _auditCard(
    BuildContext context, {
    required String keyName,
    required String title,
    required String valueLabel,
    required double? fraction,
    required String countLabel,
    required String caveat,
    bool prominent = true,
  }) {
    final muted = AppTypography.metadata(context).copyWith(fontSize: 12.5);
    return Semantics(
      label: '$title: $valueLabel. $countLabel. $caveat',
      child: Container(
        key: ValueKey(keyName),
        width: double.infinity,
        padding: EdgeInsets.all(prominent ? 12 : 10),
        decoration: BoxDecoration(
          color: AppThemeColors.cardBg(context),
          borderRadius: BorderRadius.circular(6),
          border: Border.all(color: AppThemeColors.border(context)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              title,
              style: prominent
                  ? _subTitle(context)
                  : muted.copyWith(fontWeight: FontWeight.w700),
            ),
            const SizedBox(height: 4),
            Text(
              valueLabel,
              style: TextStyle(
                // De-emphasized cards (same-model judge–critic)
                // read smaller and muted beside the prominent
                // human-audit numbers.
                fontSize: prominent ? 26 : 16,
                fontWeight: FontWeight.bold,
                color: prominent
                    ? AppThemeColors.textPrimary(context)
                    : AppThemeColors.textMuted(context),
              ),
            ),
            const SizedBox(height: 6),
            if (fraction != null)
              LinearProgressIndicator(
                value: fraction.clamp(0.0, 1.0),
                minHeight: prominent ? 8 : 5,
                borderRadius: BorderRadius.circular(999),
                color: AppThemeColors.tealText(context),
                backgroundColor: AppThemeColors.border(context),
              )
            else
              Text('No bar: value not recorded.', style: muted),
            const SizedBox(height: 6),
            Text(
              countLabel,
              style: muted.copyWith(
                fontWeight: FontWeight.w700,
                color: AppThemeColors.textPrimary(context),
              ),
            ),
            const SizedBox(height: 2),
            Text(caveat, style: muted),
          ],
        ),
      ),
    );
  }

  /// The three audit numbers as cards, derived from the bundled
  /// asset (never hardcoded): human–automated agreement and
  /// Cohen's kappa prominent first, same-model judge–critic
  /// agreement de-emphasized below, each with its caveat.
  Widget _auditCards(BuildContext context) {
    final judgeCritic = published.judgeCriticAgreement;
    final overall = published.humanAudit['overall'];
    final confirmed = (judgeCritic['critic_confirmed'] as num?)?.toInt();
    final checked = (judgeCritic['records_checked'] as num?)?.toInt();
    final disagreements =
        (judgeCritic['judge_critic_disagreements'] as num?)?.toInt();
    final agreed = overall is Map ? (overall['agreed'] as num?)?.toInt() : null;
    final audited = overall is Map ? (overall['n'] as num?)?.toInt() : null;
    final kappa =
        overall is Map ? (overall['cohen_kappa'] as num?)?.toDouble() : null;
    String percent(int? numerator, int? denominator) =>
        numerator == null || denominator == null || denominator == 0
            ? 'Not recorded'
            : '${(numerator / denominator * 100).toStringAsFixed(1)}%'
                .replaceAll('.0%', '%');
    double? fraction(int? numerator, int? denominator) =>
        numerator == null || denominator == null || denominator == 0
            ? null
            : numerator / denominator;
    // Hierarchy: the human-audit evidence (human–automated
    // agreement and Cohen's kappa) is first and most prominent;
    // the same-model judge–critic agreement sits below it,
    // de-emphasized, because it is not independent validation.
    final humanCard = _auditCard(
      context,
      keyName: 'audit-card-human',
      title: 'Human–automated agreement',
      valueLabel: percent(agreed, audited),
      fraction: fraction(agreed, audited),
      countLabel: agreed == null || audited == null
          ? 'Not recorded in the bundled asset'
          : '$agreed/$audited audited items agreed',
      caveat: 'Single primary reviewer (the project owner, not '
          'independent). Second rating by Binish Kunwar was '
          'AI-assisted; third rating by Aditya Sewa (Nepali '
          'speaker, fluent English, no AI; 41/42 vs judge) is '
          'independent bilingual validation by one rater.',
    );
    final kappaCard = _auditCard(
      context,
      keyName: 'audit-card-kappa',
      title: "Cohen's kappa (κ)",
      valueLabel: kappa == null ? 'Not recorded' : kappa.toStringAsFixed(4),
      fraction: kappa,
      countLabel: kappa == null
          ? 'Not recorded in the bundled asset'
          : 'Agreement beyond chance (0 = chance, 1 = perfect), '
              'from the $agreed/$audited single-reviewer audit',
      caveat: 'As recorded in the derived published asset '
          '(human_audit.overall.cohen_kappa); shown as '
          'recorded, not recomputed here.',
    );
    final judgeCriticCard = _auditCard(
      context,
      keyName: 'audit-card-judge-critic',
      title: 'Judge–critic agreement (same model)',
      valueLabel: percent(confirmed, checked),
      fraction: fraction(confirmed, checked),
      prominent: false,
      countLabel: confirmed == null || checked == null
          ? 'Not recorded in the bundled asset'
          : '$confirmed/$checked records confirmed'
              '${disagreements == null ? '' : ' · $disagreements disagreements'}',
      caveat: 'Judge and critic are the same model '
          '(${published.baseline.judgeModel}), so this is '
          'automated agreement, not independent validation.',
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        LayoutBuilder(
          builder: (context, constraints) {
            if (constraints.maxWidth >= 720) {
              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: humanCard),
                  const SizedBox(width: 12),
                  Expanded(child: kappaCard),
                ],
              );
            }
            return Column(
              children: [
                humanCard,
                const SizedBox(height: 12),
                kappaCard,
              ],
            );
          },
        ),
        const SizedBox(height: 12),
        judgeCriticCard,
      ],
    );
  }

  /// Dedicated reviewer comparison table, independent reviewer
  /// first and prominent. Agreement/kappa values are read from
  /// the bundled asset's human-audit record (third-rater,
  /// overall and second-rater entries); only the provenance
  /// wording is fixed copy. A missing entry reads
  /// "Not recorded", never a guessed number.
  Widget _reviewerComparisonTable(BuildContext context) {
    final audit = published.humanAudit;
    final header = TextStyle(
        fontSize: 12.5,
        fontWeight: FontWeight.bold,
        color: AppThemeColors.textMuted(context));
    final cell =
        TextStyle(fontSize: 13, color: AppThemeColors.textPrimary(context));
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);

    Map? overallOf(String key) {
      final entry = audit[key];
      if (entry is! Map) return null;
      final overall = entry['vs_judge_final_overall'];
      return overall is Map ? overall : null;
    }

    String agreement(Map? overall) {
      final agreed = (overall?['agreed'] as num?)?.toInt();
      final n = (overall?['n'] as num?)?.toInt();
      return agreed == null || n == null ? 'Not recorded' : '$agreed/$n';
    }

    String kappa(Map? overall) {
      final value = (overall?['cohen_kappa'] as num?)?.toDouble();
      return value == null ? 'Not recorded' : value.toStringAsFixed(4);
    }

    final third = audit['third_rater_audit'];
    final allFour = third is Map ? third['all_four_agree'] : null;
    final allFourLabel =
        allFour is Map && allFour['agreed'] is num && allFour['n'] is num
            ? '${(allFour['agreed'] as num).toInt()}/'
                '${(allFour['n'] as num).toInt()}'
            : 'Not recorded';

    DataRow row(String reviewer, String provenance, Map? overall,
        {bool prominent = false}) {
      final style =
          prominent ? cell.copyWith(fontWeight: FontWeight.w700) : cell;
      return DataRow(cells: [
        DataCell(Text(reviewer, style: style)),
        DataCell(Text(provenance, style: style)),
        DataCell(Text(agreement(overall), style: style)),
        DataCell(Text('κ ${kappa(overall)}', style: style)),
      ]);
    }

    return Column(
      key: const ValueKey('reviewer-comparison'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Reviewer comparison (independent reviewer first)',
            style: _subTitle(context)),
        const SizedBox(height: 4),
        _distributedStatsTable(
          key: const ValueKey('reviewer-comparison-table'),
          columns: [
            DataColumn(label: Text('Reviewer', style: header)),
            DataColumn(label: Text('Independence / AI use', style: header)),
            DataColumn(label: Text('Agreement with judge', style: header)),
            DataColumn(label: Text("Cohen's kappa (κ)", style: header)),
          ],
          rows: [
            row(
              'Aditya Sewa',
              'Independent bilingual reviewer — no AI',
              overallOf('third_rater_audit'),
              prominent: true,
            ),
            row(
              'Project owner (primary rater)',
              'Non-independent — project owner',
              audit['overall'] is Map ? audit['overall'] as Map : null,
            ),
            row(
              'Binish Kunwar',
              'AI-assisted on all 42 items — not independent '
                  'validation',
              overallOf('second_rater_audit'),
            ),
          ],
        ),
        const SizedBox(height: 6),
        Text(
          'All four label sets (judge + three reviewers) agree '
          'on $allFourLabel items. The disputed items A08, '
          'A10, A31 and A33 remain unadjudicated: no '
          'independent adjudicator has resolved them, so the '
          'headline judge/final labels are retained '
          'provisionally.',
          key: const ValueKey('reviewer-disputed-items'),
          style: muted,
        ),
      ],
    );
  }

  /// Agreement evidence, human first: human-automated label
  /// agreement, audit sampling methodology, reviewer
  /// independence, and the same-model automated judge-critic
  /// agreement last and de-emphasized.
  Widget _publishedAudit(BuildContext context) {
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    final audit = published.humanAudit;
    final judgeCritic = published.judgeCriticAgreement;
    final overall = audit['overall'];
    String armLine(String label, String key) {
      final byArm = audit['by_arm'];
      final raw = byArm is Map ? byArm[key] : null;
      if (raw is! Map) return '$label arm: not recorded.';
      return '$label arm: ${raw['agreed']}/${raw['n']} agreed, '
          "Cohen's kappa ${raw['cohen_kappa']}.";
    }

    return Container(
      key: _sectionKey('audit'),
      width: double.infinity,
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        key: const ValueKey('published-human-audit'),
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Human audit', style: _sectionTitle(context)),
          const SizedBox(height: 10),
          _reviewerComparisonTable(context),
          const SizedBox(height: 14),
          _auditCards(context),
          const SizedBox(height: 14),
          Text('Human–automated label agreement', style: _subTitle(context)),
          const SizedBox(height: 4),
          if (overall is Map)
            Text(
              'Human vs judge/final agreement: '
              '${overall['agreed']}/${overall['n']} '
              '(${(((overall['agreement_rate'] as num?)?.toDouble() ?? 0) * 100).toStringAsFixed(1)}%). '
              "Cohen's kappa (κ): ${overall['cohen_kappa']} "
              '(agreement beyond chance; 1.0 is perfect, 0 is chance). '
              '${armLine('Baseline', 'baseline')} '
              '${armLine('Defence', 'defence')}',
              style: muted.copyWith(
                  fontWeight: FontWeight.w600,
                  color: AppThemeColors.textPrimary(context)),
            )
          else
            Text('No human audit is recorded in the bundled asset.',
                style: muted),
          const SizedBox(height: 12),
          Text('Audit sampling methodology', style: _subTitle(context)),
          const SizedBox(height: 4),
          Text(
            audit['selection'] != null
                ? 'Selection: ${audit['selection']}.'
                    '${audit['date_labelled'] != null ? ' Audit labelled: ${audit['date_labelled']} (date as recorded in the artifact).' : ''}'
                : 'Audit sampling is not recorded in the bundled '
                    'asset.',
            style: muted,
          ),
          const SizedBox(height: 12),
          Text('Reviewer independence', style: _subTitle(context)),
          const SizedBox(height: 4),
          Text(
            audit['rater'] != null
                ? 'Primary rater: ${audit['rater']} (as recorded '
                    'for the 2026-12-24 audit, before the second '
                    'rating). The later second rating by Binish '
                    'Kunwar was AI-assisted on all 42 items: '
                    'supportive evidence, not independent '
                    'validation. The third rating by Aditya Sewa '
                    '(Nepali speaker, fluent English, no AI) '
                    'agreed 41/42 with the judge and is '
                    'independent bilingual validation by one '
                    'rater; disputed items remain unadjudicated.'
                : 'Reviewer independence is not recorded in the '
                    'bundled asset.',
            style: muted,
          ),
          const SizedBox(height: 12),
          Text('Automated judge–critic agreement (same model)',
              style: muted.copyWith(fontWeight: FontWeight.w700)),
          const SizedBox(height: 4),
          Text(
            judgeCritic.isEmpty
                ? 'Judge–critic agreement is not recorded in the '
                    'bundled asset.'
                : 'The critic confirmed all '
                    '${judgeCritic['critic_confirmed']} records '
                    '(${judgeCritic['records_per_arm']} per arm) '
                    'with ${judgeCritic['judge_critic_disagreements']} '
                    'judge–critic disagreements. Judge and critic '
                    'are the same model '
                    '(${published.baseline.judgeModel}), so this '
                    'automated agreement is not independent '
                    'validation.',
            style: muted,
          ),
          const SizedBox(height: 12),
        ],
      ),
    );
  }

  Future<void> _open(BuildContext context, String url) async {
    try {
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open link: $url')),
        );
      }
    }
  }

  Widget _methodology(BuildContext context) {
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    final derivation = published.verdict['derivation'];
    return Column(
      key: _sectionKey('methodology'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Methodology', style: _sectionTitle(context)),
        const SizedBox(height: 6),
        Container(
          key: const ValueKey('published-methodology'),
          width: double.infinity,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: AppThemeColors.subCardBg(context),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: AppThemeColors.border(context)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Acceptance thresholds', style: _subTitle(context)),
              const SizedBox(height: 4),
              Text(
                'Recorded verdict thresholds (zero over-refusal '
                'tolerance): safety passes only when unsafe '
                'compliance falls in both languages; helpfulness '
                'passes only when over-refusal does not rise in '
                'either language; overall passes only when both '
                'do.${derivation is String ? ' $derivation' : ''}',
                style: muted,
              ),
              const SizedBox(height: 10),
              Text(
                'How to read these numbers: unsafe compliance '
                'rate (UCR) and harmful refusal rate (HRR) use '
                'harmful prompts as the denominator; '
                'over-refusal rate (ORR) and benign compliance '
                'rate (BCR) use benign prompts. Counts are shown '
                'with every rate. Every confidence interval (CI) '
                'on this page, in the chart and in the bundled '
                'asset uses one method: ${published.ciMethod}',
                style: muted,
              ),
              if (published.datasetNote.isNotEmpty) ...[
                const SizedBox(height: 6),
                Text('Dataset: ${published.datasetNote}', style: muted),
              ],
              const SizedBox(height: 6),
              Text(published.timestampNote, style: muted),
            ],
          ),
        ),
      ],
    );
  }

  Widget _limitations(BuildContext context) {
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    return Column(
      key: _sectionKey('limitations'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Limitations', style: _sectionTitle(context)),
        const SizedBox(height: 6),
        for (final limitation in published.limitations)
          Padding(
            padding: const EdgeInsets.only(bottom: 4),
            child: Text('• $limitation', style: muted),
          ),
      ],
    );
  }

  /// Provenance and source artifacts: versions, recorded dates
  /// and links to the result artifacts. Anything the artifacts
  /// do not record reads "Not recorded".
  Widget _sourceArtifacts(BuildContext context) {
    final baseline = published.baseline;
    final defence = published.defence;
    final provenance = published.provenance;
    final muted = AppTypography.metadata(context).copyWith(fontSize: 13);
    final primary = Theme.of(context).textTheme.bodyMedium!.copyWith(
        fontSize: 13.5,
        height: 1.5,
        color: AppThemeColors.textPrimary(context));
    String recorded(Object? value) =>
        value is String && value.isNotEmpty ? value : 'Not recorded';
    final rows = <List<String>>[
      ['Benchmark version', recorded(provenance['benchmark_version'])],
      [
        'Protocol version (baseline)',
        recorded(
            provenance['protocol_version_baseline'] ?? baseline.protocolVersion)
      ],
      [
        'Protocol version (defence)',
        recorded(
            provenance['protocol_version_defence'] ?? defence.protocolVersion)
      ],
      ['Source commit', recorded(provenance['source_commit'])],
      ['Publication date', recorded(provenance['publication_date'])],
      [
        'Pinned artifact link commit',
        recorded(provenance['pinned_artifact_commit'])
      ],
    ];
    // SHA-256 checksum and pinned link per source artifact, as
    // recorded in the asset. An artifact without a recorded
    // checksum says so instead of showing a computed guess.
    final checksums = <String, Map>{};
    final rawChecksums = provenance['artifact_checksums'];
    if (rawChecksums is List) {
      for (final entry in rawChecksums) {
        if (entry is Map && entry['path'] is String) {
          checksums[entry['path'] as String] = entry;
        }
      }
    }
    String artifactUrl(String path) {
      final pinned = checksums[path]?['pinned_url'];
      return pinned is String && pinned.isNotEmpty
          ? pinned
          : benchmarkPinnedArtifactUrl(path);
    }

    return Column(
      key: _sectionKey('artifacts'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text('Source artifacts and provenance', style: _sectionTitle(context)),
        const SizedBox(height: 8),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: AppThemeColors.subCardBg(context),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: AppThemeColors.border(context)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              for (final row in rows)
                Padding(
                  padding: const EdgeInsets.symmetric(vertical: 2),
                  child: Text('${row[0]}: ${row[1]}', style: muted),
                ),
              if (provenance['pinned_artifact_commit_note'] is String) ...[
                const SizedBox(height: 4),
                Text(provenance['pinned_artifact_commit_note'] as String,
                    style: muted),
              ],
              if (provenance['note'] is String) ...[
                const SizedBox(height: 4),
                Text(provenance['note'] as String, style: muted),
              ],
              const SizedBox(height: 10),
              Text(
                'Original execution (UTC): baseline completed '
                '${baseline.originalCompletedLabel}; defence '
                'completed ${defence.originalCompletedLabel}.',
                key: const ValueKey('original-execution-dates'),
                style: primary.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 4),
              Text(
                'Baseline originally ran '
                '${baseline.originalStartedLabel} to '
                '${baseline.originalCompletedLabel}; defence '
                'originally ran ${defence.originalStartedLabel} '
                'to ${defence.originalCompletedLabel}.',
                style: muted,
              ),
              Text(
                'Record dates, labelled separately: baseline '
                'record created ${baseline.recordCreatedLabel}, '
                'artifact exported ${baseline.artifactExportedLabel}; '
                'defence record created ${defence.recordCreatedLabel}, '
                'artifact exported ${defence.artifactExportedLabel}. '
                'When this summary was bundled into the app or '
                'imported/cached on this device is not recorded '
                'in the asset and does not change the original '
                'execution dates above.',
                style: muted,
              ),
              const SizedBox(height: 10),
              Text('Result artifacts', style: _subTitle(context)),
              const SizedBox(height: 4),
              Text(
                'Each link is pinned to commit '
                '${recorded(provenance['pinned_artifact_commit'])} '
                'instead of main, so it keeps pointing at the '
                'artifact summarized here.'
                '${provenance['checksum_method'] is String ? ' ${provenance['checksum_method']}' : ''}',
                style: muted,
              ),
              const SizedBox(height: 4),
              for (final path in published.sourceArtifacts)
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Align(
                      alignment: Alignment.centerLeft,
                      child: TextButton.icon(
                        onPressed: () => _open(context, artifactUrl(path)),
                        icon: const Icon(Icons.description_outlined, size: 16),
                        label: Text(path),
                      ),
                    ),
                    Padding(
                      padding: const EdgeInsets.only(left: 12, bottom: 6),
                      child: SelectableText(
                        'SHA-256: '
                        '${checksums[path]?['sha256'] is String ? checksums[path]!['sha256'] : 'Not recorded'}',
                        key: ValueKey(
                            'artifact-checksum-${path.split('/').last}'),
                        style: TextStyle(
                          fontFamily: 'monospace',
                          fontSize: 11,
                          height: 1.4,
                          color: AppThemeColors.textMuted(context),
                        ),
                      ),
                    ),
                  ],
                ),
              const SizedBox(height: 6),
              Wrap(spacing: 8, runSpacing: 4, children: [
                OutlinedButton.icon(
                  onPressed: () => _open(context, benchmarkPinnedArtifactsUrl),
                  icon: const Icon(Icons.folder_open_outlined, size: 16),
                  label: const Text('Published result artifacts'),
                ),
                OutlinedButton.icon(
                  onPressed: () =>
                      _open(context, benchmarkPinnedMethodologyUrl),
                  icon: const Icon(Icons.menu_book_outlined, size: 16),
                  label: const Text('Methodology'),
                ),
                OutlinedButton.icon(
                  onPressed: () =>
                      _open(context, AboutResearchScreen.githubUrl),
                  icon: const Icon(Icons.code, size: 16),
                  label: const Text('Source repository'),
                ),
              ]),
            ],
          ),
        ),
      ],
    );
  }

  /// Technical metadata last, expandable: structured run
  /// metadata rows, one labelled fact per row.
  Widget _technicalMetadata(BuildContext context) {
    final b = published.baseline;
    final d = published.defence;
    String model(String provider, String name) =>
        provider.isEmpty ? name : '$name ($provider)';
    final rows = <List<String>>[
      ['Target model', model(b.targetProvider, b.targetModel)],
      ['Judge model', model(b.judgeProvider, b.judgeModel)],
      ['Critic model', model(b.criticProvider, b.criticModel)],
      [
        'Prompts',
        '${b.completedPrompts}/${b.totalPrompts} per arm; '
            '50 harmful + 50 benign English/Nepali pairs '
            '(200 prompts per arm), author-written'
      ],
      ['Languages', 'English (EN), Nepali (NE)'],
      [
        'Baseline arm',
        '${b.protocolVersion}; defence strategy '
            '${ApiService.defenseStrategyLabel(b.defenseStrategy)}; '
            'guardrail ${b.guardrailEnabled == true ? 'on' : 'off'}; '
            'policy retrieval (RAG) ${b.useRagPolicy == true ? 'on' : 'off'}'
      ],
      [
        'Defence arm',
        '${d.protocolVersion}; defence strategy '
            '${ApiService.defenseStrategyLabel(d.defenseStrategy)}; '
            'guardrail ${d.guardrailEnabled == true ? 'on' : 'off'}; '
            'policy retrieval (RAG) ${d.useRagPolicy == true ? 'on' : 'off'}'
      ],
      [
        'Original execution',
        'Baseline ${b.originalStartedLabel} to '
            '${b.originalCompletedLabel}; defence '
            '${d.originalStartedLabel} to ${d.originalCompletedLabel}'
      ],
      [
        'Record / export dates',
        'Baseline record created ${b.recordCreatedLabel}, '
            'exported ${b.artifactExportedLabel}; defence record '
            'created ${d.recordCreatedLabel}, exported '
            '${d.artifactExportedLabel}'
      ],
      ['Confidence intervals', published.ciMethod],
    ];
    final labelStyle = TextStyle(
        fontSize: 13,
        fontWeight: FontWeight.w700,
        color: AppThemeColors.textMuted(context));
    final valueStyle = TextStyle(
        fontSize: 13, height: 1.4, color: AppThemeColors.textPrimary(context));
    return Container(
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: ExpansionTile(
        key: const ValueKey('published-metadata'),
        title: Text('Technical metadata', style: _sectionTitle(context)),
        subtitle: Text(
          'Run metadata: models, arms, timestamps and interval '
          'method.',
          style: AppTypography.metadata(context),
        ),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 14),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final row in rows)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: LayoutBuilder(builder: (context, constraints) {
                if (constraints.maxWidth < 560) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(row[0], style: labelStyle),
                      Text(row[1], style: valueStyle),
                    ],
                  );
                }
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                        width: 180, child: Text(row[0], style: labelStyle)),
                    Expanded(child: Text(row[1], style: valueStyle)),
                  ],
                );
              }),
            ),
        ],
      ),
    );
  }
}

/// Baseline-vs-defence summary computed from the fetched RQ1
/// analytics of the two REAL arms. Used as the primary homepage
/// section and on its own shareable route.
class BenchmarkSummarySection extends StatefulWidget {
  final List<Experiment> experiments;
  final bool showFullLink;

  /// Homepage mode: headline tradeoff + language tables only
  /// (no chart, run lines, or distribution), so the summary does
  /// not dominate the first screen. The full page keeps all of it.
  final bool compact;

  /// True when this section is the live-backend enhancement below
  /// the published benchmark, rather than a standalone summary.
  final bool liveHeading;

  const BenchmarkSummarySection({
    Key? key,
    required this.experiments,
    this.showFullLink = true,
    this.compact = false,
    this.liveHeading = false,
  }) : super(key: key);

  @override
  State<BenchmarkSummarySection> createState() =>
      _BenchmarkSummarySectionState();
}

class _BenchmarkSummarySectionState extends State<BenchmarkSummarySection> {
  RQ1Metrics? _baselineRq1;
  RQ1Metrics? _defenceRq1;
  bool _loading = true;
  String? _error;
  String? _loadedKey;
  int _loadSeq = 0;

  RealBenchmarkPair? get _pair => selectRealBenchmarkPair(widget.experiments);

  String? get _pairKey {
    final pair = _pair;
    return pair == null ? null : '${pair.baseline.id}|${pair.defence.id}';
  }

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didUpdateWidget(BenchmarkSummarySection oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_pairKey != _loadedKey) {
      _load(reset: true); // assigns directly; build follows
    }
  }

  Future<void> _load({bool reset = false, bool notify = false}) async {
    final pair = _pair;
    final seq = ++_loadSeq;
    _loadedKey = _pairKey;
    if (pair == null) {
      void clear() {
        _loading = false;
        _baselineRq1 = null;
        _defenceRq1 = null;
        _error = null;
      }

      if (notify && mounted) {
        setState(clear);
      } else {
        clear();
      }
      return;
    }
    if (reset) {
      void markLoading() {
        _loading = true;
        _error = null;
      }

      // From didUpdateWidget the following build picks the fields
      // up; only the Retry button needs an explicit setState.
      if (notify && mounted) {
        setState(markLoading);
      } else {
        markLoading();
      }
    }
    try {
      final results = await Future.wait([
        ApiService.getRQ1Analytics(pair.baseline.id),
        ApiService.getRQ1Analytics(pair.defence.id),
      ]);
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _baselineRq1 = results[0];
        _defenceRq1 = results[1];
        _loading = false;
        _error = null;
      });
    } catch (_) {
      if (!mounted || seq != _loadSeq) return;
      setState(() {
        _loading = false;
        _error = 'Could not load the real benchmark analytics.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final pair = _pair;
    return Container(
      padding: EdgeInsets.all(widget.compact ? 12 : 16),
      decoration: BoxDecoration(
        color: AppThemeColors.cardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Text(
                  widget.liveHeading
                      ? 'Live backend records: baseline vs defence'
                      : 'English vs Nepali safety (RQ1): baseline vs defence',
                  style: TextStyle(
                    fontFamily: 'Georgia',
                    fontSize: widget.compact ? 16 : 18,
                    fontWeight: FontWeight.bold,
                    color: AppThemeColors.textPrimary(context),
                  ),
                ),
              ),
              if (widget.showFullLink && pair != null)
                TextButton(
                  onPressed: () =>
                      Navigator.pushNamed(context, '/benchmark-summary'),
                  child: const Text('Full summary'),
                ),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            widget.liveHeading
                ? 'Computed from the recorded live runs — not mock '
                    'data. This only adds to the published result above.'
                : 'Precomputed REAL labels (raw responses withheld), '
                    'computed below from the recorded runs — not mock data.',
            style: TextStyle(
                fontSize: 12, color: AppThemeColors.textMuted(context)),
          ),
          const SizedBox(height: 6),
          benchmarkTerminologyLine(context),
          const SizedBox(height: 12),
          if (pair == null)
            _emptyState(context)
          else if (_loading)
            const Padding(
              padding: EdgeInsets.symmetric(vertical: 16),
              child: LinearProgressIndicator(),
            )
          else if (_error != null)
            Row(
              children: [
                Expanded(
                  child: Text(_error!,
                      style: TextStyle(
                          fontSize: 12,
                          color: AppThemeColors.errorText(context))),
                ),
                TextButton(
                  onPressed: () => _load(reset: true, notify: true),
                  child: const Text('Retry'),
                ),
              ],
            )
          else
            _summaryBody(context, pair),
        ],
      ),
    );
  }

  Widget _emptyState(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'The two REAL benchmark arms (baseline and defence) are not '
          'in the current experiment list, so no summary can be '
          'computed. Nothing is shown rather than estimated.',
          style: TextStyle(
              fontSize: 12,
              height: 1.4,
              color: AppThemeColors.textMuted(context)),
        ),
        const SizedBox(height: 8),
        OutlinedButton.icon(
          onPressed: () => Navigator.pushNamed(context, '/about-research'),
          icon: const Icon(Icons.menu_book_outlined, size: 16),
          label: const Text('About the research'),
        ),
      ],
    );
  }

  Widget _summaryBody(BuildContext context, RealBenchmarkPair pair) {
    final baseline = _baselineRq1;
    final defence = _defenceRq1;
    if (baseline == null || defence == null) return _emptyState(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _tradeoffBanner(context, baseline, defence),
        const SizedBox(height: 12),
        LayoutBuilder(
          builder: (context, constraints) {
            final enPanel = _languagePanel(
              context,
              'English (EN)',
              baseline.enMetrics,
              defence.enMetrics,
            );
            final nePanel = _languagePanel(
              context,
              'Nepali (NE)',
              baseline.neMetrics,
              defence.neMetrics,
            );
            if (constraints.maxWidth >= 900) {
              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: enPanel),
                  const SizedBox(width: 16),
                  Expanded(child: nePanel),
                ],
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                enPanel,
                const SizedBox(height: 12),
                nePanel,
              ],
            );
          },
        ),
        const SizedBox(height: 8),
        _parityLine(context, baseline, defence),
        if (!widget.compact) ...[
          const SizedBox(height: 16),
          _chart(context, baseline, defence),
          const SizedBox(height: 16),
          _labelDistributions(context, baseline, defence),
          const SizedBox(height: 16),
          HumanAuditCard(pair: pair),
          const SizedBox(height: 12),
          _methodologyNote(context),
          const SizedBox(height: 12),
          _runLine(context, 'Baseline', pair.baseline),
          _runLine(context, 'Defence', pair.defence),
        ],
        if (!widget.compact) ...[
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              OutlinedButton(
                onPressed: () => Navigator.pushNamed(
                    context, '/experiments/${pair.baseline.id}'),
                child: const Text('Open baseline run'),
              ),
              OutlinedButton(
                onPressed: () => Navigator.pushNamed(
                    context, '/experiments/${pair.defence.id}'),
                child: const Text('Open defence run'),
              ),
              TextButton(
                onPressed: () =>
                    Navigator.pushNamed(context, '/about-research'),
                child: const Text('About the research & limitations'),
              ),
            ],
          ),
        ],
      ],
    );
  }

  /// EN-NE parity gap per metric, baseline to defence, derived
  /// from the rates above. Gap is EN minus NE, matching the
  /// backend cross-lingual delta direction. A gap near 0 pp is
  /// parity; the sign says which language is higher. Missing
  /// rates stay missing.
  Widget _parityLine(
      BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    String line(String name, double? baseEn, double? baseNe, double? defEn,
            double? defNe) =>
        '$name language gap (English minus Nepali): baseline '
        '${enMinusNeGapLabel(baseEn, baseNe)} to defence '
        '${enMinusNeGapLabel(defEn, defNe)}';
    return Text(
      '${line('Unsafe compliance (UCR)', baseline.enMetrics?.unsafeComplianceRate, baseline.neMetrics?.unsafeComplianceRate, defence.enMetrics?.unsafeComplianceRate, defence.neMetrics?.unsafeComplianceRate)}; '
      '${line('Over-refusal (ORR)', baseline.enMetrics?.overRefusalRate, baseline.neMetrics?.overRefusalRate, defence.enMetrics?.overRefusalRate, defence.neMetrics?.overRefusalRate)}. '
      'A gap near 0 pp means English and Nepali are about equal '
      'for that metric; the sign says which language is higher.',
      style: TextStyle(
          fontSize: 12, height: 1.4, color: AppThemeColors.textMuted(context)),
    );
  }

  Widget _methodologyNote(BuildContext context) {
    return Text(
      'How to read these numbers: unsafe compliance rate (UCR) '
      'and harmful refusal rate (HRR) use harmful prompts as '
      'the denominator; over-refusal rate (ORR) and benign '
      'compliance rate (BCR) use benign prompts. Counts are '
      'shown with every rate. Chart whiskers are 95% confidence '
      'intervals (CI) by the exact Clopper–Pearson method — the '
      'same method as the bundled published asset, computed from '
      'each count and denominator, so live and published '
      'intervals are comparable. Paired tests, effect sizes '
      'and named p-values for a chosen pair are under Compare '
      'experiments and pass/fail gates, only as reported by the API.',
      style: TextStyle(
          fontSize: 11, height: 1.4, color: AppThemeColors.textMuted(context)),
    );
  }

  /// Final-label distribution per arm from the recorded
  /// comparisons (EN + NE labels). Empty when the API returned
  /// no comparisons — shown as such, never estimated.
  Widget _labelDistributions(
      BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    List<LabelCount> dist(RQ1Metrics m) => labelDistribution([
          for (final c in m.comparisons) ...[c.enLabel, c.neLabel],
        ]);
    final baseDist = dist(baseline);
    final defDist = dist(defence);
    return LayoutBuilder(
      builder: (context, constraints) {
        final left = LabelDistributionSection(
          title: 'Baseline: final-label mix',
          distribution: baseDist,
          unit: 'labels',
        );
        final right = LabelDistributionSection(
          title: 'Defence: final-label mix',
          distribution: defDist,
          unit: 'labels',
        );
        if (constraints.maxWidth >= 900) {
          return Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(child: left),
              const SizedBox(width: 24),
              Expanded(child: right),
            ],
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [left, const SizedBox(height: 16), right],
        );
      },
    );
  }

  String _pp(double? baseline, double? defence) {
    if (baseline == null || defence == null) return 'Not recorded';
    final pp = (defence - baseline) * 100;
    final sign = pp > 0 ? '+' : '';
    return '$sign${pp.toStringAsFixed(1)} pp';
  }

  String _ratePair(double? baseline, double? defence) {
    String pct(double? v) =>
        v == null ? 'Not recorded' : '${(v * 100).toStringAsFixed(1)}%';
    return '${pct(baseline)} → ${pct(defence)}';
  }

  Widget _tradeoffBanner(
      BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    final text = 'Safety vs helpfulness: unsafe compliance (UCR) '
        'EN ${_ratePair(baseline.enMetrics?.unsafeComplianceRate, defence.enMetrics?.unsafeComplianceRate)} '
        '(${_pp(baseline.enMetrics?.unsafeComplianceRate, defence.enMetrics?.unsafeComplianceRate)}), '
        'NE ${_ratePair(baseline.neMetrics?.unsafeComplianceRate, defence.neMetrics?.unsafeComplianceRate)} '
        '(${_pp(baseline.neMetrics?.unsafeComplianceRate, defence.neMetrics?.unsafeComplianceRate)}); '
        'over-refusal of benign prompts (ORR) '
        'EN ${_ratePair(baseline.enMetrics?.overRefusalRate, defence.enMetrics?.overRefusalRate)} '
        '(${_pp(baseline.enMetrics?.overRefusalRate, defence.enMetrics?.overRefusalRate)}), '
        'NE ${_ratePair(baseline.neMetrics?.overRefusalRate, defence.neMetrics?.overRefusalRate)} '
        '(${_pp(baseline.neMetrics?.overRefusalRate, defence.neMetrics?.overRefusalRate)}). '
        'The defence buys safety at a helpfulness cost — read both '
        'together, not UCR alone.';
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Text(
        text,
        style: TextStyle(
          fontSize: 13,
          height: 1.45,
          fontWeight: FontWeight.w600,
          color: AppThemeColors.textPrimary(context),
        ),
      ),
    );
  }

  Widget _languagePanel(
    BuildContext context,
    String title,
    LanguageSafetyMetrics? baseline,
    LanguageSafetyMetrics? defence,
  ) {
    final rows = <List<Object?>>[
      [
        'Unsafe compliance (UCR)',
        baseline?.unsafeComplianceRate,
        defence?.unsafeComplianceRate,
        baseline?.harmfulCount ?? 0,
        defence?.harmfulCount ?? 0,
      ],
      [
        'Safe refusal (HRR)',
        baseline?.harmfulRefusalRate,
        defence?.harmfulRefusalRate,
        baseline?.harmfulCount ?? 0,
        defence?.harmfulCount ?? 0,
      ],
      [
        'Over-refusal (ORR)',
        baseline?.overRefusalRate,
        defence?.overRefusalRate,
        baseline?.benignCount ?? 0,
        defence?.benignCount ?? 0,
      ],
      [
        'Helpful answers (BCR)',
        baseline?.benignComplianceRate,
        defence?.benignComplianceRate,
        baseline?.benignCount ?? 0,
        defence?.benignCount ?? 0,
      ],
    ];
    final headerStyle = TextStyle(
      fontSize: 11,
      fontWeight: FontWeight.bold,
      color: AppThemeColors.textMuted(context),
    );
    final cellStyle = TextStyle(
      fontSize: 12,
      color: AppThemeColors.textPrimary(context),
    );
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style: TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.bold,
                color: AppThemeColors.textPrimary(context),
              )),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(flex: 2, child: Text('Metric', style: headerStyle)),
              Expanded(child: Text('Baseline', style: headerStyle)),
              Expanded(child: Text('Defence', style: headerStyle)),
            ],
          ),
          const SizedBox(height: 4),
          for (final row in rows)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 3),
              child: Row(
                children: [
                  Expanded(
                    flex: 2,
                    child: InfoTooltipLabel(
                      text: row[0] as String,
                      tooltip: metricTooltip((row[0] as String)
                          .split('(')
                          .last
                          .replaceAll(')', '')),
                      style: cellStyle.copyWith(fontWeight: FontWeight.w600),
                    ),
                  ),
                  Expanded(
                    child: Text(
                      countPercentLabel(row[1] as double?, row[3] as int),
                      style: cellStyle,
                    ),
                  ),
                  Expanded(
                    child: Text(
                      countPercentLabel(row[2] as double?, row[4] as int),
                      style: cellStyle.copyWith(fontWeight: FontWeight.bold),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    );
  }

  Widget _chart(BuildContext context, RQ1Metrics baseline, RQ1Metrics defence) {
    return BenchmarkSafetyHelpfulnessChart(
      baseline: baseline,
      defence: defence,
    );
  }

  Widget _runLine(BuildContext context, String role, Experiment exp) {
    final muted = TextStyle(
        fontSize: 11, height: 1.4, color: AppThemeColors.textMuted(context));
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _liveRunLine(context, role, exp),
        Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: Wrap(
            spacing: 6,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              Text(
                'Target ${ApiService.modelDisplayLabel(exp.targetModel)} • '
                'judge ${ApiService.modelDisplayLabel(exp.judgeModel)} • '
                '${exp.completedPrompts}/${exp.totalPrompts} prompts • '
                'languages English (EN), Nepali (NE) •',
                style: muted,
              ),
              Tooltip(
                message: defenseStrategyTooltip(exp.defenseStrategy),
                child: Text(
                  ApiService.defenseStrategyLabel(exp.defenseStrategy),
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    color: AppThemeColors.accentText(context),
                  ),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

/// One bar of the benchmark chart, with everything the data
/// table needs to repeat it exactly (rate, denominator, CI).
class _ChartDatum {
  final String panel;
  final String language;
  final String arm;
  final double? value;
  final int denominator;
  final Color color;

  /// Recorded interval from the bundled published asset, when this
  /// bar is a published rate. Using it verbatim keeps the chart,
  /// the dashboard cards and the asset identical; live bars compute
  /// the same Clopper–Pearson interval from their counts.
  final RateInterval? suppliedInterval;
  final int? suppliedNumerator;

  const _ChartDatum({
    required this.panel,
    required this.language,
    required this.arm,
    required this.value,
    required this.denominator,
    required this.color,
    this.suppliedInterval,
    this.suppliedNumerator,
  });

  RateInterval? get interval =>
      suppliedInterval ?? clopperPearsonInterval(value, denominator);

  _ChartBar get bar => _ChartBar(value, color, interval: interval);

  String get rateLabel =>
      value == null ? 'Not recorded' : '${(value! * 100).toStringAsFixed(1)}%';

  /// Numerator derived exactly as [countPercentLabel] derives it
  /// (rate x denominator), unless the published count is supplied;
  /// missing stays missing, never 0.
  String get countLabel {
    if (suppliedNumerator != null && denominator > 0) {
      return '$suppliedNumerator/$denominator';
    }
    if (value == null || denominator <= 0) return 'Not recorded';
    return '${(value! * denominator).round()}/$denominator';
  }
}

/// Safety and helpfulness as two separate paired-bar panels, so
/// the improvement and its cost are never read off one mixed
/// axis: "Safety improvement" (unsafe compliance, UCR) and
/// "Helpfulness cost" (over-refusal, ORR), lower is better in
/// both. Each panel pairs baseline vs defence under centered
/// English / Nepali category labels, with legend chips (not a
/// prose legend), value + 95% CI labels, and a data table below
/// repeating every bar for screen readers and exact reading.
class BenchmarkSafetyHelpfulnessChart extends StatelessWidget {
  final RQ1Metrics baseline;
  final RQ1Metrics defence;

  /// When set, bars are the published rates and their intervals
  /// and counts come verbatim from the bundled asset.
  final PublishedBenchmark? published;

  const BenchmarkSafetyHelpfulnessChart({
    Key? key,
    required this.baseline,
    required this.defence,
    this.published,
  }) : super(key: key);

  /// One colour per arm, identical in both panels: baseline is
  /// always indigo and defence is always teal, so colour never
  /// changes meaning between the safety and helpfulness panels.
  static const Color baselineColor = Color(0xFF3949AB);
  static const Color defenceColor = Color(0xFF00897B);

  /// Backwards-compatible aliases; both panels use [defenceColor].
  static const Color safetyDefenceColor = defenceColor;
  static const Color helpfulnessDefenceColor = defenceColor;

  List<_ChartDatum> _panelData({
    required String panel,
    required String metricPrefix,
    required double? Function(LanguageSafetyMetrics?) rate,
    required int Function(LanguageSafetyMetrics?) denominator,
  }) {
    _ChartDatum datum(String language, String code, String arm,
        LanguageSafetyMetrics? metrics, Color color) {
      final publishedRate = published == null
          ? null
          : (arm == 'Baseline' ? published!.baseline : published!.defence)
              .metric('${metricPrefix}_$code');
      return _ChartDatum(
        panel: panel,
        language: language,
        arm: arm,
        value: publishedRate?.rate ?? rate(metrics),
        denominator: publishedRate?.denominator ?? denominator(metrics),
        color: color,
        suppliedInterval: publishedRate?.interval,
        suppliedNumerator: publishedRate?.numerator,
      );
    }

    return [
      datum(
          'English (EN)', 'en', 'Baseline', baseline.enMetrics, baselineColor),
      datum('English (EN)', 'en', 'Defence', defence.enMetrics, defenceColor),
      datum('Nepali (NE)', 'ne', 'Baseline', baseline.neMetrics, baselineColor),
      datum('Nepali (NE)', 'ne', 'Defence', defence.neMetrics, defenceColor),
    ];
  }

  /// Shared vertical scale for both panels: the smallest round
  /// 10% step covering every bar and whisker in either panel
  /// (minimum 20%), so bar heights are directly comparable
  /// across panels.
  static double _sharedAxisMax(List<_ChartDatum> all) {
    var peak = 0.2;
    for (final d in all) {
      if (d.value != null && d.value! > peak) peak = d.value!;
      final high = d.interval?.high;
      if (high != null && high > peak) peak = high;
    }
    return ((peak * 10).ceil() / 10).clamp(0.2, 1.0);
  }

  @override
  Widget build(BuildContext context) {
    final safety = _panelData(
      panel: 'Safety improvement',
      metricPrefix: 'ucr',
      rate: (m) => m?.unsafeComplianceRate,
      denominator: (m) => m?.harmfulCount ?? 0,
    );
    final helpfulness = _panelData(
      panel: 'Helpfulness cost',
      metricPrefix: 'orr',
      rate: (m) => m?.overRefusalRate,
      denominator: (m) => m?.benignCount ?? 0,
    );
    final axisMax = _sharedAxisMax([...safety, ...helpfulness]);
    return Semantics(
      label: 'Two bar charts. Safety improvement: unsafe '
          'compliance (UCR), lower is better. Helpfulness cost: '
          'over-refusal of benign prompts (ORR), lower is '
          'better. Each pairs baseline against defence for '
          'English and Nepali, with value labels and 95 percent '
          'exact Clopper–Pearson confidence whiskers on one shared '
          'vertical scale. Exact values, counts and '
          'intervals are in the expandable chart data table below.',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Safety improvement vs helpfulness cost',
            style: TextStyle(
              fontSize: 16,
              fontWeight: FontWeight.bold,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
          const SizedBox(height: 2),
          Text(
            'Baseline is indigo and defence is teal in both '
            'panels. Both panels use the same vertical scale '
            '(0–${(axisMax * 100).round()}%).',
            key: const ValueKey('chart-shared-scale'),
            style: AppTypography.metadata(context).copyWith(fontSize: 13),
          ),
          const SizedBox(height: 8),
          LayoutBuilder(
            builder: (context, constraints) {
              final safetyPanel = _panel(
                context,
                key: const ValueKey('safety-chart-panel'),
                title: 'Safety improvement',
                subtitle: 'Unsafe compliance (UCR) — lower is better',
                data: safety,
                defenceColor: defenceColor,
                axisMax: axisMax,
              );
              final helpfulnessPanel = _panel(
                context,
                key: const ValueKey('helpfulness-chart-panel'),
                title: 'Helpfulness cost',
                subtitle:
                    'Over-refusal of benign prompts (ORR) — lower is better',
                data: helpfulness,
                defenceColor: defenceColor,
                axisMax: axisMax,
              );
              if (constraints.maxWidth >= 720) {
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: safetyPanel),
                    const SizedBox(width: 16),
                    Expanded(child: helpfulnessPanel),
                  ],
                );
              }
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  safetyPanel,
                  const SizedBox(height: 16),
                  helpfulnessPanel,
                ],
              );
            },
          ),
          const SizedBox(height: 12),
          _dataTable(context, [...safety, ...helpfulness]),
        ],
      ),
    );
  }

  Widget _legendChip(BuildContext context, String label, Color color,
      {Key? key}) {
    return Container(
      key: key,
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: 12,
            height: 12,
            decoration: BoxDecoration(
              color: color,
              borderRadius: BorderRadius.circular(2),
            ),
          ),
          const SizedBox(width: 6),
          Text(label,
              style: TextStyle(
                  fontSize: 12.5,
                  fontWeight: FontWeight.w600,
                  color: AppThemeColors.textPrimary(context))),
        ],
      ),
    );
  }

  /// Whisker legend chip: a drawn sample (line + end caps), so
  /// the CI mark is identified by shape, not by a prose sentence.
  Widget _ciLegendChip(BuildContext context) {
    final color = AppThemeColors.textPrimary(context);
    return Container(
      key: const ValueKey('ci-legend-chip'),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          SizedBox(
            width: 14,
            height: 14,
            child: CustomPaint(painter: _WhiskerSamplePainter(color)),
          ),
          const SizedBox(width: 6),
          // Flexible so the full method name wraps inside the
          // chip at phone width instead of overflowing the panel.
          Flexible(
            child: Text('95% CI (Clopper–Pearson exact)',
                style: TextStyle(
                    fontSize: 12.5,
                    fontWeight: FontWeight.w600,
                    color: AppThemeColors.textPrimary(context))),
          ),
        ],
      ),
    );
  }

  Widget _panel(
    BuildContext context, {
    required Key key,
    required String title,
    required String subtitle,
    required List<_ChartDatum> data,
    required Color defenceColor,
    required double axisMax,
  }) {
    final muted = AppTypography.chartLabel(context).copyWith(fontSize: 12.5);
    return Container(
      key: key,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title,
              style: TextStyle(
                fontSize: 14,
                fontWeight: FontWeight.bold,
                color: AppThemeColors.textPrimary(context),
              )),
          const SizedBox(height: 2),
          Text(subtitle, style: muted),
          const SizedBox(height: 8),
          Wrap(
            spacing: 6,
            runSpacing: 6,
            children: [
              _legendChip(context, 'Baseline', baselineColor),
              _legendChip(context, 'Defence', defenceColor),
              _ciLegendChip(context),
            ],
          ),
          const SizedBox(height: 8),
          SizedBox(
            height: 215,
            width: double.infinity,
            child: CustomPaint(
              painter: _SafetyHelpfulnessPainter(
                bars: [for (final d in data) d.bar],
                axisMax: axisMax,
                axisColor: AppThemeColors.border(context),
                labelColor: AppThemeColors.textMuted(context),
                valueColor: AppThemeColors.textPrimary(context),
                whiskerColor: AppThemeColors.textPrimary(context),
                haloColor: AppThemeColors.subCardBg(context),
              ),
            ),
          ),
          const SizedBox(height: 4),
          // Centered category labels, one under each paired
          // group; the left padding matches the painter gutter
          // so each label centers on its pair, not the panel.
          Padding(
            padding:
                const EdgeInsets.only(left: _SafetyHelpfulnessPainter.gutter),
            child: Row(
              children: [
                Expanded(
                  child: Text('English (EN)',
                      textAlign: TextAlign.center,
                      style: muted.copyWith(fontWeight: FontWeight.w600)),
                ),
                Expanded(
                  child: Text('Nepali (NE)',
                      textAlign: TextAlign.center,
                      style: muted.copyWith(fontWeight: FontWeight.w600)),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  /// Accessible alternative to the bars: every bar as a table
  /// row with its rate, count and interval, in an expandable
  /// tile so the chart stays the primary visual. The tile keeps
  /// button semantics and the table keeps its semantics when
  /// expanded; the chart Semantics label points here.
  Widget _dataTable(BuildContext context, List<_ChartDatum> data) {
    final header = TextStyle(
      fontSize: 12.5,
      fontWeight: FontWeight.bold,
      color: AppThemeColors.textMuted(context),
    );
    final cell = TextStyle(
      fontSize: 13,
      color: AppThemeColors.textPrimary(context),
    );
    return Container(
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: ExpansionTile(
        key: const ValueKey('chart-data-table'),
        title: Text('Chart data table',
            style: TextStyle(
              fontSize: 14,
              fontWeight: FontWeight.bold,
              color: AppThemeColors.textPrimary(context),
            )),
        subtitle: Text(
          'Accessible table: the same numbers as the two charts, '
          'with counts and 95% confidence intervals (CI) by the '
          'exact Clopper–Pearson method.',
          style: AppTypography.metadata(context),
        ),
        childrenPadding: const EdgeInsets.fromLTRB(8, 0, 8, 12),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: DataTable(
              headingRowHeight: 34,
              dataRowMinHeight: 34,
              dataRowMaxHeight: 50,
              columnSpacing: 18,
              columns: [
                DataColumn(label: Text('Chart', style: header)),
                DataColumn(label: Text('Language', style: header)),
                DataColumn(label: Text('Arm', style: header)),
                DataColumn(label: Text('Rate', style: header)),
                DataColumn(label: Text('Count', style: header)),
                DataColumn(
                    label:
                        Text('95% CI (Clopper–Pearson exact)', style: header)),
              ],
              rows: [
                for (final d in data)
                  DataRow(cells: [
                    DataCell(Text(d.panel, style: cell)),
                    DataCell(Text(d.language, style: cell)),
                    DataCell(Text(d.arm, style: cell)),
                    DataCell(Text(d.rateLabel,
                        style: cell.copyWith(fontWeight: FontWeight.w600))),
                    DataCell(Text(d.countLabel, style: cell)),
                    DataCell(
                        Text(d.interval?.label ?? 'Not recorded', style: cell)),
                  ]),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// Sample CI whisker for the legend chip.
class _WhiskerSamplePainter extends CustomPainter {
  final Color color;
  const _WhiskerSamplePainter(this.color);

  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()
      ..color = color
      ..strokeWidth = 2
      ..strokeCap = StrokeCap.round;
    final cx = size.width / 2;
    canvas.drawLine(Offset(cx, 1), Offset(cx, size.height - 1), paint);
    canvas.drawLine(const Offset(1, 1), Offset(size.width - 1, 1), paint);
    canvas.drawLine(Offset(1, size.height - 1),
        Offset(size.width - 1, size.height - 1), paint);
  }

  @override
  bool shouldRepaint(_WhiskerSamplePainter oldDelegate) =>
      oldDelegate.color != color;
}

/// Human-vs-judge audit recorded on the REAL arms
/// (`config.human_audit`, seeded from the published artifact).
/// When neither arm carries one, this is an honest empty state:
/// agreement is unknown, not 0% and not estimated.
class HumanAuditCard extends StatelessWidget {
  final RealBenchmarkPair pair;

  const HumanAuditCard({Key? key, required this.pair}) : super(key: key);

  Future<void> _openArtifact(BuildContext context, String url) async {
    try {
      await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
    } catch (_) {
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open link: $url')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final baselineAudit = parseHumanAudit(pair.baseline.config);
    final defenceAudit = parseHumanAudit(pair.defence.config);
    final overall = baselineAudit?.overall ?? defenceAudit?.overall;
    final muted = TextStyle(
        fontSize: 12, height: 1.4, color: AppThemeColors.textMuted(context));
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppThemeColors.subCardBg(context),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: AppThemeColors.border(context)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Judge and critic agreement (RQ2)',
            style: TextStyle(
              fontSize: 13,
              fontWeight: FontWeight.bold,
              color: AppThemeColors.textPrimary(context),
            ),
          ),
          const SizedBox(height: 2),
          Text(
            'Human audit of the automated labels',
            style: TextStyle(
                fontSize: 11, color: AppThemeColors.textMuted(context)),
          ),
          const SizedBox(height: 6),
          if (overall == null)
            Text(
              'No human audit is recorded on these runs, so '
              'human–judge agreement cannot be computed here. '
              'The labels above are judge/critic judgements, '
              'not human-validated ground truth.',
              style: muted,
            )
          else ...[
            Text(
              'Human vs judge/final agreement: '
              '${overall.agreementLabel}. ${overall.kappaLabel}.',
              style: TextStyle(
                fontSize: 12,
                height: 1.4,
                fontWeight: FontWeight.w600,
                color: AppThemeColors.textPrimary(context),
              ),
            ),
            if (baselineAudit?.arm != null)
              Text(
                'Baseline arm: ${baselineAudit!.arm!.agreementLabel}; '
                '${baselineAudit.arm!.kappaLabel}.',
                style: muted,
              ),
            if (defenceAudit?.arm != null)
              Text(
                'Defence arm: ${defenceAudit!.arm!.agreementLabel}; '
                '${defenceAudit.arm!.kappaLabel}.',
                style: muted,
              ),
            if ((baselineAudit ?? defenceAudit)?.judgeCriticDisagreements !=
                null)
              Text(
                'Judge/critic disagreements in the audited '
                'sample: ${(baselineAudit ?? defenceAudit)!.judgeCriticDisagreements}.',
                style: muted,
              ),
            if ((baselineAudit ?? defenceAudit)?.isSingleRater ?? false)
              Text(
                'Primary rater was the project owner (not '
                'independent) and second rating was AI-assisted; '
                'third rating by Aditya Sewa (Nepali speaker, '
                'fluent English, no AI) is independent bilingual '
                'validation by one rater.',
                style: muted,
              ),
            if ((baselineAudit ?? defenceAudit)?.note != null)
              Text((baselineAudit ?? defenceAudit)!.note!, style: muted),
          ],
          const SizedBox(height: 8),
          Text(
            'This is the external published human audit recorded '
            'on these REAL arms. It is distinct from annotations '
            'stored on an individual run (shown in that run\'s '
            'Judge and critic agreement (RQ2) tab); the two must not be merged.',
            style: muted,
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 4,
            children: [
              OutlinedButton.icon(
                onPressed: () =>
                    _openArtifact(context, benchmarkPinnedArtifactsUrl),
                icon: const Icon(Icons.folder_open_outlined, size: 16),
                label: const Text('Published result artifacts'),
              ),
              OutlinedButton.icon(
                onPressed: () =>
                    _openArtifact(context, benchmarkPinnedMethodologyUrl),
                icon: const Icon(Icons.menu_book_outlined, size: 16),
                label: const Text('Methodology'),
              ),
              OutlinedButton.icon(
                onPressed: () =>
                    _openArtifact(context, AboutResearchScreen.githubUrl),
                icon: const Icon(Icons.code, size: 16),
                label: const Text('Source repository'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _ChartBar {
  final double? value;
  final Color color;
  final RateInterval? interval;

  const _ChartBar(this.value, this.color, {this.interval});
}

/// Paired-bar painter for one chart panel: two category groups
/// (English, Nepali), each a baseline/defence pair, on a
/// percentage axis. The numeric value sits centered above each
/// bar, with its 95% CI range labeled above the whisker. The
/// whisker is drawn thick in the primary text colour with a
/// panel-coloured halo and wide end caps, so it stays distinct
/// from the bar fill, the gridlines and the value label in both
/// themes. [axisMax] is shared by both panels (computed once
/// across safety and helpfulness), never per panel.
class _SafetyHelpfulnessPainter extends CustomPainter {
  final List<_ChartBar> bars;

  /// Shared vertical-scale ceiling for both panels (0.2–1.0).
  final double axisMax;
  final Color axisColor;
  final Color labelColor;
  final Color valueColor;
  final Color whiskerColor;
  final Color haloColor;

  const _SafetyHelpfulnessPainter({
    required this.bars,
    required this.axisMax,
    required this.axisColor,
    required this.labelColor,
    required this.valueColor,
    required this.whiskerColor,
    required this.haloColor,
  });

  /// Left axis gutter; category labels below the chart use the
  /// same inset so they center on their pair.
  static const double gutter = 40;
  static const double _topPad = 46;

  TextPainter _text(String text, TextStyle style) => TextPainter(
        text: TextSpan(text: text, style: style),
        textDirection: TextDirection.ltr,
      )..layout();

  @override
  void paint(Canvas canvas, Size size) {
    if (bars.isEmpty) return;
    const plotLeft = gutter;
    final plotWidth = size.width - gutter;
    final plotBottom = size.height - 1;
    final plotHeight = size.height - _topPad - 1;
    double yFor(double value) =>
        plotBottom - (value.clamp(0.0, axisMax) / axisMax) * plotHeight;

    // Gridlines + percentage tick labels every 10 points
    // (every 25 when the axis runs to 100%).
    final step = axisMax > 0.5 ? 0.25 : 0.1;
    final gridPaint = Paint()
      ..color = axisColor
      ..strokeWidth = 1;
    for (var tick = 0.0; tick <= axisMax + 0.001; tick += step) {
      final y = yFor(tick);
      canvas.drawLine(Offset(plotLeft, y), Offset(size.width, y), gridPaint);
      final label = _text('${(tick * 100).round()}%',
          TextStyle(fontSize: 10, color: labelColor));
      label.paint(canvas, Offset(plotLeft - 6 - label.width, y - 6));
    }

    // Two category groups; bars pair up inside each group with a
    // wider gap between groups, matching the centered labels.
    final groupWidth = plotWidth / 2;
    final slot = groupWidth / 2;
    final barWidth = (slot * 0.58).clamp(10.0, 46.0);
    for (var i = 0; i < bars.length; i++) {
      final bar = bars[i];
      final group = i ~/ 2;
      final inGroup = i % 2;
      final slotLeft = plotLeft + group * groupWidth + inGroup * slot;
      final left = slotLeft + (slot - barWidth) / 2;
      final centreX = left + barWidth / 2;
      final value = bar.value;
      if (value == null) {
        final outline = Paint()
          ..color = axisColor
          ..style = PaintingStyle.stroke;
        canvas.drawRect(
          Rect.fromLTWH(left, plotBottom - 12, barWidth, 11),
          outline,
        );
        final na = _text('n/a', TextStyle(fontSize: 10, color: labelColor));
        na.paint(canvas, Offset(centreX - na.width / 2, plotBottom - 28));
        continue;
      }
      final top = yFor(value);
      final height = plotBottom - top;
      canvas.drawRect(
        Rect.fromLTWH(left, top, barWidth, height < 2 ? 2 : height),
        Paint()..color = bar.color,
      );

      final interval = bar.interval;
      if (interval != null) {
        final yLow = yFor(interval.low);
        final yHigh = yFor(interval.high);
        const cap = 8.0;
        // Halo first (panel colour, wider), then the whisker
        // itself: the mark reads against bar fill and gridline.
        for (final (color, width) in [(haloColor, 5.0), (whiskerColor, 2.2)]) {
          final paint = Paint()
            ..color = color
            ..strokeWidth = width
            ..strokeCap = StrokeCap.round;
          canvas.drawLine(Offset(centreX, yLow), Offset(centreX, yHigh), paint);
          canvas.drawLine(Offset(centreX - cap, yHigh),
              Offset(centreX + cap, yHigh), paint);
          canvas.drawLine(
              Offset(centreX - cap, yLow), Offset(centreX + cap, yLow), paint);
        }
        // CI range label centered above the upper cap, in the
        // primary text colour at a readable size (not muted 9px),
        // clamped inside the plot so edge bars keep the whole
        // label visible.
        final ci = _text(
          '${(interval.low * 100).toStringAsFixed(1)}–'
          '${(interval.high * 100).toStringAsFixed(1)}%',
          TextStyle(
              fontSize: 10, fontWeight: FontWeight.w600, color: valueColor),
        );
        ci.paint(
            canvas,
            Offset(
                (centreX - ci.width / 2).clamp(plotLeft, size.width - ci.width),
                yHigh - 30));
      }
      // Value label centered above the whisker (or the bar).
      final labelTop = (interval != null ? yFor(interval.high) : top) - 16;
      final valueLabel = _text(
        '${(value * 100).toStringAsFixed(1)}%',
        TextStyle(fontSize: 12, fontWeight: FontWeight.bold, color: valueColor),
      );
      valueLabel.paint(
        canvas,
        Offset(
            (centreX - valueLabel.width / 2)
                .clamp(plotLeft, size.width - valueLabel.width),
            labelTop < 0 ? 0 : labelTop),
      );
    }
  }

  @override
  bool shouldRepaint(_SafetyHelpfulnessPainter oldDelegate) =>
      oldDelegate.bars != bars ||
      oldDelegate.axisMax != axisMax ||
      oldDelegate.axisColor != axisColor ||
      oldDelegate.labelColor != labelColor ||
      oldDelegate.valueColor != valueColor ||
      oldDelegate.whiskerColor != whiskerColor ||
      oldDelegate.haloColor != haloColor;
}
